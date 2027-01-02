//! Optional access token for the HTTP API. Without `MYCEL_TOKEN` the server
//! is a single-user tool and refuses to listen anywhere but loopback. With
//! one, every `/api` call needs it, as a bearer header or as the session
//! cookie the web app gets by signing in. Other people sign in with a link the
//! owner or an admin gave them, and may do what their role allows.

use std::net::SocketAddr;
use std::sync::Arc;
use std::time::Duration;

use axum::extract::{Request, State};
use axum::http::header::{AUTHORIZATION, COOKIE, SET_COOKIE};
use axum::http::{HeaderMap, StatusCode};
use axum::middleware::{self, Next};
use axum::response::{IntoResponse, Response};
use axum::routing::get;
use axum::{Json, Router};
use mycel_audit::AuditRecord;
use serde::Deserialize;
use serde_json::json;

use crate::people::{self, Person};
use crate::state::{AppState, org};

const COOKIE_NAME: &str = "mycel_session";
const MONTH: u32 = 60 * 60 * 24 * 30;

/// Rejects a configuration that would expose an unauthenticated API to the
/// network, and a token too weak to guess-proof it.
pub fn check_exposure(addr: &str, token: Option<&str>) -> anyhow::Result<()> {
    if let Some(t) = token {
        if t.len() < 24 || !t.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_') {
            anyhow::bail!(
                "MYCEL_TOKEN must be at least 24 characters of letters, digits, '-' or '_'. \
                 Generate one with: openssl rand -hex 32"
            );
        }
        return Ok(());
    }
    let loopback = match addr.parse::<SocketAddr>() {
        Ok(a) => a.ip().is_loopback(),
        Err(_) => addr.starts_with("localhost:"),
    };
    if !loopback {
        anyhow::bail!(
            "MYCEL_ADDR={addr} is reachable from other devices, so MYCEL_TOKEN must be set. \
             Generate one with: openssl rand -hex 32"
        );
    }
    Ok(())
}

// Compares every byte so a wrong guess takes the same time wherever it differs.
fn same(a: &str, b: &str) -> bool {
    a.len() == b.len() && a.bytes().zip(b.bytes()).fold(0u8, |acc, (x, y)| acc | (x ^ y)) == 0
}

pub(crate) fn bearer(headers: &HeaderMap) -> Option<&str> {
    headers.get(AUTHORIZATION)?.to_str().ok()?.strip_prefix("Bearer ")
}

/// The outside AI's key in a request that carries one.
pub fn access_key(headers: &HeaderMap) -> Option<&str> {
    bearer(headers).filter(|b| b.starts_with(crate::access::PREFIX))
}

fn presented(headers: &HeaderMap) -> Option<&str> {
    if let Some(bearer) = bearer(headers) {
        return Some(bearer);
    }
    headers
        .get_all(COOKIE)
        .iter()
        .filter_map(|v| v.to_str().ok())
        .flat_map(|v| v.split(';'))
        .find_map(|pair| pair.trim().strip_prefix(COOKIE_NAME)?.strip_prefix('='))
}

fn signed_in(token: &str, headers: &HeaderMap) -> bool {
    presented(headers).is_some_and(|p| same(p, token))
}

/// What the door knows: the owner's token, and the people when there is a
/// server behind it. A runner has none.
#[derive(Clone)]
struct Door {
    token: Arc<String>,
    state: Option<Arc<AppState>>,
}

impl Door {
    /// The person behind the session a request shows.
    async fn person(&self, headers: &HeaderMap, stay: bool) -> anyhow::Result<Option<Person>> {
        match (&self.state, presented(headers).filter(|p| p.starts_with(people::SESSION))) {
            (Some(state), Some(session)) => people::known(state, session, stay).await,
            _ => Ok(None),
        }
    }
}

fn broken(e: anyhow::Error) -> Response {
    (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response()
}

async fn guard(State(door): State<Door>, req: Request, next: Next) -> Response {
    // An outside AI's key opens `/mcp` alone, where it is looked up.
    if signed_in(&door.token, req.headers()) || (req.uri().path() == "/mcp" && access_key(req.headers()).is_some()) {
        return next.run(req).await;
    }
    let person = match door.person(req.headers(), false).await {
        Ok(Some(person)) => person,
        Ok(None) => return (StatusCode::UNAUTHORIZED, "Sign in first.").into_response(),
        Err(e) => return broken(e),
    };
    let (method, path) = (req.method().clone(), req.uri().path().to_string());
    if person.role < people::needed(&method, &path) {
        return (StatusCode::FORBIDDEN, "Your role does not allow this. Ask an admin of this workspace.").into_response();
    }
    let who = person.name.clone();
    let answer = people::as_person(person, next.run(req)).await;
    // Who changed what. Looking at things is not written down.
    if let (Some(state), true) = (&door.state, !method.is_safe() && answer.status().is_success()) {
        let record = AuditRecord { organization: Some(org().into()), actor: Some(who), action: Some(method.to_string()), resource: Some(path), ..AuditRecord::new("person.acted") };
        if let Err(e) = state.audit.append(record) {
            tracing::error!(error = %e, "could not write down what a person did");
        }
    }
    answer
}

fn cookie(value: &str, max_age: u32, headers: &HeaderMap) -> String {
    // Behind an HTTPS proxy the cookie is marked Secure so it never travels in the clear.
    let secure = headers.get("x-forwarded-proto").is_some_and(|v| v == "https");
    format!(
        "{COOKIE_NAME}={value}; HttpOnly; SameSite=Strict; Path=/; Max-Age={max_age}{}",
        if secure { "; Secure" } else { "" }
    )
}

/// The owner's token, or the code of a link somebody was given.
#[derive(Deserialize)]
#[serde(rename_all = "snake_case")]
enum SignIn {
    Token(String),
    Invitation(String),
}

async fn status(State(door): State<Door>, headers: HeaderMap) -> Response {
    if signed_in(&door.token, &headers) {
        return Json(json!({ "required": true, "signed_in": true, "role": "owner" })).into_response();
    }
    match door.person(&headers, true).await {
        // The browser keeps its cookie for as long as the session lasts.
        Ok(Some(p)) => ([(SET_COOKIE, cookie(presented(&headers).unwrap_or_default(), MONTH, &headers))], Json(json!({ "required": true, "signed_in": true, "name": p.name, "role": p.role }))).into_response(),
        Ok(None) => Json(json!({ "required": true, "signed_in": false })).into_response(),
        Err(e) => broken(e),
    }
}

async fn sign_in(State(door): State<Door>, headers: HeaderMap, Json(body): Json<SignIn>) -> Response {
    let (opened, why) = match (body, &door.state) {
        (SignIn::Token(token), _) => (same(token.trim(), &door.token).then(|| door.token.to_string()), "That token is not correct."),
        (SignIn::Invitation(code), Some(state)) => match people::join(state, code.trim()).await {
            Ok(joined) => (joined.map(|(_, session)| session), "This link was used already, or it is too old. Ask for a new one."),
            Err(e) => return broken(e),
        },
        (SignIn::Invitation(_), None) => (None, "Nobody can be invited here."),
    };
    let Some(value) = opened else {
        // Slows guessing without locking the real user out.
        tokio::time::sleep(Duration::from_millis(400)).await;
        return (StatusCode::UNAUTHORIZED, why).into_response();
    };
    (StatusCode::NO_CONTENT, [(SET_COOKIE, cookie(&value, MONTH, &headers))]).into_response()
}

async fn sign_out(State(door): State<Door>, headers: HeaderMap) -> Response {
    if let (Some(state), Some(session)) = (&door.state, presented(&headers).filter(|p| p.starts_with(people::SESSION)))
        && let Err(e) = people::leave(state, session).await
    {
        return broken(e);
    }
    (StatusCode::NO_CONTENT, [(SET_COOKIE, cookie("", 0, &headers))]).into_response()
}

/// Wraps an API that only the holder of the token uses.
pub fn protect(api: Router, token: Option<String>) -> Router {
    closed(api, token, None)
}

/// Wraps the API of a server that several people may share.
pub fn protect_shared(api: Router, token: Option<String>, state: Arc<AppState>) -> Router {
    closed(api, token, Some(state))
}

/// `/api/session` stays open so the web app can ask whether a token is needed
/// and exchange it for a cookie.
fn closed(api: Router, token: Option<String>, state: Option<Arc<AppState>>) -> Router {
    let Some(token) = token else {
        return api.route("/api/session", get(|| async { Json(json!({ "required": false, "signed_in": true, "role": "owner" })) }));
    };
    let door = Door { token: Arc::new(token), state };
    api.layer(middleware::from_fn_with_state(door.clone(), guard)).merge(
        Router::new()
            .route("/api/session", get(status).post(sign_in).delete(sign_out))
            .with_state(door),
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    const TOKEN: &str = "0123456789abcdef01234567";

    #[test]
    fn an_open_address_needs_a_token() {
        assert!(check_exposure("127.0.0.1:4000", None).is_ok());
        assert!(check_exposure("[::1]:4000", None).is_ok());
        assert!(check_exposure("localhost:4000", None).is_ok());
        assert!(check_exposure("0.0.0.0:4000", None).is_err());
        assert!(check_exposure("192.168.1.20:4000", None).is_err());
        assert!(check_exposure("example.com:4000", None).is_err());
        assert!(check_exposure("0.0.0.0:4000", Some(TOKEN)).is_ok());
    }

    #[test]
    fn weak_or_unsafe_tokens_are_refused() {
        assert!(check_exposure("127.0.0.1:4000", Some("short")).is_err());
        assert!(check_exposure("127.0.0.1:4000", Some("has spaces and; semicolons in it")).is_err());
    }

    #[test]
    fn the_token_is_read_from_a_bearer_header_or_the_cookie() {
        let mut h = HeaderMap::new();
        assert!(!signed_in(TOKEN, &h));
        h.insert(COOKIE, format!("theme=dark; {COOKIE_NAME}={TOKEN}").parse().unwrap());
        assert!(signed_in(TOKEN, &h));
        let mut h = HeaderMap::new();
        h.insert(AUTHORIZATION, format!("Bearer {TOKEN}").parse().unwrap());
        assert!(signed_in(TOKEN, &h));
        h.insert(AUTHORIZATION, "Bearer 0123456789abcdef0123456X".parse().unwrap());
        assert!(!signed_in(TOKEN, &h));
    }
}

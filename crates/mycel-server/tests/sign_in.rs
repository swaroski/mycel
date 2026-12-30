//! Signing in to a connected service with OAuth 2, against a made-up one.

use std::collections::BTreeMap;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use axum::extract::{Query, State};
use axum::http::{HeaderMap, StatusCode};
use axum::response::{IntoResponse, Redirect, Response};
use axum::routing::{get, post};
use axum::{Form, Json, Router};
use base64::Engine;
use base64::prelude::{BASE64_STANDARD, BASE64_URL_SAFE_NO_PAD};
use mycel_server::integrations::Tokens;
use mycel_server::provider::EchoProvider;
use mycel_server::state::AppState;
use mycel_server::{Settings, build_with, oauth, open_db};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

const TOKEN: &str = "the-operators-own-token-0123456789";
const SECRET: &str = "the-clients-secret";
type Fields = BTreeMap<String, String>;

/// What the made-up service knows, and how it behaves.
struct Books {
    /// Codes given out, each with the request it was given for.
    codes: BTreeMap<String, Fields>,
    issued: u32,
    /// How long its tokens last.
    lasts: i64,
    renewals: u32,
    refuse: bool,
    down: bool,
    ended: Vec<String>,
    paid: u32,
}

type Shared = State<Arc<Mutex<Books>>>;

fn tokens(books: &mut Books) -> Response {
    books.issued += 1;
    let n = books.issued;
    Json(json!({ "access_token": format!("access-{n}"), "refresh_token": format!("refresh-{n}"), "token_type": "Bearer", "expires_in": books.lasts })).into_response()
}

async fn authorize(State(books): Shared, Query(asked): Query<Fields>) -> Redirect {
    let code = format!("code-{}", asked["state"]);
    let to = format!("{}?code={code}&state={}", asked["redirect_uri"], asked["state"]);
    books.lock().unwrap().codes.insert(code, asked);
    Redirect::to(&to)
}

async fn token(State(books): Shared, headers: HeaderMap, Form(form): Form<Fields>) -> Response {
    let no = |why: &str| (StatusCode::BAD_REQUEST, Json(json!({ "error": why, "error_description": format!("sent {form:?}") }))).into_response();
    if headers["authorization"] != format!("Basic {}", BASE64_STANDARD.encode(format!("mycel:{SECRET}"))) {
        return no("invalid_client");
    }
    if form["grant_type"] == "refresh_token" {
        // Long enough for calls at the same time to meet here if they could.
        tokio::time::sleep(Duration::from_millis(80)).await;
    }
    let mut books = books.lock().unwrap();
    if form["grant_type"] == "authorization_code" {
        let Some(asked) = books.codes.remove(&form["code"]) else { return no("invalid_grant") };
        let proven = asked["code_challenge_method"] == "S256" && asked["code_challenge"] == BASE64_URL_SAFE_NO_PAD.encode(Sha256::digest(&form["code_verifier"]));
        return if proven && asked["redirect_uri"] == form["redirect_uri"] { tokens(&mut books) } else { no("invalid_grant") };
    }
    books.renewals += 1;
    if books.down {
        return StatusCode::SERVICE_UNAVAILABLE.into_response();
    }
    // Each refresh token is good once.
    if books.refuse || form["refresh_token"] != format!("refresh-{}", books.issued) {
        return no("invalid_grant");
    }
    tokens(&mut books)
}

async fn pay(State(books): Shared, headers: HeaderMap) -> Response {
    let mut books = books.lock().unwrap();
    let shown = headers.get("authorization").and_then(|v| v.to_str().ok()).unwrap_or_default().to_string();
    if shown != format!("Bearer access-{}", books.issued) {
        return StatusCode::UNAUTHORIZED.into_response();
    }
    books.paid += 1;
    format!("paid with {shown}").into_response()
}

async fn serve(app: Router) -> String {
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let addr = listener.local_addr().unwrap();
    tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
    format!("http://{addr}")
}

async fn books() -> (Arc<Mutex<Books>>, String) {
    let books = Arc::new(Mutex::new(Books { codes: BTreeMap::new(), issued: 0, lasts: 3600, renewals: 0, refuse: false, down: false, ended: vec![], paid: 0 }));
    let end = async |State(books): Shared, Form(form): Form<Fields>| books.lock().unwrap().ended.push(form["token"].clone());
    let document = async || Json(json!({ "openapi": "3.0.0", "paths": { "/pay": { "post": { "operationId": "pay" } } } }));
    let app = Router::new().route("/authorize", get(authorize)).route("/token", post(token)).route("/revoke", post(end)).route("/openapi.json", get(document)).route("/pay", post(pay));
    (books.clone(), serve(app.with_state(books)).await)
}

/// Renewals and payments so far, read under one lock.
fn counts(books: &Mutex<Books>) -> (u32, u32) {
    let books = books.lock().unwrap();
    (books.renewals, books.paid)
}

struct Office {
    state: Arc<AppState>,
    base: String,
    http: reqwest::Client,
}

fn settings(key: Option<&str>, base: &str) -> Settings {
    let sign_in = oauth::Settings { key: key.map(|k| oauth::parse_key(k).unwrap()), public_url: Some(oauth::parse_public(base).unwrap()), secrets: Tokens::parse([("BOOKS".to_string(), SECRET.to_string())]) };
    Settings { sign_in, ..Default::default() }
}

impl Office {
    async fn open(db: &str, key: &str) -> Self {
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let base = format!("http://{}", listener.local_addr().unwrap());
        let state = build_with(open_db(db).unwrap(), Arc::new(EchoProvider), settings(Some(key), &base)).await.unwrap();
        let app = mycel_server::auth::protect(mycel_server::routes::router(state.clone()), Some(TOKEN.into())).merge(mycel_server::routes::returning(state.clone()));
        tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
        Self { state, base, http: reqwest::Client::builder().redirect(reqwest::redirect::Policy::none()).build().unwrap() }
    }

    async fn api(&self, method: &str, path: &str, body: Value) -> (u16, Value) {
        let answer = self.http.request(method.parse().unwrap(), format!("{}{path}", self.base)).bearer_auth(TOKEN).json(&body).send().await.unwrap();
        (answer.status().as_u16(), answer.json().await.unwrap_or_default())
    }

    async fn set_up(&self, site: &str) {
        let setup = json!({ "authorize_url": format!("{site}/authorize?access_type=offline"), "token_url": format!("{site}/token"), "revoke_url": format!("{site}/revoke"), "client_id": "mycel", "scopes": "books.read books.write" });
        assert_eq!(self.api("PUT", "/api/sign-ins/books", setup).await.0, 204);
        assert_eq!(self.api("POST", "/api/integrations", json!({ "name": "books", "kind": "openapi", "url": format!("{site}/openapi.json") })).await.0, 200);
    }

    /// Follows one redirect and says where it leads.
    async fn follow(&self, url: &str) -> String {
        let answer = self.http.get(url).send().await.unwrap();
        assert_eq!(answer.status(), 303, "{url}");
        answer.headers()["location"].to_str().unwrap().to_string()
    }

    /// The address a person is sent back to once the service let them in.
    async fn come_back(&self) -> String {
        let (status, start) = self.api("POST", "/api/sign-ins/books", Value::Null).await;
        assert_eq!(status, 200);
        self.follow(start["url"].as_str().unwrap()).await
    }

    async fn sign_in(&self) {
        let back = self.come_back().await;
        assert_eq!(self.follow(&back).await, "/app/connections?signed_in=books");
    }

    async fn pay(&self) -> Result<String, String> {
        self.state.integrations.call("books", "pay", json!({})).await.map_err(|e| e.to_string())
    }

    async fn state_shown(&self) -> String {
        self.api("GET", "/api/sign-ins", Value::Null).await.1["sign_ins"][0]["state"].as_str().unwrap().to_string()
    }
}

#[tokio::test]
async fn a_person_signs_in_and_calls_go_out_with_a_token_that_stays_fresh() {
    let ((books, site), office) = (books().await, Office::open(":memory:", &"0a".repeat(32)).await);
    office.set_up(&site).await;
    assert!(office.pay().await.unwrap_err().contains("sign in to books again"));

    // Only a request with the state that was given out, to this very address, once, is taken.
    let back = office.come_back().await;
    assert!(back.starts_with(&format!("{}/oauth/callback?", office.base)));
    let failed = |to: String| assert!(to.starts_with("/app/connections?sign_in_failed="), "{to}");
    failed(office.follow(&format!("{}/oauth/callback?code=x&state=made-up", office.base)).await);
    failed(office.follow(&back.replace("127.0.0.1", "localhost")).await);
    assert_eq!(office.follow(&back).await, "/app/connections?signed_in=books");
    failed(office.follow(&back).await);
    assert_eq!(books.lock().unwrap().issued, 1);
    // One a person started over is no longer good.
    let old = office.come_back().await;
    let _ = office.come_back().await;
    failed(office.follow(&old).await);

    // What comes back hides the token, even if the service repeats it.
    assert_eq!(office.pay().await.unwrap(), "paid with Bearer [hidden]");

    // Near its end the token is renewed first, once for calls made at the same time.
    office.state.integrations.sign_ins.turned_down("books", "access-1").await;
    let (a, b, c) = tokio::join!(office.pay(), office.pay(), office.pay());
    assert!(a.is_ok() && b.is_ok() && c.is_ok(), "{a:?} {b:?} {c:?}");
    assert_eq!(counts(&books), (1, 4));

    // A caller that leaves does not lose the new token: the old one is spent.
    office.state.integrations.sign_ins.turned_down("books", "access-2").await;
    assert!(tokio::time::timeout(Duration::from_millis(20), office.pay()).await.is_err());
    assert!(office.pay().await.is_ok());
    assert_eq!(books.lock().unwrap().renewals, 2);

    // A service that is down for a moment does not end the sign-in.
    books.lock().unwrap().down = true;
    office.state.integrations.sign_ins.turned_down("books", "access-3").await;
    assert!(office.pay().await.unwrap_err().contains("Try again later"));
    books.lock().unwrap().down = false;
    assert!(office.pay().await.is_ok());

    // One that refuses does. Nothing is sent until a person signs in again.
    books.lock().unwrap().refuse = true;
    office.state.integrations.sign_ins.turned_down("books", "access-4").await;
    let (renewals, paid) = counts(&books);
    for _ in 0..3 {
        let why = office.pay().await.unwrap_err();
        assert!(why.contains("sign in to books again") && !why.contains("refresh-"), "{why}");
    }
    assert_eq!((counts(&books), office.state_shown().await.as_str()), ((renewals + 1, paid), "again"));
    books.lock().unwrap().refuse = false;
    office.sign_in().await;
    assert!(office.pay().await.is_ok());

    // Signing out deletes the tokens and has the service end them.
    let last = format!("refresh-{}", books.lock().unwrap().issued);
    assert_eq!(office.api("DELETE", "/api/sign-ins/books", Value::Null).await, (200, json!({ "revoked": true })));
    assert_eq!(books.lock().unwrap().ended, [last]);
    assert_eq!(office.state_shown().await, "signed_out");
    assert!(office.pay().await.is_err());
    // So does disconnecting the service, which forgets the setup too.
    office.sign_in().await;
    assert_eq!(office.api("DELETE", "/api/integrations/books", Value::Null).await.0, 204);
    assert_eq!(books.lock().unwrap().ended.len(), 2);
    assert_eq!(office.api("GET", "/api/sign-ins", Value::Null).await.1["sign_ins"], json!([]));

    let log = serde_json::to_string(&office.state.audit.read_all().unwrap()).unwrap();
    assert!(log.contains("admin.signed_in") && log.contains("admin.signed_out") && !log.contains("access-") && !log.contains("refresh-") && !log.contains("code-"));
}

#[tokio::test]
async fn saved_tokens_are_encrypted_and_the_server_needs_their_key() {
    let folder = std::env::temp_dir().join(format!("mycel-sign-in-{}", uuid::Uuid::new_v4()));
    std::fs::create_dir(&folder).unwrap();
    let file = folder.join("db").to_str().unwrap().to_string();
    let (key, (_, site)) = ("0a".repeat(32), books().await);
    let office = Office::open(&file, &key).await;
    office.set_up(&site).await;
    office.sign_in().await;
    for entry in std::fs::read_dir(&folder).unwrap().filter_map(|e| e.ok()).filter(|e| e.path().is_file()) {
        let text = String::from_utf8_lossy(&std::fs::read(entry.path()).unwrap()).into_owned();
        assert!(!text.contains("access-1") && !text.contains("refresh-1") && !text.contains(SECRET), "{:?}", entry.path());
    }
    drop(office);
    for (given, says) in [(None, "Set MYCEL_TOKEN_KEY"), (Some("0b".repeat(32)), "do not open with this")] {
        let started = build_with(open_db(&file).unwrap(), Arc::new(EchoProvider), settings(given.as_deref(), "http://127.0.0.1:1")).await;
        assert!(started.err().unwrap().to_string().contains(says));
    }
    let office = Office::open(&file, &key).await;
    assert!(office.pay().await.is_ok());
    std::fs::remove_dir_all(&folder).unwrap();
}

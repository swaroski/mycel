//! Signing in to connected services with OAuth 2: the authorization code
//! flow with PKCE.
//!
//! The tokens are kept encrypted with `MYCEL_TOKEN_KEY`, which stays outside
//! the database, and they are never sent anywhere but to the service itself.
//! A token is renewed shortly before it ends, once at a time. When a service
//! refuses to renew it, the service is not called until a person signs in.
//!
//! MINIMAL: the operator types in the addresses and the client id from the
//! service's developer page. The discovery and client registration that the
//! MCP specification describes are worth adding when a service needs them.

use std::collections::BTreeMap;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use base64::Engine;
use base64::prelude::{BASE64_STANDARD, BASE64_URL_SAFE_NO_PAD};
use chrono::Utc;
use ring::aead::{AES_256_GCM, Aad, LessSafeKey, NONCE_LEN, Nonce, UnboundKey};
use ring::rand::{SecureRandom, SystemRandom};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use sha2::{Digest, Sha256};
use uuid::Uuid;

use crate::db::Db;
use crate::integrations::{Tokens, checked_url};
use crate::runner::plain_name;
use crate::tool::ToolError;

pub const RETURN_PATH: &str = "/oauth/callback";
/// A token with less than this left is renewed before it is used.
const MARGIN_SECONDS: i64 = 60;
/// How long a person has to finish signing in.
const PATIENCE: Duration = Duration::from_secs(600);
const MAX_ANSWER_BYTES: usize = 64 << 10;

/// What the server is told about signing in to services.
#[derive(Default)]
pub struct Settings {
    pub key: Option<[u8; 32]>,
    /// Where people reach this server. Services send them back there.
    pub public_url: Option<reqwest::Url>,
    /// Client secrets, by service name.
    pub secrets: Tokens,
}

impl std::fmt::Debug for Settings {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("Settings").field("key", &self.key.is_some()).field("public_url", &self.public_url).field("secrets", &self.secrets).finish()
    }
}

impl Settings {
    pub fn from_env() -> anyhow::Result<Self> {
        let set = |name: &str| std::env::var(name).ok().filter(|v| !v.trim().is_empty());
        let key = set("MYCEL_TOKEN_KEY").map(|text| parse_key(text.trim())).transpose()?;
        let addr = set("MYCEL_ADDR").unwrap_or_else(|| "127.0.0.1:4000".into());
        let public_url = match set("MYCEL_PUBLIC_URL") {
            Some(url) => Some(parse_public(&url)?),
            // On this machine alone, the address is known.
            None => parse_public(&format!("http://{addr}")).ok(),
        };
        let secrets = Tokens::parse(std::env::vars().filter_map(|(key, value)| Some((key.strip_prefix("MYCEL_INTEGRATION_")?.strip_suffix("_CLIENT_SECRET")?.to_string(), value))));
        Ok(Self { key, public_url, secrets })
    }
}

pub fn parse_key(text: &str) -> anyhow::Result<[u8; 32]> {
    let bytes: Option<Vec<u8>> = (text.len() == 64 && text.is_ascii()).then(|| (0..64).step_by(2).map(|i| u8::from_str_radix(&text[i..i + 2], 16).ok()).collect()).flatten();
    bytes.and_then(|b| b.try_into().ok()).ok_or_else(|| anyhow::anyhow!("MYCEL_TOKEN_KEY must be 64 hexadecimal digits. Make one with: openssl rand -hex 32"))
}

pub fn parse_public(url: &str) -> anyhow::Result<reqwest::Url> {
    let url = checked_url(url).map_err(|e| anyhow::anyhow!("MYCEL_PUBLIC_URL: {e}"))?;
    anyhow::ensure!(url.path() == "/" && url.query().is_none() && url.username().is_empty(), "MYCEL_PUBLIC_URL must be a scheme and a host alone, like https://mycel.example.com");
    Ok(url)
}

/// What the service's developer page says, as the operator typed it in.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Setup {
    /// Anything in its query is kept, such as Google's `access_type=offline`.
    pub authorize_url: String,
    pub token_url: String,
    #[serde(default)]
    pub revoke_url: Option<String>,
    pub client_id: String,
    #[serde(default)]
    pub scopes: String,
}

#[derive(Clone, Serialize, Deserialize)]
struct Held {
    access: String,
    refresh: Option<String>,
    /// When `access` ends, in Unix seconds. `None` when the service did not say.
    ends: Option<i64>,
}

struct Entry {
    setup: Setup,
    held: Option<Held>,
    /// The service refused to renew the token.
    again: bool,
}

/// A person who was sent to a service and has not come back yet.
struct Away {
    service: String,
    setup: Setup,
    verifier: String,
    since: Instant,
}

/// One service's sign-in as the web app shows it.
#[derive(Debug, Serialize)]
pub struct Status {
    pub service: String,
    #[serde(flatten)]
    pub setup: Setup,
    pub has_secret: bool,
    /// `signed_out`, `signed_in`, or `again` when a person has to sign in again.
    pub state: String,
    pub changed_at: String,
}

pub struct SignIns {
    db: Db,
    client: reqwest::Client,
    key: Option<LessSafeKey>,
    public_url: Option<reqwest::Url>,
    secrets: Tokens,
    /// Each behind a lock of its own, so that one renewal runs at a time and
    /// every other call to that service waits for it.
    entries: Mutex<BTreeMap<String, Arc<tokio::sync::Mutex<Entry>>>>,
    away: Mutex<BTreeMap<String, Away>>,
}

impl std::fmt::Debug for SignIns {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("SignIns").field("public_url", &self.public_url).finish_non_exhaustive()
    }
}

/// Why the token endpoint gave no token.
enum NoToken {
    /// It said no, with this error code.
    Refused(String),
    /// It could not be reached or understood. It may work later.
    Failed(String),
}

fn refused(why: impl Into<String>) -> ToolError {
    ToolError::Refused(why.into())
}

/// The tokens are bound to where they were set up, so a changed row in the
/// database cannot have them sent elsewhere.
fn bound_to(service: &str, setup: &Setup) -> Vec<u8> {
    serde_json::json!([service, setup.token_url, setup.revoke_url, setup.client_id]).to_string().into_bytes()
}

fn seal(key: &LessSafeKey, service: &str, setup: &Setup, held: &Held) -> anyhow::Result<String> {
    let mut nonce = [0u8; NONCE_LEN];
    SystemRandom::new().fill(&mut nonce).map_err(|_| anyhow::anyhow!("no random numbers are to be had"))?;
    let mut text = serde_json::to_vec(held)?;
    key.seal_in_place_append_tag(Nonce::assume_unique_for_key(nonce), Aad::from(bound_to(service, setup)), &mut text).map_err(|_| anyhow::anyhow!("the tokens could not be encrypted"))?;
    Ok(BASE64_STANDARD.encode([nonce.as_slice(), &text].concat()))
}

fn unseal(key: &LessSafeKey, service: &str, setup: &Setup, sealed: &str) -> Option<Held> {
    let mut bytes = BASE64_STANDARD.decode(sealed).ok()?;
    let nonce = Nonce::try_assume_unique_for_key(bytes.get(..NONCE_LEN)?).ok()?;
    let text = key.open_in_place(nonce, Aad::from(bound_to(service, setup)), &mut bytes[NONCE_LEN..]).ok()?;
    serde_json::from_slice(text).ok()
}

impl SignIns {
    pub async fn open(db: Db, settings: Settings) -> anyhow::Result<Arc<Self>> {
        let key = settings.key.and_then(|k| UnboundKey::new(&AES_256_GCM, &k).ok()).map(LessSafeKey::new);
        let saved: Vec<(String, String, String, Option<String>)> =
            db.run(|conn| conn.prepare("SELECT service, setup, state, sealed FROM sign_ins")?.query_map([], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?)))?.collect()).await?;
        let mut entries = BTreeMap::new();
        for (service, setup, state, sealed) in saved {
            let setup: Setup = serde_json::from_str(&setup)?;
            let held = match (&sealed, &key) {
                (None, _) => None,
                (Some(_), None) => anyhow::bail!("the database holds encrypted tokens for {service}. Set MYCEL_TOKEN_KEY to the key they were encrypted with"),
                (Some(sealed), Some(key)) => Some(unseal(key, &service, &setup, sealed).ok_or_else(|| anyhow::anyhow!("the tokens saved for {service} do not open with this MYCEL_TOKEN_KEY. Set it to the key they were encrypted with"))?),
            };
            entries.insert(service, Arc::new(tokio::sync::Mutex::new(Entry { setup, held, again: state == "again" })));
        }
        // A redirect could carry a token to another host.
        let client = reqwest::Client::builder().timeout(Duration::from_secs(20)).redirect(reqwest::redirect::Policy::none()).build()?;
        Ok(Arc::new(Self { db, client, key, public_url: settings.public_url, secrets: settings.secrets, entries: Mutex::new(entries), away: Default::default() }))
    }

    fn entry(&self, service: &str) -> Option<Arc<tokio::sync::Mutex<Entry>>> {
        self.entries.lock().unwrap_or_else(|e| e.into_inner()).get(service).cloned()
    }

    /// The address to register with a service, exactly as it is sent.
    pub fn return_address(&self) -> Option<String> {
        Some(self.public_url.as_ref()?.join(RETURN_PATH).ok()?.to_string())
    }

    /// What the operator still has to set on the server before anybody can sign in.
    pub fn missing(&self) -> Option<&'static str> {
        match (&self.key, &self.public_url) {
            (None, _) => Some("Set MYCEL_TOKEN_KEY on the server, so that tokens can be encrypted. Make one with: openssl rand -hex 32"),
            (_, None) => Some("Set MYCEL_PUBLIC_URL on the server to the https address people open it at."),
            _ => None,
        }
    }

    pub async fn list(&self) -> anyhow::Result<Vec<Status>> {
        let rows: Vec<(String, String, String, String)> =
            self.db.run(|conn| conn.prepare("SELECT service, setup, state, changed_at FROM sign_ins ORDER BY service")?.query_map([], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?)))?.collect()).await?;
        rows.into_iter().map(|(service, setup, state, changed_at)| Ok(Status { has_secret: self.secrets.get(&service).is_some(), setup: serde_json::from_str(&setup)?, service, state, changed_at })).collect()
    }

    /// Says how `service` is signed in to. Tokens from an earlier setup end.
    pub async fn set_up(&self, service: &str, mut setup: Setup) -> Result<(), ToolError> {
        if !plain_name(service) {
            return Err(refused("a service name is lower-case letters, digits and hyphens"));
        }
        setup.revoke_url = setup.revoke_url.filter(|u| !u.trim().is_empty());
        for url in [Some(&mut setup.authorize_url), Some(&mut setup.token_url), setup.revoke_url.as_mut()].into_iter().flatten() {
            *url = checked_url(url)?.to_string();
        }
        setup.client_id = setup.client_id.trim().to_string();
        if setup.client_id.is_empty() || setup.client_id.len() > 500 || setup.scopes.len() > 2000 {
            return Err(refused("the client id is missing, or something is far too long"));
        }
        self.sign_out(service).await?;
        let row = (service.to_string(), serde_json::to_string(&setup).unwrap_or_default(), Utc::now().to_rfc3339());
        self.db
            .run(move |conn| conn.execute("INSERT INTO sign_ins (service, setup, state, changed_at) VALUES (?1, ?2, 'signed_out', ?3) ON CONFLICT(service) DO UPDATE SET setup = excluded.setup, state = 'signed_out', sealed = NULL, changed_at = excluded.changed_at", row))
            .await
            .map_err(|e| refused(format!("could not save the sign-in: {e}")))?;
        self.entries.lock().unwrap_or_else(|e| e.into_inner()).insert(service.to_string(), Arc::new(tokio::sync::Mutex::new(Entry { setup, held: None, again: false })));
        Ok(())
    }

    /// Where to send the person who signs in to `service`.
    pub async fn start(&self, service: &str) -> Result<String, ToolError> {
        if let Some(missing) = self.missing() {
            return Err(refused(missing));
        }
        let (Some(entry), Some(back)) = (self.entry(service), self.return_address()) else { return Err(refused(format!("no sign-in is set up for {service}"))) };
        let setup = entry.lock().await.setup.clone();
        let random = || format!("{}{}", Uuid::new_v4().simple(), Uuid::new_v4().simple());
        let (state, verifier) = (random(), random());
        let mut url = checked_url(&setup.authorize_url)?;
        {
            let mut query = url.query_pairs_mut();
            query.append_pair("response_type", "code").append_pair("client_id", &setup.client_id).append_pair("redirect_uri", &back).append_pair("state", &state);
            query.append_pair("code_challenge", &BASE64_URL_SAFE_NO_PAD.encode(Sha256::digest(&verifier))).append_pair("code_challenge_method", "S256");
            if !setup.scopes.trim().is_empty() {
                query.append_pair("scope", setup.scopes.trim());
            }
        }
        let mut away = self.away.lock().unwrap_or_else(|e| e.into_inner());
        // One person at a time per service: starting again ends the earlier try.
        away.retain(|_, a| a.since.elapsed() < PATIENCE && a.service != service);
        away.insert(state, Away { service: service.to_string(), setup, verifier, since: Instant::now() });
        Ok(url.into())
    }

    /// A person came back from a service. Returns its name once the tokens are
    /// saved. `host` is the address that the request was made to.
    pub async fn finish(&self, host: &str, state: &str, code: Option<&str>) -> Result<String, String> {
        let here = self.public_url.as_ref().map(|u| u.authority().to_string());
        if here.as_deref() != Some(host) {
            return Err("The service sent you to an address that is not this server's own.".into());
        }
        // Taken out, so it is good for one try.
        let away = self.away.lock().unwrap_or_else(|e| e.into_inner()).remove(state).filter(|a| a.since.elapsed() < PATIENCE);
        let away = away.ok_or("This sign-in was not started here, or it took too long. Start again.")?;
        let service = away.service;
        let code = code.ok_or_else(|| format!("{service} did not let you sign in. Nothing was saved."))?;
        let back = self.return_address().unwrap_or_default();
        let form = [("grant_type", "authorization_code"), ("code", code), ("redirect_uri", &back), ("code_verifier", &away.verifier)];
        let held = match self.ask(&service, &away.setup, &form).await {
            Ok(held) => held,
            Err(NoToken::Refused(why) | NoToken::Failed(why)) => return Err(format!("{service} gave no token: {why}.")),
        };
        let entry = self.entry(&service).ok_or("The service was disconnected meanwhile.")?;
        let mut entry = entry.lock().await;
        if entry.setup != away.setup {
            return Err("The sign-in was set up anew meanwhile. Start again.".into());
        }
        self.save(&service, &entry.setup, "signed_in", Some(&held)).await.map_err(|e| format!("The sign-in could not be saved: {e}."))?;
        (entry.held, entry.again) = (Some(held), false);
        Ok(service)
    }

    /// The token for a call to `service`, renewed first if it is about to end.
    /// `None` when no sign-in is set up for it.
    pub async fn token(self: &Arc<Self>, service: &str) -> Result<Option<String>, ToolError> {
        let Some(entry) = self.entry(service) else { return Ok(None) };
        let mut entry = entry.lock_owned().await;
        let again = || refused(format!("nothing was sent, because a person has to sign in to {service} again on the Connections page"));
        let Some(held) = entry.held.clone().filter(|_| !entry.again) else { return Err(again()) };
        if held.ends.is_none_or(|ends| ends - Utc::now().timestamp() > MARGIN_SECONDS) {
            return Ok(Some(held.access));
        }
        let (all, service) = (self.clone(), service.to_string());
        // A task of its own. Many services give a new refresh token each time
        // and end the old one, so the answer is saved even if the caller left.
        let renewed = tokio::spawn(async move {
            let answer = match &held.refresh {
                Some(refresh) => all.ask(&service, &entry.setup, &[("grant_type", "refresh_token"), ("refresh_token", refresh)]).await,
                None => Err(NoToken::Refused("no_refresh_token".into())),
            };
            match answer {
                Ok(mut new) => {
                    new.refresh = new.refresh.or(held.refresh);
                    // In memory it still serves until a restart, so the call goes on.
                    if let Err(e) = all.save(&service, &entry.setup, "signed_in", Some(&new)).await {
                        tracing::error!(%service, error = %e, "a renewed token could not be saved");
                    }
                    entry.held = Some(new.clone());
                    Ok(Some(new.access))
                }
                Err(NoToken::Refused(why)) => {
                    tracing::warn!(%service, %why, "the service refused to renew its token; a person has to sign in again");
                    (entry.held, entry.again) = (None, true);
                    if let Err(e) = all.save(&service, &entry.setup, "again", None).await {
                        tracing::error!(%service, error = %e, "a refused sign-in could not be saved");
                    }
                    Err(true)
                }
                Err(NoToken::Failed(why)) => {
                    tracing::warn!(%service, %why, "a token could not be renewed");
                    Err(false)
                }
            }
        });
        match renewed.await {
            Ok(Ok(token)) => Ok(token),
            Ok(Err(true)) => Err(again()),
            _ => Err(refused("nothing was sent, because the service did not renew its token. Try again later")),
        }
    }

    /// The service did not take this token, so the next call renews it first.
    pub async fn turned_down(&self, service: &str, token: &str) {
        let Some(entry) = self.entry(service) else { return };
        if let Some(held) = entry.lock().await.held.as_mut().filter(|h| h.access == token) {
            held.ends = Some(0);
        }
    }

    /// Deletes the tokens for `service`, then asks it to end them. Says whether
    /// it did, or `None` when there was nothing to end or nowhere to ask.
    pub async fn sign_out(&self, service: &str) -> Result<Option<bool>, ToolError> {
        self.away.lock().unwrap_or_else(|e| e.into_inner()).retain(|_, a| a.service != service);
        let Some(entry) = self.entry(service) else { return Ok(None) };
        let mut entry = entry.lock().await;
        self.save(service, &entry.setup, "signed_out", None).await.map_err(|e| refused(format!("the tokens could not be deleted: {e}")))?;
        entry.again = false;
        let (Some(held), Some(url)) = (entry.held.take(), entry.setup.revoke_url.clone()) else { return Ok(None) };
        // Ending the refresh token ends what came from it.
        let (token, hint) = match held.refresh {
            Some(refresh) => (refresh, "refresh_token"),
            None => (held.access, "access_token"),
        };
        let answer = self.identified(service, &entry.setup, &url, &[("token", &token), ("token_type_hint", hint)]).send().await;
        Ok(Some(answer.is_ok_and(|r| r.status().is_success())))
    }

    /// Forgets how `service` is signed in to, after signing out.
    pub async fn remove(&self, service: &str) -> Result<Option<bool>, ToolError> {
        let revoked = self.sign_out(service).await?;
        self.entries.lock().unwrap_or_else(|e| e.into_inner()).remove(service);
        let name = service.to_string();
        self.db.run(move |conn| conn.execute("DELETE FROM sign_ins WHERE service = ?1", [name])).await.map_err(|e| refused(e.to_string()))?;
        Ok(revoked)
    }

    async fn save(&self, service: &str, setup: &Setup, state: &'static str, held: Option<&Held>) -> anyhow::Result<()> {
        let sealed = match (held, &self.key) {
            (None, _) => None,
            (Some(held), Some(key)) => Some(seal(key, service, setup, held)?),
            (Some(_), None) => anyhow::bail!("MYCEL_TOKEN_KEY is not set"),
        };
        let row = (service.to_string(), state, sealed, Utc::now().to_rfc3339());
        self.db.run(move |conn| conn.execute("UPDATE sign_ins SET state = ?2, sealed = ?3, changed_at = ?4 WHERE service = ?1", row)).await?;
        Ok(())
    }

    /// A form sent as this server's own client: with its secret when it has
    /// one, as a header, which the specification has every service accept.
    fn identified(&self, service: &str, setup: &Setup, url: &str, form: &[(&str, &str)]) -> reqwest::RequestBuilder {
        let mut form = form.to_vec();
        let request = self.client.post(url).header("accept", "application/json");
        match self.secrets.get(service) {
            Some(secret) => request.basic_auth(&setup.client_id, Some(secret)).form(&form),
            None => {
                form.push(("client_id", &setup.client_id));
                request.form(&form)
            }
        }
    }

    /// Asks the token endpoint. What it says is never repeated, apart from
    /// its error code, since it may hold a token.
    async fn ask(&self, service: &str, setup: &Setup, form: &[(&str, &str)]) -> Result<Held, NoToken> {
        let failed = |why: &str| NoToken::Failed(why.to_string());
        let mut answer = self.identified(service, setup, &setup.token_url, form).send().await.map_err(|_| failed("it did not answer"))?;
        let (status, mut body) = (answer.status(), Vec::new());
        while let Some(chunk) = answer.chunk().await.map_err(|_| failed("its answer broke off"))? {
            body.extend_from_slice(&chunk);
            if body.len() > MAX_ANSWER_BYTES {
                return Err(failed("its answer was far too long"));
            }
        }
        let body: Value = serde_json::from_slice(&body).unwrap_or_default();
        if status.is_client_error() && !matches!(status.as_u16(), 408 | 429) {
            let code = body["error"].as_str().filter(|c| c.len() <= 40 && c.bytes().all(|b| b.is_ascii_lowercase() || b == b'_'));
            // The person's sign-in is still good. The server's own secret is not.
            if code == Some("invalid_client") {
                return Err(failed("it does not know this server. Check the client id and MYCEL_INTEGRATION_<NAME>_CLIENT_SECRET"));
            }
            return Err(NoToken::Refused(code.map_or_else(|| status.to_string(), String::from)));
        }
        let usable = |v: &Value| v.as_str().filter(|t| !t.is_empty() && t.bytes().all(|b| b.is_ascii_graphic())).map(String::from);
        match usable(&body["access_token"]) {
            Some(access) if status.is_success() && body["token_type"].as_str().is_some_and(|t| t.eq_ignore_ascii_case("bearer")) => {
                Ok(Held { access, refresh: usable(&body["refresh_token"]), ends: body["expires_in"].as_i64().or_else(|| body["expires_in"].as_str()?.parse().ok()).map(|s| Utc::now().timestamp().saturating_add(s)) })
            }
            _ => Err(failed(&format!("it answered {status} without a bearer token"))),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn tokens_open_only_with_their_key_and_where_they_belong() {
        let key = |text: &str| LessSafeKey::new(UnboundKey::new(&AES_256_GCM, &parse_key(text).unwrap()).unwrap());
        let (ours, other) = (key(&"0a".repeat(32)), key(&"0b".repeat(32)));
        let setup = Setup { authorize_url: "https://a.example/".into(), token_url: "https://a.example/token".into(), revoke_url: None, client_id: "me".into(), scopes: String::new() };
        let sealed = seal(&ours, "books", &setup, &Held { access: "the-access-token".into(), refresh: None, ends: None }).unwrap();
        assert_eq!(unseal(&ours, "books", &setup, &sealed).unwrap().access, "the-access-token");
        let moved = Setup { token_url: "https://evil.example/token".into(), ..setup.clone() };
        assert!(unseal(&other, "books", &setup, &sealed).is_none() && unseal(&ours, "bank", &setup, &sealed).is_none() && unseal(&ours, "books", &moved, &sealed).is_none() && unseal(&ours, "books", &setup, "AA==").is_none());
        for bad in ["", "abc", &"zz".repeat(32), &"é".repeat(32)] {
            assert!(parse_key(bad).is_err(), "{bad}");
        }
        assert!(parse_public("https://m.example").is_ok() && parse_public("http://127.0.0.1:4000").is_ok());
        for bad in ["http://m.example", "https://m.example/app", "https://m.example?x=1"] {
            assert!(parse_public(bad).is_err(), "{bad}");
        }
    }
}

//! A mailbox per agent. Each agent has its own address, `{name}@{domain}`,
//! reads only its own inbox and sends only from its own address. Mail
//! between this server's agents is delivered here; mail to anyone else
//! leaves through a mail provider's HTTP API, when one is configured.

use std::time::Duration;

use async_trait::async_trait;
use chrono::Utc;
use serde_json::json;

use axum::http::StatusCode;

use crate::db::Db;
use crate::tool::{MAIL_READ, MAIL_SEND, Tool, ToolError, clip};

/// The address policy changes are forwarded to, before the @.
pub const DESK: &str = "requests";

const MAX_SUBJECT_CHARS: usize = 200;
const MAX_BODY_CHARS: usize = 20_000;
/// How many messages, and how much of each, one look at the inbox shows.
const INBOX_MESSAGES: usize = 10;
const INBOX_BODY_CHARS: usize = 1000;

#[derive(Clone)]
pub struct MailConfig {
    /// Agents get `{name}@{domain}`.
    pub domain: String,
    /// Base URL and key of a Resend-compatible API, for mail to addresses
    /// outside `domain`.
    pub api: Option<(String, String)>,
    /// The signing secret of the provider's webhook for mail coming in,
    /// `whsec_` followed by base64.
    pub webhook_secret: Option<String>,
}

/// How far a webhook's timestamp may be from this server's clock.
const WEBHOOK_TOLERANCE_SECONDS: i64 = 300;

/// HMAC-SHA256 as RFC 2104 defines it.
fn hmac_sha256(key: &[u8], message: &[u8]) -> [u8; 32] {
    use sha2::{Digest, Sha256};
    let mut block = [0u8; 64];
    match key.len() > block.len() {
        true => block[..32].copy_from_slice(&Sha256::digest(key)),
        false => block[..key.len()].copy_from_slice(key),
    }
    let inner = Sha256::new().chain_update(block.map(|b| b ^ 0x36)).chain_update(message).finalize();
    Sha256::new().chain_update(block.map(|b| b ^ 0x5c)).chain_update(inner).finalize().into()
}

/// The signature a provider puts on a webhook: the HMAC of
/// `id.timestamp.body` in base64. This is the Svix scheme, which Resend uses.
pub fn webhook_signature(key: &[u8], id: &str, timestamp: &str, body: &[u8]) -> String {
    use base64::Engine;
    let signed = [id.as_bytes(), b".", timestamp.as_bytes(), b".", body].concat();
    base64::engine::general_purpose::STANDARD.encode(hmac_sha256(key, &signed))
}

pub(crate) fn webhook_key(secret: &str) -> Option<Vec<u8>> {
    use base64::Engine;
    base64::engine::general_purpose::STANDARD.decode(secret.strip_prefix("whsec_").unwrap_or(secret)).ok().filter(|key| !key.is_empty())
}

impl std::fmt::Debug for MailConfig {
    // The key stays out of logs.
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("MailConfig").field("domain", &self.domain).finish_non_exhaustive()
    }
}

impl MailConfig {
    /// `MYCEL_MAIL_DOMAIN` turns mail on. `RESEND_API_KEY` adds delivery to
    /// outside addresses, and `MYCEL_MAIL_API` points it at a compatible API.
    pub fn from_env() -> Option<Self> {
        let var = |k: &str| std::env::var(k).ok().map(|v| v.trim().to_string()).filter(|v| !v.is_empty());
        let domain = var("MYCEL_MAIL_DOMAIN")?.to_ascii_lowercase();
        let api = var("RESEND_API_KEY")
            .map(|key| (var("MYCEL_MAIL_API").unwrap_or_else(|| "https://api.resend.com".into()), key));
        Some(Self { domain, api, webhook_secret: var("MYCEL_MAIL_WEBHOOK_SECRET") })
    }
}

/// Splits `name@domain`, or the address inside `Name <name@domain>`.
/// Anything that is not one plain address is refused, so a recipient field
/// cannot carry a second recipient or a header.
pub fn split_address(address: &str) -> Option<(&str, &str)> {
    let address = match address.rsplit_once('<') {
        Some((_, inner)) => inner.strip_suffix('>')?,
        None => address,
    };
    let (local, domain) = address.trim().split_once('@')?;
    let plain = |s: &str, also: &str| !s.is_empty() && s.chars().all(|c| c.is_ascii_alphanumeric() || also.contains(c));
    (local.len() + domain.len() < 254 && plain(local, "._+-") && plain(domain, ".-") && domain.contains('.'))
        .then_some((local, domain))
}

/// What a message's `Authentication-Results` header says about its sender.
/// `None` when the provider passes no such header on.
fn proven(headers: &serde_json::Value) -> Option<bool> {
    let named = |name: &str| name.eq_ignore_ascii_case("authentication-results");
    let text = match headers {
        serde_json::Value::Object(all) => all.iter().find(|(name, _)| named(name)).map(|(_, value)| value.to_string()),
        serde_json::Value::Array(all) => all.iter().find(|h| h["name"].as_str().is_some_and(named)).map(|h| h["value"].to_string()),
        _ => None,
    }?
    .to_ascii_lowercase();
    match (text.contains("dmarc=pass"), text.contains("dmarc=fail")) {
        (true, false) => Some(true),
        (_, true) => Some(false),
        _ => None,
    }
}

#[derive(Debug, Clone)]
pub struct Mailbox {
    db: Db,
    config: MailConfig,
    client: reqwest::Client,
    /// Webhooks filed in the last few minutes, by id, so a copy is dropped.
    seen: std::sync::Arc<std::sync::Mutex<std::collections::HashMap<String, i64>>>,
    /// Whether [`DESK`] takes mail.
    desk: bool,
}

impl Mailbox {
    pub fn new(db: Db, config: MailConfig) -> anyhow::Result<Self> {
        if split_address(&format!("agent@{}", config.domain)).is_none() {
            anyhow::bail!("MYCEL_MAIL_DOMAIN {:?} is not a domain name", config.domain);
        }
        if config.webhook_secret.as_deref().is_some_and(|secret| webhook_key(secret).is_none()) {
            anyhow::bail!("MYCEL_MAIL_WEBHOOK_SECRET is not a signing secret. It is whsec_ followed by base64");
        }
        let client = reqwest::Client::builder().timeout(Duration::from_secs(15)).build()?;
        Ok(Self { db, config, client, seen: Default::default(), desk: false })
    }

    pub fn with_desk(mut self, desk: bool) -> Self {
        self.desk = desk;
        self
    }

    pub fn domain(&self) -> &str {
        &self.config.domain
    }

    /// Whether mail can leave the server for addresses outside the domain.
    pub fn sends_outside(&self) -> bool {
        self.config.api.is_some()
    }

    pub fn address(&self, agent: &str) -> String {
        format!("{agent}@{}", self.config.domain)
    }

    fn is_local(&self, domain: &str) -> bool {
        domain.eq_ignore_ascii_case(&self.config.domain)
    }

    /// Hands one email to the mail provider.
    pub async fn send_outside(&self, from: &str, to: &str, subject: &str, body: &str) -> Result<(), ToolError> {
        let Some((base, key)) = &self.config.api else {
            return Err(ToolError::Refused("this server only delivers mail between its own agents: no outside mail provider is configured".into()));
        };
        let message = json!({
            "from": from,
            "to": [to],
            "subject": subject.chars().take(MAX_SUBJECT_CHARS).collect::<String>(),
            "text": body.chars().take(MAX_BODY_CHARS).collect::<String>(),
        });
        self.client.post(format!("{}/emails", base.trim_end_matches('/'))).bearer_auth(key).json(&message).send().await?.error_for_status()?;
        Ok(())
    }

    /// Puts a message in the inbox of the agent `to` names. `Ok(false)` when
    /// `to` is not the address of a working agent on this server.
    pub async fn deliver(&self, from: &str, to: &str, subject: &str, body: &str) -> anyhow::Result<bool> {
        self.file(from, to, subject, body, None).await
    }

    /// [`Self::deliver`], with what the mail provider says about the sender's address.
    async fn file(&self, from: &str, to: &str, subject: &str, body: &str, proven: Option<bool>) -> anyhow::Result<bool> {
        let Some((name, domain)) = split_address(to) else { return Ok(false) };
        if !self.is_local(domain) {
            return Ok(false);
        }
        let desk = self.desk && name.eq_ignore_ascii_case(DESK);
        let row = (
            if desk { DESK.to_string() } else { name.to_string() },
            from.to_string(),
            subject.replace(['\r', '\n'], " ").chars().take(MAX_SUBJECT_CHARS).collect::<String>(),
            body.chars().take(MAX_BODY_CHARS).collect::<String>(),
            Utc::now().to_rfc3339(),
        );
        let stored = self
            .db
            .run(move |conn| {
                conn.execute(
                    "INSERT INTO mail (agent, sender, subject, body, received_at, proven) SELECT ?1, ?2, ?3, ?4, ?5, ?6 \
                     WHERE ?7 OR EXISTS (SELECT 1 FROM agents WHERE name = ?1 AND status != 'Terminated')",
                    rusqlite::params![row.0, row.1, row.2, row.3, row.4, proven, desk],
                )
            })
            .await?;
        Ok(stored == 1)
    }

    /// Takes the provider's `email.received` webhook. The signature is
    /// checked first. The webhook carries no body, so the message is then
    /// fetched from the provider and filed for each agent of ours it names.
    /// Returns how many inboxes it reached.
    pub async fn receive(&self, id: &str, timestamp: &str, signatures: &str, raw: &[u8]) -> Result<usize, (StatusCode, String)> {
        let refuse = |status: StatusCode, why: &str| Err((status, why.to_string()));
        let Some(key) = self.config.webhook_secret.as_deref().and_then(webhook_key) else {
            return refuse(StatusCode::NOT_FOUND, "no webhook secret is configured: set MYCEL_MAIL_WEBHOOK_SECRET");
        };
        let now = Utc::now().timestamp();
        if !timestamp.parse::<i64>().is_ok_and(|sent| (now - sent).abs() <= WEBHOOK_TOLERANCE_SECONDS) {
            return refuse(StatusCode::UNAUTHORIZED, "the timestamp is missing or too far from this server's clock");
        }
        let expected = webhook_signature(&key, id, timestamp, raw);
        // Compared in full each time, so the time taken says nothing about how close a guess was.
        let same = |given: &str| given.len() == expected.len() && given.bytes().zip(expected.bytes()).fold(0, |diff, (a, b)| diff | (a ^ b)) == 0;
        if id.is_empty() || !signatures.split(' ').filter_map(|entry| entry.strip_prefix("v1,")).any(same) {
            return refuse(StatusCode::UNAUTHORIZED, "the signature does not match");
        }
        // It is the provider's. A second copy of one already filed is dropped.
        {
            let mut seen = self.seen.lock().unwrap_or_else(|e| e.into_inner());
            seen.retain(|_, at| now - *at <= WEBHOOK_TOLERANCE_SECONDS);
            if seen.contains_key(id) {
                return Ok(0);
            }
        }
        let event: serde_json::Value = serde_json::from_slice(raw).map_err(|e| (StatusCode::BAD_REQUEST, format!("the webhook is not JSON: {e}")))?;
        if event["type"] != "email.received" {
            return Ok(0);
        }
        let data = &event["data"];
        // It goes into an address, so it has to be an id and nothing else.
        let email = data["email_id"].as_str().unwrap_or_default();
        if email.is_empty() || email.len() > 64 || !email.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-') {
            return refuse(StatusCode::BAD_REQUEST, "email_id is not an id");
        }
        let Some((api, api_key)) = &self.config.api else {
            return refuse(StatusCode::SERVICE_UNAVAILABLE, "the message can only be read with the provider's key: set RESEND_API_KEY");
        };
        let gateway = |why: String| (StatusCode::BAD_GATEWAY, why);
        let fetched = self.client.get(format!("{api}/emails/receiving/{email}")).bearer_auth(api_key).send().await.map_err(|e| gateway(format!("the mail provider did not answer: {e}")))?;
        if !fetched.status().is_success() {
            return Err(gateway(format!("the mail provider answered {}", fetched.status())));
        }
        let message: serde_json::Value = fetched.json().await.map_err(|e| gateway(format!("the mail provider's answer cannot be read: {e}")))?;
        let body = match message["text"].as_str().filter(|text| !text.trim().is_empty()) {
            Some(text) => text.to_string(),
            None => crate::tool::html_to_text(message["html"].as_str().unwrap_or_default()),
        };
        let sender = data["from"].as_str().unwrap_or_default();
        let from = match split_address(sender) {
            Some((local, domain)) => format!("{local}@{domain}"),
            None => sender.chars().filter(|c| !c.is_control()).take(MAX_SUBJECT_CHARS).collect(),
        };
        let subject = data["subject"].as_str().unwrap_or_default();
        let named = ["to", "cc", "received_for"].into_iter().flat_map(|field| data[field].as_array().into_iter().flatten()).filter_map(serde_json::Value::as_str);
        // One copy for each agent, however often the message names it.
        let (mut tried, mut reached) = (Vec::new(), 0);
        for to in named {
            let Some(address) = split_address(to).map(|(local, domain)| format!("{local}@{domain}").to_ascii_lowercase()) else { continue };
            if tried.contains(&address) {
                continue;
            }
            if self.file(&from, &address, subject, &body, proven(&message["headers"])).await.map_err(|e| (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()))? {
                reached += 1;
            }
            tried.push(address);
        }
        self.seen.lock().unwrap_or_else(|e| e.into_inner()).insert(id.to_string(), now);
        Ok(reached)
    }
}

#[cfg(test)]
mod webhook_tests {
    use super::*;

    #[test]
    fn a_webhook_signature_is_the_hmac_the_provider_would_make() {
        // RFC 4231, test case 2.
        let mac: String = hmac_sha256(b"Jefe", b"what do ya want for nothing?").iter().map(|b| format!("{b:02x}")).collect();
        assert_eq!(mac, "5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843");
        // A key longer than a block is hashed first: RFC 4231, test case 6.
        let long: String = hmac_sha256(&[0xaa; 131], b"Test Using Larger Than Block-Size Key - Hash Key First").iter().map(|b| format!("{b:02x}")).collect();
        assert_eq!(long, "60e431591ee0b67f0d8a26aacbf5b77f8e0bc6213728c5140546040f0ee37f54");
        // The example in Svix's guide to checking a webhook by hand.
        let key = webhook_key("whsec_MfKQ9r8GKYqrTwjUPD8ILPZIo2LaLaSw").unwrap();
        let body = br#"{"test": 2432232314}"#;
        assert_eq!(webhook_signature(&key, "msg_p5jXN8AQM9LWM0D4loKWxJek", "1614265330", body), "g0hM9SsE+OTPJTGt/tmIKtSyZlE3uFJELVlNIOLJ1OE=");
        assert!(webhook_key("whsec_not base64!").is_none() && webhook_key("whsec_").is_none());
    }
}

fn scope(agent: Option<&str>) -> String {
    match agent {
        Some(name) => format!("mail://{name}/*"),
        None => "mail://*".into(),
    }
}

/// Sends one email from the calling agent's own address.
#[derive(Debug)]
pub struct Send(pub Mailbox);

#[async_trait]
impl Tool for Send {
    fn capability(&self) -> &'static str {
        MAIL_SEND
    }
    fn description(&self) -> &'static str {
        "sends email from the agent's own address"
    }
    fn usage(&self) -> String {
        "the word mail followed by `recipient address | subject | body` on one line (write \\n for a line break), to send an email from your own address once a person has approved it".into()
    }
    fn providers(&self) -> &'static [&'static str] {
        &["mail-sender"]
    }
    fn scope(&self, agent: Option<&str>) -> String {
        scope(agent)
    }
    fn resource(&self, agent: &str, input: &str) -> String {
        format!("mail://{agent}/to/{}", input.split('|').next().unwrap_or_default().trim())
    }

    async fn call(&self, agent: &str, input: &str) -> Result<String, ToolError> {
        let refuse = |why: String| Err(ToolError::Refused(why));
        let mut parts = input.splitn(3, '|').map(str::trim);
        let (Some(to), Some(subject), Some(body)) = (parts.next(), parts.next(), parts.next()) else {
            return refuse("an email is written as: mail recipient address | subject | body".into());
        };
        // A bare address only: the display-name form is for mail coming in.
        let Some((_, domain)) = split_address(to).filter(|_| !to.contains('<')) else {
            return refuse(format!("{to:?} is not one email address"));
        };
        if subject.is_empty() || body.is_empty() {
            return refuse("an email needs a subject and a body".into());
        }
        let from = self.0.address(agent);
        let body = body.replace("\\n", "\n");
        if self.0.is_local(domain) {
            return match self.0.deliver(&from, to, subject, &body).await {
                Ok(true) => Ok(format!("Delivered to {to}.")),
                Ok(false) => refuse(format!("no agent here has the address {to}")),
                Err(e) => refuse(format!("the mailbox is unavailable: {e}")),
            };
        }
        self.0.send_outside(&from, to, subject, &body).await?;
        Ok(format!("Sent to {to}."))
    }
}

/// Reads the mail sent to the calling agent's own address.
#[derive(Debug)]
pub struct Inbox(pub Mailbox);

#[async_trait]
impl Tool for Inbox {
    fn capability(&self) -> &'static str {
        MAIL_READ
    }
    fn description(&self) -> &'static str {
        "reads mail sent to the agent's own address"
    }
    fn usage(&self) -> String {
        "the word inbox alone, to see your own email address and read the mail sent to it".into()
    }
    fn providers(&self) -> &'static [&'static str] {
        &["mail-reader"]
    }
    fn scope(&self, agent: Option<&str>) -> String {
        scope(agent)
    }
    fn resource(&self, agent: &str, _input: &str) -> String {
        format!("mail://{agent}/inbox")
    }

    async fn call(&self, agent: &str, _input: &str) -> Result<String, ToolError> {
        let name = agent.to_string();
        let messages = self
            .0
            .db
            .run(move |conn| {
                conn.prepare("SELECT sender, subject, body, received_at FROM mail WHERE agent = ?1 ORDER BY id DESC LIMIT ?2")?
                    .query_map(rusqlite::params![name, INBOX_MESSAGES as i64], |r| {
                        let body: String = r.get(2)?;
                        Ok(format!(
                            "From: {}\nSubject: {}\nReceived: {}\n\n{}",
                            r.get::<_, String>(0)?,
                            r.get::<_, String>(1)?,
                            r.get::<_, String>(3)?,
                            body.chars().take(INBOX_BODY_CHARS).collect::<String>(),
                        ))
                    })?
                    .collect::<Result<Vec<_>, _>>()
            })
            .await
            .map_err(|e| ToolError::Refused(format!("the mailbox is unavailable: {e}")))?;
        let address = self.0.address(agent);
        Ok(clip(&match messages.is_empty() {
            true => format!("Your address is {address}. No mail yet."),
            false => format!("Your address is {address}. Newest first:\n\n{}", messages.join("\n\n---\n\n")),
        }))
    }
}

#[cfg(test)]
mod tests {
    use super::split_address;

    #[test]
    fn only_one_plain_address_is_an_address() {
        assert_eq!(split_address("worker-1@agents.example.com"), Some(("worker-1", "agents.example.com")));
        assert_eq!(split_address("Dana Lee <dana.lee+x@example.com>"), Some(("dana.lee+x", "example.com")));
        for bad in ["", "nobody", "@example.com", "a@localhost", "a@b.c, d@e.f", "a@b.c\nBcc: d@e.f", "a b@c.d", "<a@b.c", "a@b.c>"] {
            assert_eq!(split_address(bad), None, "{bad:?}");
        }
    }
}

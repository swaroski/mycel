//! A mailbox per agent. Each agent has its own address, `{name}@{domain}`,
//! reads only its own inbox and sends only from its own address. Mail
//! between this server's agents is delivered here; mail to anyone else
//! leaves through a mail provider's HTTP API, when one is configured.

use std::time::Duration;

use async_trait::async_trait;
use chrono::Utc;
use serde_json::json;

use crate::db::Db;
use crate::tool::{MAIL_READ, MAIL_SEND, Tool, ToolError, clip};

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
        Some(Self { domain, api })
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

#[derive(Debug, Clone)]
pub struct Mailbox {
    db: Db,
    config: MailConfig,
    client: reqwest::Client,
}

impl Mailbox {
    pub fn new(db: Db, config: MailConfig) -> anyhow::Result<Self> {
        if split_address(&format!("agent@{}", config.domain)).is_none() {
            anyhow::bail!("MYCEL_MAIL_DOMAIN {:?} is not a domain name", config.domain);
        }
        let client = reqwest::Client::builder().timeout(Duration::from_secs(15)).build()?;
        Ok(Self { db, config, client })
    }

    pub fn address(&self, agent: &str) -> String {
        format!("{agent}@{}", self.config.domain)
    }

    fn is_local(&self, domain: &str) -> bool {
        domain.eq_ignore_ascii_case(&self.config.domain)
    }

    /// Puts a message in the inbox of the agent `to` names. `Ok(false)` when
    /// `to` is not the address of a working agent on this server.
    pub async fn deliver(&self, from: &str, to: &str, subject: &str, body: &str) -> anyhow::Result<bool> {
        let Some((name, domain)) = split_address(to) else { return Ok(false) };
        if !self.is_local(domain) {
            return Ok(false);
        }
        let row = (
            name.to_string(),
            from.to_string(),
            subject.replace(['\r', '\n'], " ").chars().take(MAX_SUBJECT_CHARS).collect::<String>(),
            body.chars().take(MAX_BODY_CHARS).collect::<String>(),
            Utc::now().to_rfc3339(),
        );
        let stored = self
            .db
            .run(move |conn| {
                conn.execute(
                    "INSERT INTO mail (agent, sender, subject, body, received_at) SELECT ?1, ?2, ?3, ?4, ?5 \
                     WHERE EXISTS (SELECT 1 FROM agents WHERE name = ?1 AND status != 'Terminated')",
                    rusqlite::params![row.0, row.1, row.2, row.3, row.4],
                )
            })
            .await?;
        Ok(stored == 1)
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
    fn usage(&self) -> &'static str {
        "the word mail followed by `recipient address | subject | body` on one line (write \\n for a line break), to send an email from your own address once a person has approved it"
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
        let Some((base, key)) = &self.0.config.api else {
            return refuse("this server only delivers mail between its own agents: no outside mail provider is configured".into());
        };
        let message = json!({
            "from": from,
            "to": [to],
            "subject": subject.chars().take(MAX_SUBJECT_CHARS).collect::<String>(),
            "text": body.chars().take(MAX_BODY_CHARS).collect::<String>(),
        });
        self.0
            .client
            .post(format!("{}/emails", base.trim_end_matches('/')))
            .bearer_auth(key)
            .json(&message)
            .send()
            .await?
            .error_for_status()?;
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
    fn usage(&self) -> &'static str {
        "the word inbox alone, to see your own email address and read the mail sent to it"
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

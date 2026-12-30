//! Tells another system that something finished or needs a person. The
//! message names what happened and to what, and holds none of its content:
//! the receiver fetches that with its own access.
//!
//! Signed the way Standard Webhooks and Svix describe, so their libraries
//! can check it.

use std::time::Duration;

use serde_json::json;

use crate::mail::{webhook_key, webhook_signature};

const TRIES: u32 = 4;

#[derive(Clone)]
pub struct Webhook {
    url: reqwest::Url,
    key: Vec<u8>,
    client: reqwest::Client,
}

impl std::fmt::Debug for Webhook {
    // The key stays out of logs.
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("Webhook").field("url", &self.url.as_str()).finish_non_exhaustive()
    }
}

impl Webhook {
    /// `secret` is `whsec_` and a key in base64.
    pub fn new(url: &str, secret: &str) -> anyhow::Result<Self> {
        let url = crate::integrations::checked_url(url).map_err(|e| anyhow::anyhow!("MYCEL_WEBHOOK_URL: {e}"))?;
        let key = webhook_key(secret).filter(|key| key.len() >= 24).ok_or_else(|| anyhow::anyhow!("MYCEL_WEBHOOK_SECRET must be whsec_ and at least 24 random bytes in base64. Make one with: echo whsec_$(openssl rand -base64 32)"))?;
        let client = reqwest::Client::builder().timeout(Duration::from_secs(10)).redirect(reqwest::redirect::Policy::none()).build()?;
        Ok(Self { url, key, client })
    }

    /// `MYCEL_WEBHOOK_URL` and `MYCEL_WEBHOOK_SECRET`.
    pub fn from_env() -> anyhow::Result<Option<Self>> {
        let var = |name: &str| std::env::var(name).ok().filter(|v| !v.is_empty());
        var("MYCEL_WEBHOOK_URL").map(|url| Self::new(&url, &var("MYCEL_WEBHOOK_SECRET").unwrap_or_default())).transpose()
    }

    /// Sends one message in the background, and tries again for about a
    /// minute while the receiver does not take it. Every try has the same
    /// id, so a receiver can drop a second copy.
    // MINIMAL: messages wait in memory, so a restart loses the ones not yet
    // taken. Keep them in a table if a receiver has to get every one.
    pub fn send(&self, kind: &str, id: &str, status: &str) {
        let (hook, message) = (self.clone(), uuid::Uuid::now_v7().to_string());
        let body = json!({ "type": kind, "timestamp": chrono::Utc::now().to_rfc3339(), "data": { "id": id, "status": status } }).to_string();
        tokio::spawn(async move {
            for tried in 1..=TRIES {
                let now = chrono::Utc::now().timestamp().to_string();
                let request = hook.client.post(hook.url.clone()).header("content-type", "application/json").header("webhook-id", &message).header("webhook-timestamp", &now).header("webhook-signature", format!("v1,{}", webhook_signature(&hook.key, &message, &now, body.as_bytes())));
                let why = match request.body(body.clone()).send().await {
                    Ok(answer) if answer.status().is_success() => return,
                    Ok(answer) => answer.status().to_string(),
                    Err(e) => e.without_url().to_string(),
                };
                if tried == TRIES {
                    tracing::warn!("the webhook did not take message {message}: {why}");
                } else {
                    tokio::time::sleep(Duration::from_secs(3u64.pow(tried))).await;
                }
            }
        });
    }
}

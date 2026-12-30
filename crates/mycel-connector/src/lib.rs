//! A small program for the computer that an old bookkeeping program runs on.
//!
//! It only ever connects outward, so nobody has to open a port. It asks the
//! Mycel server for the next call, checks for itself that the call carries a
//! grant signed by that server and the caller's proof for these exact bytes,
//! asks whether the call is still wanted, and only then acts.

pub mod books;
pub mod made_up;

use std::sync::{Arc, Mutex};
use std::time::Duration;

use anyhow::Context;
use books::{Action, Books, Problem};
use mycel_core::{Capability, ResourcePattern, RevocationList, RevocationTarget, TrustDomain, resources_cover, set_covers};
use mycel_grant::{Clock, MemoryReplayGuard, TrustStore, Verifier};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

/// The one thing this program accepts grants for.
const ACTION: &str = "integration.call";
const PROOF_MAX_AGE_SECONDS: i64 = 60;
const LEEWAY_SECONDS: i64 = 30;
/// A little longer than the server holds a question for work open.
const PATIENCE: Duration = Duration::from_secs(40);

/// What pairing gave this computer. `key` is a secret.
#[derive(Clone, Serialize, Deserialize)]
pub struct Paired {
    pub server: String,
    pub service: String,
    pub organization: String,
    /// The public key that the server signs grants with.
    pub trust_key: Value,
    pub key: String,
}

impl std::fmt::Debug for Paired {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("Paired").field("server", &self.server).field("service", &self.service).finish_non_exhaustive()
    }
}

/// One call as the server hands it over. `call` is what the proof is for.
#[derive(Debug, Clone, Deserialize)]
pub struct Job {
    pub call: String,
    pub grants: Vec<String>,
    pub proof: String,
}

#[derive(Debug, Deserialize)]
pub struct Call {
    pub id: String,
    service: String,
    pub tool: String,
    pub arguments: Value,
}

/// A server address: https, unless the server is this computer.
fn address(server: &str) -> anyhow::Result<String> {
    let url = reqwest::Url::parse(server.trim()).context("that is not an address")?;
    let here = matches!(url.host_str(), Some("127.0.0.1" | "localhost" | "[::1]"));
    anyhow::ensure!(url.scheme() == "https" || (url.scheme() == "http" && here), "the server's address must start with https://");
    Ok(url.origin().ascii_serialization())
}

fn client() -> anyhow::Result<reqwest::Client> {
    Ok(reqwest::Client::builder().timeout(PATIENCE).connect_timeout(Duration::from_secs(10)).redirect(reqwest::redirect::Policy::none()).build()?)
}

/// Trades the one-time code from the web app for this computer's own key.
pub async fn pair(server: &str, code: &str) -> anyhow::Result<Paired> {
    let server = address(server)?;
    let answer = client()?.post(format!("{server}/connector/pair")).json(&json!({ "code": code.trim() })).send().await.context("the server did not answer")?;
    let status = answer.status();
    anyhow::ensure!(status.is_success(), "the server answered {status}: {}", answer.text().await.unwrap_or_default());
    let mut paired: Value = answer.json().await?;
    paired["server"] = server.into();
    Ok(serde_json::from_value(paired)?)
}

/// This program is told of no retired agents: the server sends nothing for them.
struct NoneRevoked;
impl RevocationList for NoneRevoked {
    fn is_revoked(&self, _: &RevocationTarget) -> Result<bool, Box<dyn std::error::Error + Send + Sync>> {
        Ok(false)
    }
}

/// Checks calls against the key that this computer was paired with.
#[derive(Debug)]
pub struct Check {
    service: String,
    organization: String,
    trust: TrustStore,
    seen: MemoryReplayGuard,
}

impl Check {
    pub fn new(paired: &Paired) -> anyhow::Result<Self> {
        let organization = TrustDomain::parse(&paired.organization)?.to_string();
        let trust: TrustStore = serde_json::from_value(json!({
            "trust_domains": { &organization: { "issuer": format!("https://{organization}"), "keys": [paired.trust_key], "allow": [ACTION] } }
        }))?;
        trust.validate().map_err(anyhow::Error::msg)?;
        Ok(Self { service: paired.service.clone(), organization, trust, seen: MemoryReplayGuard::default() })
    }

    /// The call inside `job`, if its grant covers it and its proof is for it,
    /// unused and new.
    pub fn admit(&self, job: &Job) -> Result<Call, String> {
        let call: Call = serde_json::from_str(&job.call).map_err(|_| "the call cannot be read")?;
        if call.service != self.service {
            return Err("the call is for another service".into());
        }
        let action = Capability::parse(ACTION).map_err(|e| e.to_string())?;
        let resource = ResourcePattern::parse(&format!("service://{}/{}", call.service, call.tool)).map_err(|e| e.to_string())?;
        let clock = Clock { now: chrono::Utc::now().timestamp(), leeway: LEEWAY_SECONDS };
        let verifier = Verifier { trust: &self.trust, revocations: &NoneRevoked, audience: &self.organization, clock };
        let tokens: Vec<&str> = job.grants.iter().map(String::as_str).collect();
        let checked = verifier.verify_chain(&tokens).and_then(|chain| verifier.verify_proof(&chain, &job.proof, job.call.as_bytes(), &self.seen, PROOF_MAX_AGE_SECONDS, None).map(|_| chain));
        let chain = checked.map_err(|why| format!("this computer did not accept the grant: {} If that is unexpected, check the computer's clock.", why.describe()))?;
        if !set_covers(&chain.leaf().cap, &action) || !resources_cover(&chain.leaf().res, &resource) {
            return Err("this computer did not accept the grant: it does not cover this call.".into());
        }
        Ok(call)
    }
}

/// The server no longer knows this computer's key.
#[derive(Debug)]
pub struct Revoked;
impl std::fmt::Display for Revoked {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str("the server does not know this computer's key. It was disconnected there, or paired again elsewhere. Pair it with a new code to go on")
    }
}
impl std::error::Error for Revoked {}

struct Link {
    client: reqwest::Client,
    paired: Paired,
}

impl Link {
    async fn say(&self, what: &str, body: &Value) -> anyhow::Result<reqwest::Response> {
        let answer = self.client.post(format!("{}/connector/{what}", self.paired.server)).bearer_auth(&self.paired.key).json(body).send().await?;
        if answer.status() == reqwest::StatusCode::UNAUTHORIZED {
            return Err(Revoked.into());
        }
        Ok(answer)
    }

    /// Reports how a call ended. Told more than once, since the server cannot
    /// know otherwise; it takes the first.
    async fn report(&self, id: &str, status: &str, output: &str) -> anyhow::Result<()> {
        let body = json!({ "id": id, "status": status, "output": output });
        for wait in [1, 3, 10] {
            match self.say("result", &body).await {
                Ok(answer) if answer.status().is_server_error() => {}
                Ok(_) => return Ok(()),
                Err(e) if e.is::<Revoked>() => return Err(e),
                Err(_) => {}
            }
            tokio::time::sleep(Duration::from_secs(wait)).await;
        }
        tracing::error!(call = id, status, "the server could not be told how this call ended");
        Ok(())
    }

    async fn work(&self, check: &Check, books: &Arc<Mutex<Box<dyn Books>>>) -> anyhow::Result<()> {
        let answer = self.say("poll", &json!({})).await?;
        if answer.status() == reqwest::StatusCode::NO_CONTENT {
            return Ok(());
        }
        let job: Job = answer.error_for_status()?.json().await?;
        let read = check.admit(&job).and_then(|call| Action::read(&call.tool, &call.arguments).map(|action| (call.id, call.tool, action)));
        let (id, tool, action) = match read {
            Ok(read) => read,
            Err(why) => {
                tracing::warn!(%why, "a call was refused");
                let id = serde_json::from_str::<Call>(&job.call).map(|c| c.id).unwrap_or_default();
                return self.report(&id, "refused", &why).await;
            }
        };
        // The server may have given up on it since. It says yes once, and
        // without a yes nothing is done.
        if !self.say("take", &json!({ "id": id })).await?.status().is_success() {
            return Ok(());
        }
        tracing::info!(call = %id, %tool, "carrying out a call");
        let books = books.clone();
        let done = tokio::task::spawn_blocking(move || action.carry_out(books.lock().unwrap_or_else(|e| e.into_inner()).as_mut())).await;
        let (status, output) = match done {
            Ok(Ok(value)) => ("done", value.to_string()),
            Ok(Err(Problem::Refused(why))) => ("refused", why),
            Ok(Err(Problem::Unsure(why))) => ("unsure", why),
            Err(_) => ("unsure", "the connector failed while it worked with the program".into()),
        };
        self.report(&id, status, &output).await
    }
}

/// Serves calls until the key stops working. A server that is away is tried again.
pub async fn run(paired: Paired, books: Box<dyn Books>) -> anyhow::Result<()> {
    let check = Check::new(&paired)?;
    let link = Link { client: client()?, paired };
    let books = Arc::new(Mutex::new(books));
    let (mut known, mut wait) = (false, 1);
    loop {
        let step = match known {
            false => link.say("hello", &json!({ "tools": books::tools() })).await.and_then(|answer| Ok(answer.error_for_status()?)).map(|_| {
                tracing::info!(server = %link.paired.server, service = %link.paired.service, "connected");
                known = true;
            }),
            true => link.work(&check, &books).await,
        };
        match step {
            Ok(()) => wait = 1,
            Err(e) if e.is::<Revoked>() => return Err(e),
            Err(e) => {
                tracing::warn!(error = %e, "the server did not answer; trying again in {wait} s");
                tokio::time::sleep(Duration::from_secs(wait)).await;
                wait = (wait * 2).min(30);
            }
        }
    }
}

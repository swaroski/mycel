//! Programs on a customer's own computer. The connector (`mycel-connector`)
//! runs there and asks this server for work, so nothing connects inward.
//!
//! A call is handed over only while the computer is asking. It runs only once
//! the computer has taken it, and one that is not taken in time never runs. So
//! a call to a computer that is off fails at once and is not kept for later.

use std::collections::BTreeMap;
use std::sync::{Arc, Mutex, MutexGuard};
use std::time::{Duration, Instant};

use chrono::Utc;
use rusqlite::OptionalExtension;
use serde::Serialize;
use serde_json::{Value, json};
use tokio::sync::{Notify, oneshot};
use uuid::Uuid;

use crate::access::hash;
use crate::authz::WARRANT;
use crate::db::Db;
use crate::state::org;
use crate::tool::{ToolError, clip};

const CODE_SECONDS: i64 = 600;
/// How long a computer's question for work is held open.
const HOLD: Duration = Duration::from_secs(25);
/// How long a call waits for a computer that is between two questions.
const ARRIVE: Duration = Duration::from_secs(3);
/// How long the computer has to take a call it was handed.
const TAKE: Duration = Duration::from_secs(10);
/// How long it then has to carry it out.
const FINISH: Duration = Duration::from_secs(90);
/// How long a call waits for the one before it.
const TURN: Duration = Duration::from_secs(30);

/// What a computer is handed: the call, and the grant it is made under.
#[derive(Debug, Serialize)]
pub struct Job {
    call: String,
    grants: Vec<String>,
    proof: String,
}

struct Current {
    id: String,
    /// Gone once the computer has taken the call.
    taken: Option<oneshot::Sender<()>>,
    done: oneshot::Sender<Result<String, ToolError>>,
}

#[derive(Default)]
struct Line {
    asking: Option<oneshot::Sender<Job>>,
    seen: Option<Instant>,
    current: Option<Current>,
}

/// One computer. The program on it does one thing at a time, and so do we.
#[derive(Default)]
struct Link {
    turn: tokio::sync::Mutex<()>,
    line: Mutex<Line>,
    asked: Notify,
}

impl Link {
    fn line(&self) -> MutexGuard<'_, Line> {
        self.line.lock().unwrap_or_else(|e| e.into_inner())
    }
}

#[derive(Debug, Serialize)]
pub struct Status {
    pub service: String,
    pub paired_at: Option<String>,
    pub last_seen_at: Option<String>,
    pub online: bool,
}

pub struct Connectors {
    db: Db,
    links: Mutex<BTreeMap<String, Arc<Link>>>,
}

impl std::fmt::Debug for Connectors {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("Connectors").finish_non_exhaustive()
    }
}

fn refused(why: impl Into<String>) -> ToolError {
    ToolError::Refused(why.into())
}

impl Connectors {
    pub fn new(db: Db) -> Self {
        Self { db, links: Default::default() }
    }

    fn link(&self, service: &str) -> Arc<Link> {
        self.links.lock().unwrap_or_else(|e| e.into_inner()).entry(service.to_string()).or_default().clone()
    }

    /// A code that pairs one computer, once, within ten minutes. The computer
    /// paired before keeps working until the code is used.
    pub async fn code(&self, service: &str) -> anyhow::Result<String> {
        // No letters or digits that look alike. 60 random bits.
        const SIGNS: &[u8; 32] = b"ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
        let random = Uuid::new_v4().into_bytes();
        // Two bytes of a version 4 id are not wholly random, and are passed over.
        let code: String = random[..6].iter().chain(&random[9..15]).map(|b| SIGNS[usize::from(b % 32)] as char).collect();
        let row = (service.to_string(), hash(&code), Utc::now().timestamp() + CODE_SECONDS);
        self.db.run(move |conn| conn.execute("INSERT INTO connectors (service, code_hash, code_ends) VALUES (?1, ?2, ?3) ON CONFLICT(service) DO UPDATE SET code_hash = excluded.code_hash, code_ends = excluded.code_ends", row)).await?;
        Ok(format!("{}-{}-{}", &code[..4], &code[4..8], &code[8..]))
    }

    /// Trades a code for a key. Returns the service and the key.
    pub async fn pair(&self, code: &str) -> anyhow::Result<Option<(String, String)>> {
        let code: String = code.chars().filter(char::is_ascii_alphanumeric).map(|c| c.to_ascii_uppercase()).collect();
        let key = format!("mcc_{}{}", Uuid::new_v4().simple(), Uuid::new_v4().simple());
        let row = (hash(&code), Utc::now().timestamp(), hash(&key), Utc::now().to_rfc3339());
        let service: Option<String> = self
            .db
            .run(move |conn| {
                // One step, so a code is used once.
                conn.query_row("UPDATE connectors SET code_hash = NULL, code_ends = NULL, hash = ?3, paired_at = ?4, last_seen_at = NULL WHERE code_hash = ?1 AND code_ends > ?2 RETURNING service", row, |r| r.get(0)).optional()
            })
            .await?;
        Ok(service.map(|service| {
            self.forget(&service);
            (service, key)
        }))
    }

    /// The service of the computer that holds `key`. Asked on every request.
    pub async fn known(&self, key: &str) -> anyhow::Result<Option<String>> {
        let row = (hash(key), Utc::now().to_rfc3339());
        self.db.run(move |conn| conn.query_row("UPDATE connectors SET last_seen_at = ?2 WHERE hash = ?1 RETURNING service", row, |r| r.get(0)).optional()).await
    }

    pub async fn list(&self) -> anyhow::Result<Vec<Status>> {
        let rows: Vec<(String, Option<String>, Option<String>)> = self.db.run(|conn| conn.prepare("SELECT service, paired_at, last_seen_at FROM connectors ORDER BY service")?.query_map([], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)))?.collect()).await?;
        Ok(rows
            .into_iter()
            .map(|(service, paired_at, last_seen_at)| {
                let link = self.link(&service);
                let line = link.line();
                let online = line.current.is_some() || line.asking.as_ref().is_some_and(|a| !a.is_closed()) || line.seen.is_some_and(|s| s.elapsed() < ARRIVE);
                Status { service, paired_at, last_seen_at, online }
            })
            .collect())
    }

    /// Ends the key of a service's computer. True if there was one, or a code.
    pub async fn remove(&self, service: &str) -> anyhow::Result<bool> {
        let name = service.to_string();
        let gone = self.db.run(move |conn| conn.execute("DELETE FROM connectors WHERE service = ?1", [name])).await? > 0;
        self.forget(service);
        Ok(gone)
    }

    /// Hangs up on the computer. What it was handed and had not taken yet never runs.
    fn forget(&self, service: &str) {
        let gone = self.links.lock().unwrap_or_else(|e| e.into_inner()).remove(service);
        if let Some(link) = gone {
            *link.line() = Line::default();
        }
    }

    /// The computer asks for work. `None` when there is none for now.
    pub async fn poll(&self, service: &str) -> Option<Job> {
        let link = self.link(service);
        let (asking, work) = oneshot::channel();
        {
            let mut line = link.line();
            (line.asking, line.seen) = (Some(asking), Some(Instant::now()));
        }
        link.asked.notify_one();
        let work = tokio::time::timeout(HOLD, work).await;
        link.line().seen = Some(Instant::now());
        work.ok()?.ok()
    }

    /// The computer is about to act. True once, and only while the call is wanted.
    pub fn take(&self, service: &str, id: &str) -> bool {
        self.link(service).line().current.as_mut().filter(|c| c.id == id).and_then(|c| c.taken.take()).is_some_and(|taken| taken.send(()).is_ok())
    }

    /// The computer says how a call ended. False when nobody waits for it any more.
    pub fn result(&self, service: &str, id: &str, status: &str, output: String) -> bool {
        let link = self.link(service);
        let mut line = link.line();
        let Some(current) = line.current.take_if(|c| c.id == id) else { return false };
        let ended = match status {
            "done" => Ok(clip(&output)),
            "refused" => Err(refused(format!("{service}: {}", clip(&output)))),
            _ => Err(ToolError::Lost(format!("{service}: {}", clip(&output)))),
        };
        current.done.send(ended).is_ok()
    }

    /// Has the computer make one call, under the grant of whoever asked.
    pub async fn call(&self, service: &str, tool: &str, arguments: Value) -> Result<String, ToolError> {
        let link = self.link(service);
        let Ok(_turn) = tokio::time::timeout(TURN, link.turn.lock()).await else {
            return Err(refused(format!("{service} is still busy with another call. Nothing was sent")));
        };
        let (mut taken, mut done, id) = self.hand_over(&link, service, tool, arguments).await?;
        // Taken away again if this call is given up, whoever gives it up.
        let _cleared = Cleared { link: &link, id: &id };
        tokio::select! {
            biased;
            // It can also refuse a call without taking it.
            ended = &mut done => return ended.unwrap_or_else(|_| Err(refused(format!("{service} was disconnected. Nothing was done")))),
            _ = &mut taken => {}
            () = tokio::time::sleep(TAKE) => {
                // Withdrawn under the lock it is taken under, so it is one or the other.
                let mut line = link.line();
                if line.current.as_ref().is_some_and(|c| c.id == id && c.taken.is_some()) {
                    line.current = None;
                    return Err(refused(format!("{service}'s computer did not take the call, so it was not made")));
                }
            }
        }
        match tokio::time::timeout(FINISH, done).await {
            Ok(Ok(ended)) => ended,
            _ => Err(ToolError::Lost(format!("{service}'s computer began this call and never said how it ended"))),
        }
    }

    async fn hand_over(&self, link: &Link, service: &str, tool: &str, arguments: Value) -> Result<(oneshot::Receiver<()>, oneshot::Receiver<Result<String, ToolError>>, String), ToolError> {
        let id = Uuid::now_v7().to_string();
        let call = json!({ "id": id, "service": service, "tool": tool, "arguments": arguments }).to_string();
        let off = || refused(format!("{service}'s computer is off or offline. Nothing was sent, and nothing is kept to run later"));
        let until = tokio::time::Instant::now() + ARRIVE;
        loop {
            let asking = link.line().asking.take().filter(|a| !a.is_closed());
            let Some(asking) = asking else {
                tokio::time::timeout_at(until, link.asked.notified()).await.map_err(|_| off())?;
                continue;
            };
            // Made at the last moment, since a proof is good for a minute.
            let shown = WARRANT.try_with(|held| held.prove(org(), call.as_bytes()).map(|proof| (held.chain.clone(), proof)));
            let Ok(Ok((grants, proof))) = shown else { return Err(refused(format!("{service} only takes a call that carries a grant, and this one has none"))) };
            let ((taken_tx, taken), (done_tx, done)) = (oneshot::channel(), oneshot::channel());
            link.line().current = Some(Current { id: id.clone(), taken: Some(taken_tx), done: done_tx });
            if asking.send(Job { call: call.clone(), grants, proof }).is_ok() {
                return Ok((taken, done, id));
            }
            link.line().current = None;
        }
    }
}

struct Cleared<'a> {
    link: &'a Link,
    id: &'a str,
}

impl Drop for Cleared<'_> {
    fn drop(&mut self) {
        self.link.line().current.take_if(|c| c.id == self.id);
    }
}

use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};

use chrono::Utc;
use mycel_audit::{AuditLog, MemoryAudit, SqliteAudit};
use mycel_core::Capability;
use mycel_memory::MemoryStore;
use mycel_policy::PolicySet;
use mycel_registry::Registry;
use mycel_swarm::{SpawnLedger, SwarmBudget};
use rusqlite::OptionalExtension;
use serde::Serialize;
use serde::de::DeserializeOwned;
use tokio::sync::{Mutex, broadcast};

use crate::authz::Authority;
use crate::db::Db;
use crate::mail::{self, MailConfig, Mailbox};
use crate::provider::ModelProvider;
use crate::tool::{Browser, Sandbox, Shell, Tool, WebFetch};

/// The one trust domain this server runs agents under.
pub const ORG: &str = "mycel.workspace";

/// One event in a workspace's live timeline. `kind` is a dotted name the
/// frontend switches on (`discovery`, `agent.spawned`, `tool.executed`,
/// `healing.recovered`, `approval.requested`, `result.delivered`, ...).
#[derive(Debug, Clone, Serialize)]
pub struct WsEvent {
    pub seq: i64,
    pub workspace_id: String,
    pub kind: String,
    pub payload: serde_json::Value,
    pub created_at: chrono::DateTime<Utc>,
}

pub struct AppState {
    pub db: Db,
    pub registry: Mutex<Registry>,
    pub policy: PolicySet,
    pub spawn_ledger: Mutex<SpawnLedger>,
    pub memory: Mutex<MemoryStore>,
    pub audit: Arc<dyn AuditLog>,
    pub channels: Mutex<HashMap<String, broadcast::Sender<WsEvent>>>,
    pub provider: Arc<dyn ModelProvider>,
    pub tools: Vec<Arc<dyn Tool>>,
    /// The agents' mailboxes, when a mail domain is configured.
    pub mail: Option<Mailbox>,
    pub authority: Authority,
    pub sandbox: Sandbox,
    /// The operator's stop switch. While set, no objective starts and every
    /// running one fails at its next step.
    pub stopped: AtomicBool,
}

impl std::fmt::Debug for AppState {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("AppState").finish_non_exhaustive()
    }
}

impl AppState {
    /// Builds the runtime on `db`, restoring what an earlier process left
    /// there: the spawn ledger, learned skills and episodes, the stop
    /// switch and the audit chain. An in-memory database keeps all of it
    /// in memory, for tests.
    pub async fn open(db: Db, provider: Arc<dyn ModelProvider>, mail: Option<MailConfig>) -> anyhow::Result<Self> {
        let (audit, agent_dirs): (Arc<dyn AuditLog>, PathBuf) = match db.file() {
            Some(file) => (Arc::new(SqliteAudit::open(file)?), PathBuf::from(format!("{file}-agents"))),
            None => (
                Arc::new(MemoryAudit::new()),
                std::env::temp_dir().join(format!("mycel-agents-{}", uuid::Uuid::now_v7())),
            ),
        };
        let sandbox = Sandbox::detect().await;
        let mut tools: Vec<Arc<dyn Tool>> = vec![
            Arc::new(Shell { root: agent_dirs.clone(), sandbox: sandbox.clone() }),
            Arc::new(WebFetch::new()?),
        ];
        // Installed only where a Chromium is found.
        if let Some(browser) = Browser::detect(agent_dirs).await {
            tools.push(Arc::new(browser));
        }
        let mail = mail.map(|config| Mailbox::new(db.clone(), config)).transpose()?;
        if let Some(mailbox) = &mail {
            tools.push(Arc::new(mail::Inbox(mailbox.clone())));
            tools.push(Arc::new(mail::Send(mailbox.clone())));
        }
        let capabilities = tools
            .iter()
            .map(|t| Capability::parse(t.capability()))
            .collect::<Result<Vec<_>, _>>()?;

        // Agents that were running when the last process stopped are gone,
        // so the count starts at zero. Cost already spent carries over.
        let ledger = match load::<serde_json::Value>(&db, "ledger").await? {
            Some(mut saved) => {
                saved["active_agents"] = 0.into();
                serde_json::from_value(saved)?
            }
            None => SpawnLedger::new(SwarmBudget {
                max_concurrent_agents: 8,
                max_depth: 2,
                max_total_cost: 1_000_000,
            }),
        };
        Ok(Self {
            registry: Mutex::new(Registry::new()),
            policy: default_policy(),
            spawn_ledger: Mutex::new(ledger),
            memory: Mutex::new(load(&db, "memory").await?.unwrap_or_default()),
            audit,
            channels: Mutex::new(HashMap::new()),
            provider,
            authority: Authority::new(ORG, &capabilities)?,
            tools,
            mail,
            sandbox,
            stopped: AtomicBool::new(load(&db, "stopped").await?.unwrap_or(false)),
            db,
        })
    }

    /// Saves one piece of runtime state so a restart picks it up again.
    pub async fn persist<T: Serialize>(&self, key: &'static str, value: &T) -> anyhow::Result<()> {
        let json = serde_json::to_string(value)?;
        self.db
            .run(move |conn| {
                conn.execute(
                    "INSERT INTO runtime_state (key, value) VALUES (?1, ?2) \
                     ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    rusqlite::params![key, json],
                )
            })
            .await?;
        Ok(())
    }

    pub fn tool(&self, capability: &str) -> anyhow::Result<&Arc<dyn Tool>> {
        self.tools
            .iter()
            .find(|t| t.capability() == capability)
            .ok_or_else(|| anyhow::anyhow!("no tool provides {capability}"))
    }

    pub fn is_stopped(&self) -> bool {
        self.stopped.load(Ordering::SeqCst)
    }

    /// Fails the calling run if the operator has stopped the workspace.
    pub fn ensure_running(&self) -> anyhow::Result<()> {
        if self.is_stopped() {
            anyhow::bail!("stopped by the operator");
        }
        Ok(())
    }

    /// Persists `kind`/`payload` as the next event for `workspace_id` and
    /// publishes it to any live subscriber (the SSE endpoint). Persistence
    /// happens whether or not anyone is currently listening.
    pub async fn emit(
        &self,
        workspace_id: &str,
        kind: &str,
        payload: serde_json::Value,
    ) -> anyhow::Result<WsEvent> {
        let created_at = Utc::now();
        let (ws, k, p, ts) = (
            workspace_id.to_string(),
            kind.to_string(),
            payload.to_string(),
            created_at.to_rfc3339(),
        );
        let seq = self
            .db
            .run(move |conn| {
                let seq: i64 = conn.query_row(
                    "SELECT COALESCE(MAX(seq), 0) + 1 FROM events WHERE workspace_id = ?1",
                    [&ws],
                    |r| r.get(0),
                )?;
                conn.execute(
                    "INSERT INTO events (workspace_id, seq, kind, payload, created_at) \
                     VALUES (?1, ?2, ?3, ?4, ?5)",
                    rusqlite::params![ws, seq, k, p, ts],
                )?;
                Ok(seq)
            })
            .await?;

        let event = WsEvent {
            seq,
            workspace_id: workspace_id.to_string(),
            kind: kind.to_string(),
            payload,
            created_at,
        };
        let channels = self.channels.lock().await;
        if let Some(tx) = channels.get(workspace_id) {
            let _ = tx.send(event.clone());
        }
        Ok(event)
    }

    pub async fn subscribe(&self, workspace_id: &str) -> broadcast::Receiver<WsEvent> {
        let mut channels = self.channels.lock().await;
        channels
            .entry(workspace_id.to_string())
            .or_insert_with(|| broadcast::channel(256).0)
            .subscribe()
    }
}

async fn load<T: DeserializeOwned>(db: &Db, key: &'static str) -> anyhow::Result<Option<T>> {
    let json: Option<String> = db
        .run(move |conn| {
            conn.query_row("SELECT value FROM runtime_state WHERE key = ?1", [key], |r| r.get(0))
                .optional()
        })
        .await?;
    // Unreadable saved state stops the start rather than quietly resetting
    // a budget or forgetting a stop.
    json.map(|j| serde_json::from_str(&j).map_err(|e| anyhow::anyhow!("saved {key} state is unreadable: {e}")))
        .transpose()
}

/// Policy for the one trust domain this server runs agents under. An agent
/// may use a terminal in a sandbox, read or browse public https pages and
/// read its mail, and only through one hop of delegation. Sending an email
/// always waits for a person. For everything else, whether a person
/// approves each step first is chosen per objective.
fn default_policy() -> PolicySet {
    PolicySet::from_yaml(
        r#"
apiVersion: mycel.dev/v1alpha1
kind: Policy
id: mycel-server-default-v1
subjects:
  - organization: mycel.workspace
rules:
  - { action: tool.shell_exec, resource: "sandbox://*", effect: allow }
  - { action: web.fetch, resource: "https://*", effect: allow }
  - { action: browser.read, resource: "https://*", effect: allow }
  - { action: mail.read, resource: "mail://*", effect: allow }
  - { action: mail.send, resource: "mail://*", effect: approval }
delegation:
  max_depth: 1
"#,
    )
    .expect("built-in default policy must parse")
}

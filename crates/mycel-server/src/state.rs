use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};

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
use crate::mail::{self, Mailbox};
use crate::provider::ModelProvider;
use crate::runner::Runners;
use crate::solvers::Solvers;
use crate::tool::{Browser, BrowserAct, BrowserSecret, Sandbox, Shell, Tool, WebFetch};

/// What one objective has used so far, and whether its operator stopped it.
#[derive(Debug)]
pub struct RunContext {
    tokens: AtomicU64,
    max_tokens: u64,
    /// Billionths of a dollar, by the operator's prices, and the most of them.
    spent: AtomicU64,
    max_spent: Option<u64>,
    /// When its time is up, and how many seconds it had.
    until: Option<(std::time::Instant, u64)>,
    prices: Arc<crate::prices::Prices>,
    cancelled: AtomicBool,
    /// Held by the operator: its agents wait before their next step.
    paused: AtomicBool,
    /// What the operator has told this objective's agents since it started.
    steering: std::sync::Mutex<Vec<String>>,
    /// The model this objective asked for, in place of the server's.
    model: Option<String>,
}

tokio::task_local! {
    /// The objective the current task is working for. Set around a run and
    /// around every worker it starts, so a model call or a stop check knows
    /// whose it is without being handed it.
    pub static RUN: Arc<RunContext>;
    static WITHOUT_MODEL: ();
}

impl RunContext {
    pub fn new(max_tokens: u64) -> Self {
        Self { tokens: AtomicU64::new(0), max_tokens, spent: AtomicU64::new(0), max_spent: None, until: None, prices: Default::default(), cancelled: AtomicBool::new(false), paused: AtomicBool::new(false), steering: Default::default(), model: None }
    }

    pub fn with_model(mut self, model: Option<String>) -> Self {
        self.model = model;
        self
    }

    /// Gives it `seconds` from now, with the time it waits for a person.
    pub fn with_time(mut self, seconds: Option<u64>) -> Self {
        self.until = seconds.and_then(|s| Some((std::time::Instant::now().checked_add(std::time::Duration::from_secs(s))?, s)));
        self
    }

    fn check_time(&self) -> anyhow::Result<()> {
        match self.until {
            Some((until, had)) if std::time::Instant::now() >= until => anyhow::bail!("this objective reached its time limit ({had} seconds)"),
            _ => Ok(()),
        }
    }

    /// Counts money as well, up to `max` dollars if there is a limit.
    pub fn with_prices(mut self, prices: Arc<crate::prices::Prices>, max: Option<f64>) -> Self {
        self.prices = prices;
        self.max_spent = max.map(|dollars| (dollars * 1e9) as u64);
        self
    }

    /// Starts from what an objective spent before it was interrupted.
    pub fn with_spent(self, tokens: u64, nanodollars: u64) -> Self {
        self.tokens.store(tokens, Ordering::SeqCst);
        self.spent.store(nanodollars, Ordering::SeqCst);
        self
    }

    /// The model the current objective asked for, if it asked for one.
    pub fn model() -> Option<String> {
        if WITHOUT_MODEL.try_with(|()| ()).is_ok() {
            return None;
        }
        RUN.try_with(|run| run.model.clone()).ok().flatten()
    }

    /// Runs one request as if the objective had asked for no model of its
    /// own, for a provider that may not know that one.
    pub async fn without_model<T>(work: impl Future<Output = T>) -> T {
        WITHOUT_MODEL.scope((), work).await
    }

    pub fn tokens(&self) -> u64 {
        self.tokens.load(Ordering::SeqCst)
    }

    pub fn max_tokens(&self) -> u64 {
        self.max_tokens
    }

    /// Billionths of a dollar, or `None` where no prices were given.
    pub fn spent(&self) -> Option<u64> {
        (!self.prices.is_empty()).then(|| self.spent.load(Ordering::SeqCst))
    }

    /// What the operator has said to the current objective, oldest first.
    pub fn steering() -> Vec<String> {
        RUN.try_with(|run| run.steering.lock().unwrap_or_else(|e| e.into_inner()).clone()).unwrap_or_default()
    }

    /// Called by a model provider before a request: refuses once the
    /// current objective has used up its tokens.
    pub fn check_budget() -> anyhow::Result<()> {
        let Ok(run) = RUN.try_with(Arc::clone) else { return Ok(()) };
        run.check_time()?;
        let (used, max, spent) = (run.tokens(), run.max_tokens, run.spent.load(Ordering::SeqCst));
        anyhow::ensure!(used < max, "this objective reached its token limit ({used} of {max} used)");
        if let Some(most) = run.max_spent.filter(|most| spent >= *most) {
            anyhow::bail!("this objective reached its cost limit (${:.4} of ${:.4} spent)", spent as f64 / 1e9, most as f64 / 1e9);
        }
        Ok(())
    }

    /// The same for one model. With a limit in dollars, a model whose price
    /// nobody wrote down is not asked: its cost could not be counted.
    pub fn may_ask(model: &str) -> anyhow::Result<()> {
        Self::check_budget()?;
        let unknown = RUN.try_with(|run| run.max_spent.is_some() && run.prices.cost(model, Default::default()).is_none()).unwrap_or(false);
        anyhow::ensure!(!unknown, "MYCEL_MAX_COST is set, and MYCEL_PRICES has no price for {model}");
        Ok(())
    }

    /// Called by a model provider with what one request used.
    pub fn charge(model: &str, used: crate::prices::Used) {
        let _ = RUN.try_with(|run| {
            run.tokens.fetch_add(used.total(), Ordering::SeqCst);
            run.spent.fetch_add(run.prices.cost(model, used).unwrap_or(0), Ordering::SeqCst);
        });
    }
}

/// The one trust domain this server runs agents under.
pub fn org() -> &'static str {
    static ORG: std::sync::OnceLock<String> = std::sync::OnceLock::new();
    ORG.get_or_init(|| std::env::var("MYCEL_ORG").ok().filter(|o| mycel_core::TrustDomain::parse(o).is_ok()).unwrap_or_else(|| "mycel.workspace".into()))
}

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
    /// This state, for a tool that starts work of its own. Set once the state is built.
    pub(crate) itself: Arc<std::sync::OnceLock<std::sync::Weak<AppState>>>,
    pub db: Db,
    pub registry: Mutex<Registry>,
    pub policy: PolicySet,
    pub spawn_ledger: Mutex<SpawnLedger>,
    pub memory: Mutex<MemoryStore>,
    pub audit: Arc<dyn AuditLog>,
    /// The last audit event verified, and when the whole chain was last read.
    audit_seen: std::sync::Mutex<(Option<mycel_audit::AuditEvent>, std::time::Instant)>,
    pub channels: Mutex<HashMap<String, broadcast::Sender<WsEvent>>>,
    pub provider: Arc<dyn ModelProvider>,
    pub tools: Vec<Arc<dyn Tool>>,
    /// The agents' terminal, also the way files get in and out of their directories.
    pub shell: Arc<Shell>,
    /// Services the operator connected.
    pub integrations: Arc<crate::integrations::Integrations>,
    /// Checked solvers, when the Python package that holds them is installed.
    pub solvers: Option<Arc<Solvers>>,
    /// The organizations this one works with.
    pub federation: Arc<crate::federation::Federation>,
    /// Policy changes for an insurance agency, when that is set up.
    pub desk: Option<Arc<crate::changes::Desk>>,
    pub webhook: Option<crate::webhook::Webhook>,
    pub browser: Option<Arc<Browser>>,
    /// Whether a fix learned from a recovery waits for a person before it is kept.
    pub review_fixes: bool,
    /// The agents' mailboxes, when a mail domain is configured.
    pub mail: Option<Mailbox>,
    /// Agents whose terminal is on a machine of their own.
    pub runners: Runners,
    pub authority: Authority,
    pub sandbox: Sandbox,
    /// The operator's stop switch. While set, no objective starts and every
    /// running one fails at its next step.
    pub stopped: AtomicBool,
    /// Objectives that are running now.
    runs: std::sync::Mutex<HashMap<String, Arc<RunContext>>>,
    /// The most model tokens one objective may use.
    pub max_tokens: u64,
    /// The most seconds one objective may take, if there is a limit.
    pub max_seconds: Option<u64>,
    pub prices: Arc<crate::prices::Prices>,
    pub max_cost: Option<f64>,
    /// The models an objective may ask for in place of the server's.
    pub models: Vec<String>,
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
    pub async fn open(db: Db, provider: Arc<dyn ModelProvider>, settings: crate::Settings) -> anyhow::Result<Self> {
        let crate::Settings { mail, secrets, runners, max_tokens, max_seconds, prices, max_cost, models, integration_tokens, sign_in, review_fixes, solvers, desk, webhook } = settings;
        let (audit, agent_dirs): (Arc<dyn AuditLog>, PathBuf) = match db.file() {
            Some(file) => (Arc::new(SqliteAudit::open(file)?), PathBuf::from(format!("{file}-agents"))),
            None => (
                Arc::new(MemoryAudit::new()),
                std::env::temp_dir().join(format!("mycel-agents-{}", uuid::Uuid::now_v7())),
            ),
        };
        let sandbox = Sandbox::detect().await;
        let shell = Arc::new(Shell { root: agent_dirs.clone(), sandbox: sandbox.clone(), quota_bytes: crate::tool::QUOTA_BYTES, runners: runners.clone() });
        let mut tools: Vec<Arc<dyn Tool>> = vec![shell.clone(), Arc::new(WebFetch::new()?), Arc::new(crate::tool::Download::new(shell.clone())?)];
        // Installed only where a Chromium is found.
        let browser = Browser::detect(agent_dirs).await.map(|browser| Arc::new(browser.with(secrets.clone(), runners.clone())));
        if let Some(browser) = browser.clone() {
            tools.push(browser.clone());
            tools.push(Arc::new(BrowserAct(browser.clone())));
            if !secrets.is_empty() {
                tools.push(Arc::new(BrowserSecret(browser)));
            }
        }
        let itself = Arc::new(std::sync::OnceLock::new());
        let solves = match db.file() {
            Some(file) => PathBuf::from(format!("{file}-solves")),
            None => std::env::temp_dir().join(format!("mycel-solves-{}", uuid::Uuid::now_v7())),
        };
        let solvers = match &solvers {
            crate::SolverPython::Off => None,
            crate::SolverPython::Find => Solvers::detect(None, sandbox.clone(), solves).await?,
            crate::SolverPython::Use(python) => Solvers::detect(Some(python), sandbox.clone(), solves).await?,
        }
        .map(Arc::new);
        if let Some(solvers) = &solvers {
            tools.push(Arc::new(crate::solvers::Solve { solvers: solvers.clone(), shell: shell.clone() }));
            tools.push(Arc::new(crate::watch::Tell { state: itself.clone() }));
            tools.push(Arc::new(crate::problems::Case { state: itself.clone() }));
        }
        let desk = crate::changes::Desk::open(desk, secrets, &db).await?;
        let mail = mail.map(|config| Mailbox::new(db.clone(), config)).transpose()?.map(|m| m.with_desk(desk.is_some()));
        if let Some(mailbox) = &mail {
            tools.push(Arc::new(mail::Inbox(mailbox.clone())));
            tools.push(Arc::new(mail::Send(mailbox.clone())));
        }
        // Kept beside the database, so grants, runners and partners outlive a restart.
        let key = match db.file() {
            Some(file) => crate::authz::signing_key(std::path::Path::new(&format!("{file}-key")))?,
            None => mycel_grant::KeyPair::generate(),
        };
        let federation = crate::federation::Federation::open(db.clone(), org(), key.clone()).await?;
        let integrations = crate::integrations::Integrations::open(db.clone(), integration_tokens, crate::oauth::SignIns::open(db.clone(), sign_in).await?, federation.clone()).await?;
        tools.push(Arc::new(crate::integrations::Call(integrations.clone())));
        let capabilities = tools
            .iter()
            .map(|t| t.capability())
            .chain([crate::changes::POLICY_FILL, crate::changes::POLICY_SUBMIT].into_iter().filter(|_| desk.is_some()))
            .map(Capability::parse)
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
            itself,
            registry: Mutex::new(Registry::new()),
            // `MYCEL_POLICY` names a policy file to use instead of the built-in one.
            policy: match std::env::var("MYCEL_POLICY") {
                Ok(path) => {
                    let yaml = std::fs::read_to_string(&path).map_err(|e| anyhow::anyhow!("MYCEL_POLICY {path}: {e}"))?;
                    PolicySet::from_yaml(&yaml).map_err(|e| anyhow::anyhow!("MYCEL_POLICY {path}: {e}"))?
                }
                Err(_) => default_policy(),
            },
            spawn_ledger: Mutex::new(ledger),
            memory: Mutex::new(load(&db, "memory").await?.unwrap_or_default()),
            audit,
            audit_seen: std::sync::Mutex::new((None, std::time::Instant::now())),
            channels: Mutex::new(HashMap::new()),
            provider,
            shell,
            integrations,
            solvers,
            review_fixes,
            federation,
            desk,
            webhook,
            browser,
            authority: Authority::new(org(), &capabilities, key)?,
            tools,
            mail,
            runners,
            sandbox,
            stopped: AtomicBool::new(load(&db, "stopped").await?.unwrap_or(false)),
            runs: Default::default(),
            max_tokens: max_tokens.unwrap_or(500_000),
            max_seconds,
            prices: Arc::new(prices),
            max_cost,
            models,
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

    /// How many audit events there are, and whether the chain verifies. Only
    /// events newer than the last one verified are read. The whole chain is
    /// read again every ten minutes, so an edit to an old event still shows.
    pub fn audit_status(&self) -> (u64, bool) {
        let mut seen = self.audit_seen.lock().unwrap_or_else(|e| e.into_inner());
        if seen.1.elapsed() >= std::time::Duration::from_secs(600) {
            *seen = (None, std::time::Instant::now());
        }
        let from = seen.0.as_ref().map_or(0, |e| e.seq);
        match self.audit.after(from).and_then(|new| mycel_audit::verify_from(seen.0.clone(), new)) {
            Ok(tip) => {
                seen.0 = tip;
                (seen.0.as_ref().map_or(0, |e| e.seq), true)
            }
            Err(_) => {
                // Checked from the start next time, and it stays broken until it verifies.
                seen.0 = None;
                (from, false)
            }
        }
    }

    pub fn is_stopped(&self) -> bool {
        self.stopped.load(Ordering::SeqCst)
    }

    /// Fails the calling run if the operator has stopped the workspace, or
    /// this objective.
    pub fn ensure_running(&self) -> anyhow::Result<()> {
        if self.is_stopped() {
            anyhow::bail!("stopped by the operator");
        }
        if RUN.try_with(|run| run.cancelled.load(Ordering::SeqCst)).unwrap_or(false) {
            anyhow::bail!("cancelled by the operator");
        }
        RUN.try_with(|run| run.check_time()).unwrap_or(Ok(()))
    }

    /// Where an agent stands between two steps: it waits here while the
    /// operator holds its objective, and fails here once it is stopped.
    pub async fn checkpoint(&self) -> anyhow::Result<()> {
        loop {
            self.ensure_running()?;
            if !RUN.try_with(|run| run.paused.load(Ordering::SeqCst)).unwrap_or(false) {
                return Ok(());
            }
            tokio::time::sleep(std::time::Duration::from_millis(200)).await;
        }
    }

    /// Holds one objective before its agents' next step, or lets it go.
    /// `None` when it is not running, else whether that changed anything.
    pub fn pause(&self, workspace_id: &str, paused: bool) -> Option<bool> {
        self.runs().get(workspace_id).map(|run| run.paused.swap(paused, Ordering::SeqCst) != paused)
    }

    pub fn is_paused(&self, workspace_id: &str) -> bool {
        self.runs().get(workspace_id).is_some_and(|run| run.paused.load(Ordering::SeqCst))
    }

    fn runs(&self) -> std::sync::MutexGuard<'_, HashMap<String, Arc<RunContext>>> {
        // Only inserted into and removed from, so it is sound after a panic.
        self.runs.lock().unwrap_or_else(|e| e.into_inner())
    }

    /// Starts counting for one objective. `max_tokens` and `max_seconds` are lower
    /// limits of its own; the server's are never passed. `spent` is what it used before it was
    /// interrupted, in tokens and billionths of a dollar.
    pub fn begin(&self, workspace_id: &str, max_tokens: Option<u64>, max_seconds: Option<u64>, model: Option<String>, spent: (u64, u64)) -> Arc<RunContext> {
        let run = Arc::new(RunContext::new(max_tokens.map_or(self.max_tokens, |own| own.min(self.max_tokens))).with_model(model).with_time(max_seconds.into_iter().chain(self.max_seconds).min()).with_prices(self.prices.clone(), self.max_cost).with_spent(spent.0, spent.1));
        self.runs().insert(workspace_id.to_string(), run.clone());
        run
    }

    pub fn end(&self, workspace_id: &str) {
        self.runs().remove(workspace_id);
    }

    /// Tells one objective's agents something, from their next step on.
    /// `false` when it is not running.
    pub fn steer(&self, workspace_id: &str, instruction: String) -> bool {
        match self.runs().get(workspace_id) {
            Some(run) => {
                run.steering.lock().unwrap_or_else(|e| e.into_inner()).push(instruction);
                true
            }
            None => false,
        }
    }

    /// Stops one objective at its next step. `false` when it is not running.
    pub fn cancel(&self, workspace_id: &str) -> bool {
        match self.runs().get(workspace_id) {
            Some(run) => {
                run.cancelled.store(true, Ordering::SeqCst);
                true
            }
            None => false,
        }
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
        if let (Some(hook), "objective.completed" | "objective.failed" | "approval.requested") = (&self.webhook, kind) {
            hook.send(kind, workspace_id, kind.split_once('.').map_or(kind, |(_, status)| status));
        }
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

pub(crate) async fn load<T: DeserializeOwned>(db: &Db, key: &'static str) -> anyhow::Result<Option<T>> {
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
/// may use a terminal and the solvers in a sandbox, read or browse public https pages and
/// read its mail, and only through one hop of delegation. Sending an email
/// clicking or typing in a page and filling in a stored secret always wait
/// for a person. For everything else, whether a person
/// approves each step first is chosen per objective.
fn default_policy() -> PolicySet {
    PolicySet::from_yaml(
        &r#"
apiVersion: mycel.dev/v1alpha1
kind: Policy
id: mycel-server-default-v1
subjects:
  - organization: mycel.workspace
rules:
  - { action: tool.shell_exec, resource: "sandbox://*", effect: allow }
  - { action: solver.run, resource: "solver://*", effect: allow }
  - { action: watch.tell, resource: "watch://*", effect: allow }
  - { action: problem.note, resource: "problem://*", effect: allow }
  - { action: web.fetch, resource: "https://*", effect: allow }
  - { action: web.download, resource: "https://*", effect: allow }
  - { action: browser.read, resource: "https://*", effect: allow }
  - { action: browser.act, resource: "browser://*", effect: approval }
  - { action: browser.fill_secret, resource: "secret://*", effect: approval }
  - { action: mail.read, resource: "mail://*", effect: allow }
  - { action: mail.send, resource: "mail://*", effect: approval }
  - { action: integration.call, resource: "service://*", effect: approval }
  - { action: policy.fill, resource: "insurer://*", effect: allow }
  - { action: policy.submit, resource: "insurer://*", effect: approval }
delegation:
  max_depth: 1
"#
        .replace("organization: mycel.workspace", &format!("organization: {}", org())),
    )
    .expect("built-in default policy must parse")
}

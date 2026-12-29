pub mod agents;
pub mod auth;
pub mod authz;
pub mod db;
pub mod federation;
pub mod integrations;
pub mod mail;
pub mod mcp;
pub mod orchestrate;
pub mod provider;
pub mod routes;
pub mod runner;
pub mod scheduler;
pub mod solvers;
pub mod state;
pub mod tool;
pub mod work;

use std::sync::Arc;

use crate::db::Db;
use crate::mail::MailConfig;
use crate::provider::ModelProvider;
use crate::state::AppState;

/// Opens (creating if needed) the SQLite database at `path` and applies the
/// schema on first open. `path` may be `:memory:` for tests.
pub fn open_db(path: &str) -> anyhow::Result<Db> {
    Db::open(path)
}

/// Builds the runtime on `db`: restores saved state, advertises the
/// installed tools and closes out work a previous process left running.
pub async fn build_app(db: Db, provider: Arc<dyn ModelProvider>) -> anyhow::Result<Arc<AppState>> {
    build_with(db, provider, Settings::from_env()?).await
}

/// What the operator has given the agents beyond the defaults.
#[derive(Debug, Default)]
pub struct Settings {
    /// Mailboxes, when `MYCEL_MAIL_DOMAIN` is set.
    pub mail: Option<MailConfig>,
    /// Passwords and keys agents can fill into pages without seeing them.
    pub secrets: tool::Secrets,
    /// Agents with a machine of their own.
    pub runners: runner::Runners,
    /// The most model tokens one objective may use. Unset, 500,000.
    pub max_tokens: Option<u64>,
    /// Models an objective may ask for in place of the server's.
    pub models: Vec<String>,
    /// Tokens for connected services.
    pub integration_tokens: integrations::Tokens,
    /// `MYCEL_REVIEW_FIXES=1`: a fix learned from a recovery is kept only
    /// after a person approves it.
    pub review_fixes: bool,
    /// The Python that has mycel's solvers.
    pub solvers: SolverPython,
}

#[derive(Debug, Default)]
pub enum SolverPython {
    /// No solvers.
    #[default]
    Off,
    /// `python3`, if mycel is installed there.
    Find,
    /// `MYCEL_PYTHON`: this one, or the server does not start.
    Use(String),
}

impl Settings {
    pub fn from_env() -> anyhow::Result<Self> {
        if let Ok(named) = std::env::var("MYCEL_ORG") {
            mycel_core::TrustDomain::parse(&named).map_err(|_| anyhow::anyhow!("MYCEL_ORG must be a domain like agents.example.com, not {named:?}"))?;
        }
        let max_tokens = match std::env::var("MYCEL_MAX_TOKENS") {
            Ok(n) => Some(n.trim().parse().map_err(|_| anyhow::anyhow!("MYCEL_MAX_TOKENS must be a whole number, not {n:?}"))?),
            Err(_) => None,
        };
        // `MYCEL_MODELS` is a comma-separated list of model names the provider also serves.
        let models = std::env::var("MYCEL_MODELS").unwrap_or_default().split(',').map(str::trim).filter(|m| !m.is_empty()).map(String::from).collect();
        Ok(Self { mail: MailConfig::from_env(), secrets: tool::Secrets::from_env()?, runners: runner::Runners::from_env()?, max_tokens, models, integration_tokens: integrations::Tokens::from_env(), review_fixes: std::env::var("MYCEL_REVIEW_FIXES").is_ok_and(|v| v == "1"), solvers: std::env::var("MYCEL_PYTHON").ok().filter(|p| !p.is_empty()).map_or(SolverPython::Find, SolverPython::Use) })
    }
}

/// [`build_app`] with the settings given instead of read from the environment.
pub async fn build_with(db: Db, provider: Arc<dyn ModelProvider>, settings: Settings) -> anyhow::Result<Arc<AppState>> {
    let state = Arc::new(AppState::open(db, provider, settings).await?);
    orchestrate::seed_registry(&state).await;
    orchestrate::recover(&state).await?;
    Ok(state)
}

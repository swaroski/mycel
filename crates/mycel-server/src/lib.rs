pub mod agents;
pub mod auth;
pub mod authz;
pub mod db;
pub mod mail;
pub mod mcp;
pub mod orchestrate;
pub mod provider;
pub mod routes;
pub mod scheduler;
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
/// Agents get mailboxes when `MYCEL_MAIL_DOMAIN` is set.
pub async fn build_app(db: Db, provider: Arc<dyn ModelProvider>) -> anyhow::Result<Arc<AppState>> {
    build_with(db, provider, MailConfig::from_env()).await
}

/// [`build_app`] with the mail settings given instead of read from the environment.
pub async fn build_with(db: Db, provider: Arc<dyn ModelProvider>, mail: Option<MailConfig>) -> anyhow::Result<Arc<AppState>> {
    let state = Arc::new(AppState::open(db, provider, mail).await?);
    orchestrate::seed_registry(&state).await;
    orchestrate::recover(&state).await?;
    Ok(state)
}

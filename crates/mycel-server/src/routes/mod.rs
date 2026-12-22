mod approvals;
mod automations;
mod knowledge;
mod objectives;
pub mod ops;
mod system;

use std::sync::Arc;

use axum::Router;
use axum::routing::{get, post, put};

use crate::state::AppState;

pub fn router(state: Arc<AppState>) -> Router {
    Router::new()
        .route("/api/objectives", post(objectives::create).get(objectives::list))
        .route("/api/objectives/{id}", get(objectives::get_one))
        .route("/api/objectives/{id}/events", get(objectives::events))
        .route("/api/connections", get(system::list_connections))
        .route("/api/audit", get(system::list_audit))
        .route("/api/automations", post(automations::create).get(automations::list))
        .route("/api/automations/{id}/toggle", post(automations::toggle))
        .route("/api/automations/{id}", axum::routing::delete(automations::delete))
        .route("/api/knowledge", post(knowledge::create).get(knowledge::list))
        .route("/api/knowledge/{id}", axum::routing::delete(knowledge::delete))
        .route("/api/approvals", get(approvals::list_pending))
        .route("/api/approvals/{id}/decide", post(approvals::decide))
        .route("/api/system", get(ops::system))
        .route("/api/system/limits", put(ops::set_limits))
        .route("/api/system/stopped", put(ops::set_stopped))
        .route("/mcp", post(crate::mcp::handle))
        .route("/api/registry", get(ops::registry))
        .route("/api/agents", get(ops::agents))
        .route("/api/agents/{name}/retire", post(ops::retire_agent))
        .route("/api/mail/inbound", post(ops::inbound_mail))
        .route("/api/events", get(ops::events))
        .route("/api/skills", get(ops::skills))
        .route("/api/skills/{name}", axum::routing::delete(ops::forget_skill))
        .route("/api/memory", get(ops::memory))
        .with_state(state)
}

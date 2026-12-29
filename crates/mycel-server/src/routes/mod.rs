mod approvals;
mod automations;
mod knowledge;
mod objectives;
mod solves;
pub mod ops;
mod system;

use std::sync::Arc;

use axum::Router;
use axum::routing::{get, post, put};

use crate::state::AppState;

pub fn router(state: Arc<AppState>) -> Router {
    Router::new()
        // Five attached files of 1 MB each, as base64, fit in this.
        .route("/api/objectives", post(objectives::create).layer(axum::extract::DefaultBodyLimit::max(8 << 20)).get(objectives::list))
        .route("/api/objectives/{id}", get(objectives::get_one))
        .route("/api/objectives/{id}/events", get(objectives::events))
        .route("/api/objectives/{id}/cancel", post(objectives::cancel))
        .route("/api/objectives/{id}/steer", post(objectives::steer))
        .route("/api/objectives/{id}/pause", post(objectives::pause))
        // Files travel as base64, a third larger than they are.
        .route("/api/solves", post(solves::create).layer(axum::extract::DefaultBodyLimit::max(crate::solvers::MAX_BYTES / 3 * 4 + (1 << 20))).get(solves::list))
        .route("/api/solves/{id}", get(solves::get_one).delete(solves::remove))
        .route("/api/solves/{id}/cancel", post(solves::cancel))
        .route("/api/solves/{id}/request", get(solves::request))
        .route("/api/solves/{id}/bundle", get(solves::bundle))
        .route("/api/solves/{id}/verify", post(solves::verify))
        .route("/api/solves/{id}/replay", post(solves::replay))
        .route("/api/solvers/{name}/example", get(solves::example))
        .route("/api/flows/{name}", axum::routing::put(solves::save_flow).delete(solves::remove_saved))
        .route("/api/solvers/{name}", axum::routing::put(solves::save_written).delete(solves::remove_saved))
        .route("/api/solvers/{name}/source", get(solves::source))
        .route("/api/solvers", get(solves::solvers))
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
        .route("/api/security", get(ops::security))
        .route("/api/system/limits", put(ops::set_limits))
        .route("/api/system/stopped", put(ops::set_stopped))
        .route("/mcp", post(crate::mcp::handle))
        .route("/api/registry", get(ops::registry))
        .route("/api/agents", get(ops::agents))
        .route("/api/agents/{name}/retire", post(ops::retire_agent))
        .route("/api/agents/{name}/files", get(ops::agent_files))
        .route("/api/agents/{name}/files/{*path}", get(ops::agent_file))
        .route("/api/mail/inbound", post(ops::inbound_mail))
        .route("/api/integrations", get(ops::integrations).post(ops::connect_integration))
        .route("/api/integrations/{name}", axum::routing::delete(ops::remove_integration))
        .route("/api/federation", get(ops::federation))
        .route("/api/federation/partners", post(ops::add_partner))
        .route("/api/federation/partners/{domain}", axum::routing::delete(ops::remove_partner))
        .route("/api/events", get(ops::events))
        .route("/api/skills", get(ops::skills))
        .route("/api/skills/{name}", axum::routing::delete(ops::forget_skill))
        .route("/api/memory", get(ops::memory))
        .with_state(state)
}

/// Where partner organizations call. It takes no access token: each call
/// has to carry a grant the partner signed for this organization.
pub fn federation(state: Arc<AppState>) -> Router {
    Router::new().route("/federation/mcp", post(crate::mcp::federated)).route("/hooks/resend", post(ops::resend_mail)).with_state(state)
}

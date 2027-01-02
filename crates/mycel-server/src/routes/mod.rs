mod access;
pub mod approvals;
mod automations;
mod changes;
mod connectors;
mod knowledge;
mod objectives;
mod rules;
mod people;
mod sign_ins;
mod solves;
pub mod ops;
pub mod problems;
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
        .route("/api/objectives/{id}/continue", post(objectives::resume))
        .route("/api/objectives/{id}/steer", post(objectives::steer))
        .route("/api/objectives/{id}/pause", post(objectives::pause))
        // Files travel as base64, a third larger than they are.
        .route("/api/solves", post(solves::create).layer(axum::extract::DefaultBodyLimit::max(crate::solvers::MAX_BYTES / 3 * 4 + (1 << 20))).get(solves::list))
        .route("/api/solves/draft", post(solves::draft))
        .route("/api/watches", post(solves::watch).get(solves::watches))
        .route("/api/watches/{id}", axum::routing::delete(solves::unwatch))
        .route("/api/watches/{id}/history", get(solves::watch_history))
        .route("/api/watches/{id}/accept", post(solves::accept))
        .route("/api/discover", post(solves::discover))
        .route("/api/challenges", post(solves::challenge).get(solves::challenges))
        .route("/api/challenges/{id}", axum::routing::delete(solves::end_challenge))
        .route("/api/challenges/{id}/public", get(solves::public_problem))
        .route("/api/challenges/{id}/enter", post(solves::enter))
        .route("/api/challenges/{id}/evolve", post(solves::evolve))
        .route("/api/solves/{id}", get(solves::get_one).delete(solves::remove))
        .route("/api/solves/{id}/cancel", post(solves::cancel))
        .route("/api/solves/{id}/request", get(solves::request))
        .route("/api/solves/{id}/report", get(solves::report))
        .route("/api/solves/{id}/bundle", get(solves::bundle))
        .route("/api/solves/{id}/notebook", get(solves::notebook))
        .route("/api/solves/{id}/verify", post(solves::verify))
        .route("/api/solves/{id}/replay", post(solves::replay))
        .route("/api/solves/{id}/sensitivity", post(solves::sensitivity))
        .route("/api/solves/{id}/facts", get(solves::facts))
        .route("/api/solves/{id}/whatif", post(solves::what_if))
        .route("/api/lessons", get(solves::lessons))
        .route("/api/agents/review", post(solves::review_agents))
        .route("/api/solvers/{name}/example", get(solves::example))
        .route("/api/flows/{name}", axum::routing::put(solves::save_flow).delete(solves::remove_saved))
        .route("/api/solvers/{name}", axum::routing::put(solves::save_written).delete(solves::remove_saved))
        .route("/api/solvers/{name}/source", get(solves::source))
        .route("/api/solvers", get(solves::solvers))
        .route("/api/packages", get(solves::packages))
        .route("/api/connections", get(system::list_connections))
        .route("/api/audit", get(system::list_audit))
        .route("/api/automations", post(automations::create).get(automations::list))
        .route("/api/automations/{id}/toggle", post(automations::toggle))
        .route("/api/automations/{id}", axum::routing::delete(automations::delete))
        .route("/api/knowledge", post(knowledge::create).get(knowledge::list))
        .route("/api/knowledge/{id}", axum::routing::delete(knowledge::delete))
        .route("/api/approvals", get(approvals::list_pending))
        .route("/api/approvals/{id}/decide", post(approvals::decide))
        .route("/api/keys", get(access::keys).post(access::create))
        .route("/api/keys/{id}", axum::routing::delete(access::revoke))
        .route("/api/calls", get(access::calls))
        .route("/api/people", get(people::list).post(people::add))
        .route("/api/people/{id}", post(people::change))
        .route("/api/rules", get(rules::list).post(rules::create))
        .route("/api/rules/{id}", post(rules::edit))
        .route("/api/changes", get(changes::list).post(changes::create))
        .route("/api/changes/{id}", get(changes::get_one).post(changes::act))
        .route("/api/policies", get(changes::policies).put(changes::set_policies))
        .route("/api/corrections", get(changes::corrections))
        .route("/api/corrections/{id}", put(changes::correct).delete(changes::forget))
        .route("/api/problems", get(problems::list).post(problems::create))
        .route("/api/problems/{id}", get(problems::get_one).post(problems::act))
        .route("/api/problems/{id}/investigate", post(problems::investigate))
        .route("/api/problems/{id}/carry-out", post(problems::carry_out))
        .route("/api/problems/{id}/undo", post(problems::undo))
        .route("/api/autonomy", get(problems::autonomy).put(problems::set_autonomy))
        .route("/api/impact", get(problems::impact))
        .route("/api/map", get(problems::map))
        .route("/api/map/{id}", get(problems::map_one))
        .route("/api/solves/{id}/problems", post(problems::track))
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
        .route("/api/connectors", get(connectors::list).post(connectors::code))
        .route("/api/connectors/{service}", axum::routing::delete(connectors::remove))
        .route("/api/sign-ins", get(sign_ins::list))
        .route("/api/sign-ins/{service}", put(sign_ins::set_up).post(sign_ins::start).delete(sign_ins::sign_out))
        .route("/api/federation", get(ops::federation))
        .route("/api/federation/partners", post(ops::add_partner))
        .route("/api/federation/partners/{domain}", axum::routing::delete(ops::remove_partner))
        .route("/api/events", get(ops::events))
        .route("/api/skills", get(ops::skills))
        .route("/api/skills/{name}", axum::routing::delete(ops::forget_skill))
        .route("/api/memory", get(ops::memory))
        .with_state(state)
}

/// Where a service sends a person back to after they sign in to it.
pub fn returning(state: Arc<AppState>) -> Router {
    Router::new().route(crate::oauth::RETURN_PATH, get(sign_ins::back)).with_state(state)
}

/// Where the connector on a customer's computer calls. It shows a key of its
/// own, or a one-time code the first time.
pub fn connector(state: Arc<AppState>) -> Router {
    Router::new()
        .route("/connector/pair", post(connectors::pair))
        .route("/connector/hello", post(connectors::hello))
        .route("/connector/poll", post(connectors::poll))
        .route("/connector/take", post(connectors::take))
        .route("/connector/result", post(connectors::result))
        .with_state(state)
}

/// Where partner organizations and other systems call. It takes no access
/// token: each call has to carry a grant the partner signed for this
/// organization, a signature, or the token of the one watch it feeds.
pub fn federation(state: Arc<AppState>) -> Router {
    Router::new().route("/federation/mcp", post(crate::mcp::federated)).route("/hooks/resend", post(ops::resend_mail)).route("/hooks/watch/{id}", post(solves::event)).with_state(state)
}

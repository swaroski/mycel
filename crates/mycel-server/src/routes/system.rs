use std::sync::Arc;

use axum::Json;
use axum::extract::State;
use axum::response::IntoResponse;
use serde::Serialize;

use crate::state::AppState;

#[derive(Serialize)]
pub struct Connection {
    pub name: String,
    pub kind: String,
    pub status: String,
}

/// Reports what is actually wired in, not a fabricated integration catalog.
pub async fn list_connections(State(state): State<Arc<AppState>>) -> impl IntoResponse {
    Json(vec![Connection {
        name: state.provider.name().to_string(),
        kind: "model_provider".to_string(),
        status: "connected".to_string(),
    }])
}

/// The real hash-chained audit trail, newest first, for the Administration
/// screen — every authorization decision the policy engine has made.
pub async fn list_audit(State(state): State<Arc<AppState>>) -> impl IntoResponse {
    match state.audit.read_all() {
        Ok(mut events) => {
            events.reverse();
            Json(events).into_response()
        }
        Err(e) => {
            (axum::http::StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response()
        }
    }
}

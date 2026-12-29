use std::sync::Arc;

use axum::Json;
use axum::extract::{Path, State};
use axum::http::StatusCode;
use axum::response::{IntoResponse, Response};
use base64::Engine as _;
use serde::Deserialize;
use serde_json::{Value, json};

use super::objectives::AttachmentBody;
use crate::solvers;
use crate::state::AppState;

#[derive(Deserialize)]
pub struct CreateSolve {
    pub solver: String,
    /// `objective`, `datasets` (role to file name, or to a list of them),
    /// `constraints`, `parameters` and `seed`, as in a problem file.
    pub problem: Value,
    #[serde(default)]
    pub files: Vec<AttachmentBody>,
}

pub async fn solvers(State(state): State<Arc<AppState>>) -> Response {
    let found = state.solvers.as_ref();
    Json(json!({ "installed": found.is_some(), "solvers": found.map(|s| s.list()).unwrap_or_default() })).into_response()
}

pub async fn create(State(state): State<Arc<AppState>>, Json(body): Json<CreateSolve>) -> Response {
    let mut files = Vec::new();
    for file in body.files {
        match base64::engine::general_purpose::STANDARD.decode(&file.content) {
            Ok(content) => files.push((file.name, content)),
            Err(_) => return (StatusCode::BAD_REQUEST, format!("{} is not base64", file.name)).into_response(),
        }
    }
    match solvers::start(&state, solvers::Request { solver: body.solver, problem: body.problem, files }).await {
        Ok(id) => (StatusCode::ACCEPTED, Json(json!({ "id": id, "status": "running" }))).into_response(),
        Err(why) => (StatusCode::BAD_REQUEST, why).into_response(),
    }
}

pub async fn list(State(state): State<Arc<AppState>>) -> Response {
    match solvers::recent(&state).await {
        Ok(rows) => Json(rows).into_response(),
        Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response(),
    }
}

pub async fn get_one(State(state): State<Arc<AppState>>, Path(id): Path<String>) -> Response {
    match solvers::get(&state, id).await {
        Ok(Some(solve)) => Json(solve).into_response(),
        Ok(None) => (StatusCode::NOT_FOUND, "no solve has that id").into_response(),
        Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response(),
    }
}

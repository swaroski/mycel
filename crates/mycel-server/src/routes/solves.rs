use std::sync::Arc;

use axum::Json;
use axum::extract::{Path, State};
use axum::http::{StatusCode, header};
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

fn reply(done: Result<Value, String>) -> Response {
    match done {
        Ok(value) => Json(value).into_response(),
        Err(why) => (StatusCode::CONFLICT, why).into_response(),
    }
}

/// The solver's own example, in the shape `create` takes.
pub async fn example(State(state): State<Arc<AppState>>, Path(name): Path<String>) -> Response {
    reply(solvers::example(&state, &name).await)
}

/// What a solve was given, in the shape `create` takes.
pub async fn request(State(state): State<Arc<AppState>>, Path(id): Path<String>) -> Response {
    reply(solvers::request(&state, &id).await)
}

pub async fn verify(State(state): State<Arc<AppState>>, Path(id): Path<String>) -> Response {
    reply(solvers::again(&state, &id, "verify").await)
}

pub async fn replay(State(state): State<Arc<AppState>>, Path(id): Path<String>) -> Response {
    reply(solvers::again(&state, &id, "replay").await)
}

pub async fn bundle(State(state): State<Arc<AppState>>, Path(id): Path<String>) -> Response {
    match solvers::bundle(&state, &id).await {
        Ok(bytes) => {
            let name = format!("attachment; filename=\"solve-{id}.tar.gz\"");
            ([(header::CONTENT_TYPE, "application/gzip".to_string()), (header::CONTENT_DISPOSITION, name)], bytes).into_response()
        }
        Err(why) => (StatusCode::CONFLICT, why).into_response(),
    }
}

pub async fn cancel(State(state): State<Arc<AppState>>, Path(id): Path<String>) -> Response {
    match solvers::cancel(&state, &id).await {
        Ok(true) => StatusCode::NO_CONTENT.into_response(),
        Ok(false) => (StatusCode::NOT_FOUND, "that solve is not running").into_response(),
        Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response(),
    }
}

pub async fn remove(State(state): State<Arc<AppState>>, Path(id): Path<String>) -> Response {
    match solvers::delete(&state, &id).await {
        Ok(()) => StatusCode::NO_CONTENT.into_response(),
        Err(why) => (StatusCode::CONFLICT, why).into_response(),
    }
}

/// Saves a solver made of other solvers. `mycel flow` takes the same definition.
pub async fn save_flow(State(state): State<Arc<AppState>>, Path(name): Path<String>, Json(definition): Json<serde_json::Value>) -> Response {
    changed(solvers::change(&state, &name, solvers::Change::Flow(&definition)).await)
}

pub async fn remove_saved(State(state): State<Arc<AppState>>, Path(name): Path<String>) -> Response {
    changed(solvers::change(&state, &name, solvers::Change::Removed).await)
}

/// Saves a solver with its code, in the shape `source` gives.
pub async fn save_written(State(state): State<Arc<AppState>>, Path(name): Path<String>, Json(definition): Json<serde_json::Value>) -> Response {
    changed(solvers::change(&state, &name, solvers::Change::Written(&definition)).await)
}

pub async fn source(State(state): State<Arc<AppState>>, Path(name): Path<String>) -> Response {
    reply(solvers::source(&state, &name).await)
}

fn changed(done: Result<(), String>) -> Response {
    match done {
        Ok(()) => StatusCode::NO_CONTENT.into_response(),
        Err(why) => (StatusCode::BAD_REQUEST, why).into_response(),
    }
}

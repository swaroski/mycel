use std::sync::Arc;

use axum::Json;
use axum::extract::{Path, State};
use axum::http::StatusCode;
use axum::response::{IntoResponse, Response};
use serde_json::json;

use crate::people::{self, Change, New};
use crate::state::AppState;

fn wrong(why: String) -> Response {
    (StatusCode::UNPROCESSABLE_ENTITY, why).into_response()
}

pub async fn list(State(state): State<Arc<AppState>>) -> Response {
    people::all(&state).await.map_or_else(|e| (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response(), |all| Json(all).into_response())
}

/// The one answer that holds the code of the link.
pub async fn add(State(state): State<Arc<AppState>>, Json(new): Json<New>) -> Response {
    people::add(&state, new).await.map_or_else(wrong, |(person, code)| (StatusCode::CREATED, Json(json!({ "person": person, "code": code }))).into_response())
}

pub async fn change(State(state): State<Arc<AppState>>, Path(id): Path<String>, Json(to): Json<Change>) -> Response {
    people::change(&state, &id, to).await.map_or_else(wrong, |code| Json(json!({ "code": code })).into_response())
}

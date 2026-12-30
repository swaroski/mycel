use std::sync::Arc;

use axum::Json;
use axum::extract::{Path, State};
use axum::http::StatusCode;
use axum::response::{IntoResponse, Response};
use serde_json::json;

use crate::access::{self, New};
use crate::state::AppState;

fn failed(e: anyhow::Error) -> Response {
    (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response()
}

pub async fn keys(State(state): State<Arc<AppState>>) -> Response {
    access::keys(&state).await.map_or_else(failed, |all| Json(all).into_response())
}

/// The one answer that holds the key itself.
pub async fn create(State(state): State<Arc<AppState>>, Json(new): Json<New>) -> Response {
    match access::create(&state, new).await {
        Ok((key, secret)) => (StatusCode::CREATED, Json(json!({ "id": key.id, "name": key.name, "key": secret }))).into_response(),
        Err(why) => (StatusCode::UNPROCESSABLE_ENTITY, why).into_response(),
    }
}

pub async fn revoke(State(state): State<Arc<AppState>>, Path(id): Path<String>) -> Response {
    match access::revoke(&state, &id).await {
        Ok(true) => StatusCode::NO_CONTENT.into_response(),
        Ok(false) => (StatusCode::NOT_FOUND, "no working key has that id").into_response(),
        Err(e) => failed(e),
    }
}

pub async fn calls(State(state): State<Arc<AppState>>) -> Response {
    access::calls(&state).await.map_or_else(failed, |all| Json(all).into_response())
}

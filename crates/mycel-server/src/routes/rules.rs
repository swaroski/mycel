use std::sync::Arc;

use axum::Json;
use axum::extract::{Path, State};
use axum::http::StatusCode;
use axum::response::{IntoResponse, Response};
use serde::Deserialize;
use serde_json::json;

use crate::rules::{self, Edit, New};
use crate::state::AppState;

pub async fn list(State(state): State<Arc<AppState>>) -> Response {
    match rules::list(&state).await {
        Ok(all) => Json(all).into_response(),
        Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response(),
    }
}

pub async fn create(State(state): State<Arc<AppState>>, Json(new): Json<New>) -> Response {
    match rules::create(&state, new).await {
        Ok(id) => (StatusCode::CREATED, Json(json!({ "id": id }))).into_response(),
        Err(why) => (StatusCode::UNPROCESSABLE_ENTITY, why).into_response(),
    }
}

#[derive(Debug, Deserialize)]
pub struct Change {
    pub set: Edit,
}

pub async fn edit(State(state): State<Arc<AppState>>, Path(id): Path<String>, Json(change): Json<Change>) -> Response {
    match rules::edit(&state, &id, change.set).await {
        Ok(true) => StatusCode::NO_CONTENT.into_response(),
        Ok(false) => (StatusCode::NOT_FOUND, "there is no such rule").into_response(),
        Err(why) => (StatusCode::UNPROCESSABLE_ENTITY, why).into_response(),
    }
}

use std::sync::Arc;

use axum::Json;
use axum::extract::{Path, Query, State};
use axum::http::StatusCode;
use axum::response::{IntoResponse, Response};
use serde::Deserialize;
use serde_json::{Value, json};

use crate::bounds::Autonomy;
use crate::problems::{self, Act, Refused, Written};
use crate::state::AppState;

fn refused(why: Refused) -> Response {
    let status = match why {
        Refused::Missing => StatusCode::NOT_FOUND,
        Refused::Moved => StatusCode::CONFLICT,
        Refused::Role => StatusCode::FORBIDDEN,
        Refused::Wrong(_) => StatusCode::BAD_REQUEST,
        Refused::Failed(_) => StatusCode::INTERNAL_SERVER_ERROR,
    };
    (status, why.to_string()).into_response()
}

pub async fn list(State(state): State<Arc<AppState>>) -> Response {
    problems::list(&state).await.map_or_else(|e| refused(e.into()), |all| Json(all).into_response())
}

pub async fn create(State(state): State<Arc<AppState>>, Json(body): Json<Written>) -> Response {
    problems::write(&state, body).await.map_or_else(refused, |id| (StatusCode::CREATED, Json(json!({ "id": id }))).into_response())
}

pub async fn get_one(State(state): State<Arc<AppState>>, Path(id): Path<String>) -> Response {
    problems::view(&state, &id).await.map_or_else(refused, |one| Json(one).into_response())
}

#[derive(Debug, Deserialize)]
pub struct Asked {
    /// The version the person looked at.
    pub version: i64,
    #[serde(rename = "do")]
    pub act: Act,
}

pub async fn act(State(state): State<Arc<AppState>>, Path(id): Path<String>, Json(body): Json<Asked>) -> Response {
    problems::act(&state, &id, None, Some(body.version), body.act).await.map_or_else(refused, |version| Json(json!({ "version": version })).into_response())
}

#[derive(Debug, Deserialize)]
pub struct Seen {
    pub version: i64,
}

pub async fn investigate(State(state): State<Arc<AppState>>, Path(id): Path<String>, Json(body): Json<Seen>) -> Response {
    problems::investigate(&state, &id, body.version).await.map_or_else(refused, |work| (StatusCode::ACCEPTED, Json(json!({ "objective": work }))).into_response())
}

pub async fn carry_out(State(state): State<Arc<AppState>>, Path(id): Path<String>, Json(body): Json<Seen>) -> Response {
    problems::carry_out(&state, &id, body.version).await.map_or_else(refused, |work| (StatusCode::ACCEPTED, Json(json!({ "objective": work }))).into_response())
}

pub async fn undo(State(state): State<Arc<AppState>>, Path(id): Path<String>, Json(body): Json<Seen>) -> Response {
    problems::undo(&state, &id, body.version).await.map_or_else(refused, |work| (StatusCode::ACCEPTED, Json(json!({ "objective": work }))).into_response())
}

/// How far agents may go in each department.
pub async fn autonomy(State(state): State<Arc<AppState>>) -> Response {
    Autonomy::load(&state).await.map_or_else(|e| refused(e.into()), |set| Json(set).into_response())
}

pub async fn set_autonomy(State(state): State<Arc<AppState>>, Json(body): Json<Autonomy>) -> Response {
    body.save(&state).await.map_or_else(|why| (StatusCode::BAD_REQUEST, why).into_response(), |set| Json(set).into_response())
}

/// Takes in what a finished solve found.
pub async fn track(State(state): State<Arc<AppState>>, Path(solve): Path<String>) -> Response {
    let done: Result<Value, String> = problems::track(&state, &solve).await;
    done.map_or_else(|why| (StatusCode::CONFLICT, why).into_response(), |counts| Json(counts).into_response())
}

pub async fn impact(State(state): State<Arc<AppState>>) -> Response {
    problems::impact(&state).await.map_or_else(|e| refused(e.into()), |all| Json(all).into_response())
}

#[derive(Debug, Deserialize)]
pub struct When {
    /// A time, to see what was known then.
    pub at: Option<String>,
}

pub async fn map(State(state): State<Arc<AppState>>, Query(when): Query<When>) -> Response {
    let at = match when.at.map(|t| chrono::DateTime::parse_from_rfc3339(&t).map(|t| t.with_timezone(&chrono::Utc).to_rfc3339())).transpose() {
        Ok(at) => at,
        Err(_) => return (StatusCode::BAD_REQUEST, "give the time as 2027-01-31T12:00:00Z").into_response(),
    };
    crate::map::list(&state, at).await.map_or_else(|e| refused(e.into()), |all| Json(all).into_response())
}

pub async fn map_one(State(state): State<Arc<AppState>>, Path(id): Path<String>) -> Response {
    match crate::map::one(&state, &id).await {
        Ok(Some(one)) => Json(one).into_response(),
        Ok(None) => (StatusCode::NOT_FOUND, "nothing on the map has that id").into_response(),
        Err(e) => refused(e.into()),
    }
}

use std::sync::Arc;

use axum::Json;
use axum::extract::{Path, State};
use axum::http::StatusCode;
use axum::response::{IntoResponse, Response};
use serde::Deserialize;
use serde_json::json;

use crate::changes::{self, Act, KINDS, Policy, Refused};
use crate::mail::DESK;
use crate::state::AppState;

fn internal(e: impl std::fmt::Display) -> Response {
    (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response()
}

fn missing() -> Response {
    (StatusCode::NOT_FOUND, "there is no such policy change").into_response()
}

/// Every job in short, and what the page needs to know about the desk.
pub async fn list(State(state): State<Arc<AppState>>) -> Response {
    let Some(desk) = &state.desk else { return Json(json!({ "on": false, "changes": [] })).into_response() };
    match changes::list(&state).await {
        Ok(all) => {
            let short = all.iter().map(|c| json!({ "id": c.id, "status": c.status, "sentence": c.sentence(), "from": c.from, "created_at": c.created_at, "insurer": c.policy.as_ref().map(|p| &p.insurer) })).collect::<Vec<_>>();
            Json(json!({
                "on": true,
                "practice": desk.practice.is_some(),
                "staff": desk.staff.iter().map(|s| &s.name).collect::<Vec<_>>(),
                "insurers": desk.insurers.iter().map(|i| &i.name).collect::<Vec<_>>(),
                "kinds": KINDS,
                "address": state.mail.as_ref().map(|m| m.address(DESK)),
                "sends_mail": state.mail.as_ref().is_some_and(|m| m.sends_outside()),
                "browser": state.browser.is_some(),
                "changes": short,
            }))
            .into_response()
        }
        Err(e) => internal(e),
    }
}

pub async fn get_one(State(state): State<Arc<AppState>>, Path(id): Path<String>) -> Response {
    let Some(desk) = &state.desk else { return missing() };
    match changes::get(&state, &id).await {
        Ok(Some(change)) => Json(changes::view(desk, &change)).into_response(),
        Ok(None) => missing(),
        Err(e) => internal(e),
    }
}

#[derive(Debug, Deserialize)]
pub struct Request {
    pub by: String,
    #[serde(default)]
    pub subject: String,
    pub text: String,
}

/// Somebody with a sign-in of their own acts under that name alone.
fn is(by: &str) -> bool {
    crate::people::name().is_none_or(|name| name == by)
}

fn not_you() -> Response {
    (StatusCode::FORBIDDEN, "You are signed in under another name. Choose your own.").into_response()
}

pub async fn create(State(state): State<Arc<AppState>>, Json(body): Json<Request>) -> Response {
    let Some(desk) = &state.desk else { return missing() };
    if !desk.staff.iter().any(|s| s.name == body.by) {
        return (StatusCode::BAD_REQUEST, "Say who you are first.").into_response();
    }
    if !is(&body.by) {
        return not_you();
    }
    if body.text.trim().is_empty() {
        return (StatusCode::BAD_REQUEST, "Paste the client's request.").into_response();
    }
    match changes::start(&state, &body.by, &body.subject, &body.text).await {
        Ok(id) => (StatusCode::CREATED, Json(json!({ "id": id }))).into_response(),
        Err(e) => internal(e),
    }
}

#[derive(Debug, Deserialize)]
pub struct Asked {
    pub by: String,
    #[serde(flatten)]
    pub act: Act,
}

pub async fn act(State(state): State<Arc<AppState>>, Path(id): Path<String>, Json(body): Json<Asked>) -> Response {
    if !is(&body.by) {
        return not_you();
    }
    match changes::act(&state, &id, &body.by, body.act).await {
        Ok(()) => StatusCode::NO_CONTENT.into_response(),
        Err(Refused::Moved) => (StatusCode::CONFLICT, "This has changed since you opened it. Look at it again.").into_response(),
        Err(Refused::Wrong(why)) => (StatusCode::BAD_REQUEST, why).into_response(),
        Err(Refused::Failed(e)) => internal(e),
    }
}

pub async fn policies(State(state): State<Arc<AppState>>) -> Response {
    changes::policies(&state).await.map_or_else(internal, |all| Json(all).into_response())
}

pub async fn set_policies(State(state): State<Arc<AppState>>, Json(list): Json<Vec<Policy>>) -> Response {
    match changes::set_policies(&state, list).await {
        Ok(count) => Json(json!({ "policies": count })).into_response(),
        Err(why) => (StatusCode::BAD_REQUEST, why).into_response(),
    }
}

pub async fn corrections(State(state): State<Arc<AppState>>) -> Response {
    changes::corrections(&state).await.map_or_else(internal, |all| Json(all).into_response())
}

#[derive(Debug, Deserialize)]
pub struct Use {
    pub used: String,
}

pub async fn correct(State(state): State<Arc<AppState>>, Path(id): Path<i64>, Json(body): Json<Use>) -> Response {
    let used = body.used.trim().to_string();
    if used.is_empty() || used.len() > 300 {
        return (StatusCode::BAD_REQUEST, "Say what to use for it.").into_response();
    }
    answer(changes::correct(&state, id, Some(used)).await)
}

pub async fn forget(State(state): State<Arc<AppState>>, Path(id): Path<i64>) -> Response {
    answer(changes::correct(&state, id, None).await)
}

fn answer(done: anyhow::Result<bool>) -> Response {
    match done {
        Ok(true) => StatusCode::NO_CONTENT.into_response(),
        Ok(false) => (StatusCode::NOT_FOUND, "it is not there any more").into_response(),
        Err(e) => internal(e),
    }
}

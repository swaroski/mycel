//! Signing in to connected services.

use std::sync::Arc;

use axum::Json;
use axum::extract::{Path, Query, State};
use axum::http::header::HOST;
use axum::http::{HeaderMap, StatusCode};
use axum::response::{IntoResponse, Redirect, Response};
use serde::Deserialize;
use serde_json::json;

use super::ops::admin;
use crate::oauth::Setup;
use crate::state::AppState;

fn refused(e: impl std::fmt::Display) -> Response {
    (StatusCode::UNPROCESSABLE_ENTITY, e.to_string()).into_response()
}

pub async fn list(State(state): State<Arc<AppState>>) -> Response {
    let ours = &state.integrations.sign_ins;
    match ours.list().await {
        Ok(all) => Json(json!({ "return_address": ours.return_address(), "missing": ours.missing(), "sign_ins": all })).into_response(),
        Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response(),
    }
}

pub async fn set_up(State(state): State<Arc<AppState>>, Path(service): Path<String>, Json(setup): Json<Setup>) -> Response {
    let detail = format!("{service} at {}", setup.token_url);
    match state.integrations.sign_ins.set_up(&service, setup).await {
        Ok(()) => admin(&state, "admin.sign_in_set_up", "sign_in.set_up", detail).map_or_else(|failed| failed, |()| StatusCode::NO_CONTENT.into_response()),
        Err(e) => refused(e),
    }
}

/// Answers with the address to send the person to.
pub async fn start(State(state): State<Arc<AppState>>, Path(service): Path<String>) -> Response {
    state.integrations.sign_ins.start(&service).await.map_or_else(refused, |url| Json(json!({ "url": url })).into_response())
}

pub async fn sign_out(State(state): State<Arc<AppState>>, Path(service): Path<String>) -> Response {
    match state.integrations.sign_ins.sign_out(&service).await {
        Ok(revoked) => admin(&state, "admin.signed_out", "sign_in.end", service).map_or_else(|failed| failed, |()| Json(json!({ "revoked": revoked })).into_response()),
        Err(e) => refused(e),
    }
}

#[derive(Debug, Deserialize)]
pub struct Back {
    #[serde(default)]
    state: String,
    #[serde(default)]
    code: Option<String>,
}

/// Where a service sends a person back to. Nobody is signed in to this server
/// on that request, so the one-time `state` is what vouches for it.
pub async fn back(State(state): State<Arc<AppState>>, headers: HeaderMap, Query(back): Query<Back>) -> Response {
    let host = headers.get(HOST).and_then(|h| h.to_str().ok()).unwrap_or_default();
    let (result, words) = match state.integrations.sign_ins.finish(host, &back.state, back.code.as_deref()).await {
        Ok(service) => match admin(&state, "admin.signed_in", "sign_in.finish", service.clone()) {
            Ok(()) => ("signed_in", service),
            Err(failed) => return failed,
        },
        Err(why) => ("sign_in_failed", why),
    };
    let words = reqwest::Url::parse_with_params("http://x", [(result, words)]).ok().and_then(|u| u.query().map(String::from)).unwrap_or_default();
    ([("referrer-policy", "no-referrer")], Redirect::to(&format!("/app/connections?{words}"))).into_response()
}

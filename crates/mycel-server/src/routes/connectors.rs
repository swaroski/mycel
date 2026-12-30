//! Computers that run the connector: pairing them, and the calls they make.

use std::sync::Arc;

use axum::Json;
use axum::extract::{Path, State};
use axum::http::{HeaderMap, StatusCode};
use axum::response::{IntoResponse, Response};
use serde::Deserialize;
use serde_json::{Value, json};

use super::ops::admin;
use crate::state::{AppState, org};

fn failed(e: impl std::fmt::Display) -> Response {
    (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response()
}

pub async fn list(State(state): State<Arc<AppState>>) -> Response {
    state.integrations.connectors.list().await.map_or_else(failed, |all| Json(all).into_response())
}

#[derive(Debug, Deserialize)]
pub struct Named {
    service: String,
}

/// A one-time code for the computer that runs `service`.
pub async fn code(State(state): State<Arc<AppState>>, Json(body): Json<Named>) -> Response {
    if let Err(why) = state.integrations.may_pair(&body.service) {
        return (StatusCode::UNPROCESSABLE_ENTITY, why.to_string()).into_response();
    }
    match state.integrations.connectors.code(&body.service).await {
        Ok(code) => admin(&state, "admin.connector_code", "connector.code", body.service).map_or_else(|failed| failed, |()| Json(json!({ "code": code })).into_response()),
        Err(e) => failed(e),
    }
}

/// Ends the computer's key and disconnects the service.
pub async fn remove(State(state): State<Arc<AppState>>, Path(service): Path<String>) -> Response {
    match state.integrations.remove(&service).await {
        Ok(_) => admin(&state, "admin.connector_removed", "connector.remove", service).map_or_else(|failed| failed, |()| StatusCode::NO_CONTENT.into_response()),
        Err(e) => failed(e),
    }
}

#[derive(Debug, Deserialize)]
pub struct Code {
    code: String,
}

pub async fn pair(State(state): State<Arc<AppState>>, Json(body): Json<Code>) -> Response {
    match state.integrations.connectors.pair(&body.code).await {
        Ok(Some((service, key))) => {
            if let Err(failed) = admin(&state, "admin.connector_paired", "connector.pair", service.clone()) {
                return failed;
            }
            let trust_key: Value = serde_json::from_str(&state.authority.public_key()).unwrap_or_default();
            Json(json!({ "service": service, "organization": org(), "trust_key": trust_key, "key": key })).into_response()
        }
        Ok(None) => (StatusCode::UNAUTHORIZED, "That code is not known, was used, or is more than ten minutes old. Make a new one.").into_response(),
        Err(e) => failed(e),
    }
}

/// The service whose computer makes this request.
async fn whose(state: &AppState, headers: &HeaderMap) -> Result<String, Response> {
    let key = crate::auth::bearer(headers).unwrap_or_default();
    match state.integrations.connectors.known(key).await {
        Ok(Some(service)) => Ok(service),
        Ok(None) => Err((StatusCode::UNAUTHORIZED, "This key is not known here.").into_response()),
        Err(e) => Err(failed(e)),
    }
}

#[derive(Debug, Deserialize)]
pub struct Hello {
    tools: Value,
}

pub async fn hello(State(state): State<Arc<AppState>>, headers: HeaderMap, Json(body): Json<Hello>) -> Response {
    let service = match whose(&state, &headers).await {
        Ok(service) => service,
        Err(answer) => return answer,
    };
    match state.integrations.connector_offers(&service, &body.tools).await {
        Ok(()) => StatusCode::NO_CONTENT.into_response(),
        Err(e) => (StatusCode::UNPROCESSABLE_ENTITY, e.to_string()).into_response(),
    }
}

pub async fn poll(State(state): State<Arc<AppState>>, headers: HeaderMap) -> Response {
    match whose(&state, &headers).await {
        Ok(service) => state.integrations.connectors.poll(&service).await.map_or_else(|| StatusCode::NO_CONTENT.into_response(), |job| Json(job).into_response()),
        Err(answer) => answer,
    }
}

#[derive(Debug, Deserialize)]
pub struct Taken {
    id: String,
}

pub async fn take(State(state): State<Arc<AppState>>, headers: HeaderMap, Json(body): Json<Taken>) -> Response {
    match whose(&state, &headers).await {
        Ok(service) if state.integrations.connectors.take(&service, &body.id) => StatusCode::NO_CONTENT.into_response(),
        Ok(_) => (StatusCode::GONE, "This call is no longer wanted.").into_response(),
        Err(answer) => answer,
    }
}

#[derive(Debug, Deserialize)]
pub struct Ended {
    id: String,
    status: String,
    output: String,
}

pub async fn result(State(state): State<Arc<AppState>>, headers: HeaderMap, Json(body): Json<Ended>) -> Response {
    match whose(&state, &headers).await {
        Ok(service) if state.integrations.connectors.result(&service, &body.id, &body.status, body.output) => StatusCode::NO_CONTENT.into_response(),
        Ok(service) => {
            tracing::warn!(%service, call = %body.id, status = %body.status, "a computer said how a call ended after nobody waited for it");
            (StatusCode::GONE, "Nobody waits for this call any more.").into_response()
        }
        Err(answer) => answer,
    }
}

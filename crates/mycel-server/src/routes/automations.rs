use std::sync::Arc;

use axum::Json;
use axum::extract::{Path, State};
use axum::http::StatusCode;
use axum::response::IntoResponse;
use chrono::Utc;
use serde::{Deserialize, Serialize};
use uuid::Uuid;

use crate::state::AppState;

#[derive(Deserialize)]
pub struct CreateAutomation {
    pub objective: String,
    pub interval_seconds: i64,
}

#[derive(Serialize)]
pub struct Automation {
    pub id: String,
    pub objective: String,
    pub interval_seconds: i64,
    pub enabled: bool,
    pub last_run_at: Option<String>,
    pub created_at: String,
}

pub async fn create(
    State(state): State<Arc<AppState>>,
    Json(body): Json<CreateAutomation>,
) -> impl IntoResponse {
    if body.objective.trim().is_empty() || body.interval_seconds < 10 {
        return (
            StatusCode::BAD_REQUEST,
            "objective must not be empty and interval_seconds must be >= 10",
        )
            .into_response();
    }
    let id = Uuid::now_v7().to_string();
    let created_at = Utc::now().to_rfc3339();
    let (id2, objective2, interval2, created_at2) =
        (id.clone(), body.objective, body.interval_seconds, created_at);
    let result = state
        .db
        .run(move |conn| {
            conn.execute(
                "INSERT INTO automations (id, objective, interval_seconds, enabled, created_at) \
                 VALUES (?1, ?2, ?3, 1, ?4)",
                rusqlite::params![id2, objective2, interval2, created_at2],
            )
        })
        .await;
    match result {
        Ok(_) => Json(serde_json::json!({ "id": id })).into_response(),
        Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response(),
    }
}

pub async fn list(State(state): State<Arc<AppState>>) -> impl IntoResponse {
    let rows = state
        .db
        .run(|conn| {
            let mut stmt = conn.prepare(
                "SELECT id, objective, interval_seconds, enabled, last_run_at, created_at \
                 FROM automations ORDER BY created_at DESC",
            )?;
            let rows = stmt
                .query_map([], |r| {
                    Ok(Automation {
                        id: r.get(0)?,
                        objective: r.get(1)?,
                        interval_seconds: r.get(2)?,
                        enabled: r.get::<_, i64>(3)? != 0,
                        last_run_at: r.get(4)?,
                        created_at: r.get(5)?,
                    })
                })?
                .collect::<Result<Vec<_>, _>>()?;
            Ok(rows)
        })
        .await;
    match rows {
        Ok(rows) => Json(rows).into_response(),
        Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response(),
    }
}

pub async fn toggle(State(state): State<Arc<AppState>>, Path(id): Path<String>) -> impl IntoResponse {
    let id2 = id.clone();
    let result = state
        .db
        .run(move |conn| {
            conn.execute(
                "UPDATE automations SET enabled = 1 - enabled WHERE id = ?1",
                [&id2],
            )
        })
        .await;
    match result {
        Ok(1) => StatusCode::NO_CONTENT.into_response(),
        Ok(_) => (StatusCode::NOT_FOUND, "no such automation").into_response(),
        Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response(),
    }
}

pub async fn delete(State(state): State<Arc<AppState>>, Path(id): Path<String>) -> impl IntoResponse {
    let id2 = id.clone();
    let result = state
        .db
        .run(move |conn| conn.execute("DELETE FROM automations WHERE id = ?1", [&id2]))
        .await;
    match result {
        Ok(1) => StatusCode::NO_CONTENT.into_response(),
        Ok(_) => (StatusCode::NOT_FOUND, "no such automation").into_response(),
        Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response(),
    }
}

use std::convert::Infallible;
use std::sync::Arc;
use std::time::Duration;

use axum::extract::{Path, State};
use axum::http::StatusCode;
use axum::response::sse::{Event, KeepAlive, Sse};
use axum::response::IntoResponse;
use axum::Json;
use futures::stream::{self, Stream, StreamExt};
use rusqlite::OptionalExtension;
use serde::{Deserialize, Serialize};

use crate::orchestrate;
use crate::state::AppState;

#[derive(Deserialize)]
pub struct CreateObjective {
    pub objective: String,
    #[serde(default)]
    pub inject_failure: bool,
    #[serde(default)]
    pub require_approval: bool,
    #[serde(default)]
    pub dry_run: bool,
}

#[derive(Serialize)]
pub struct Workspace {
    pub id: String,
    pub objective: String,
    pub status: String,
    pub result: Option<String>,
    pub created_at: String,
}

pub async fn create(
    State(state): State<Arc<AppState>>,
    Json(body): Json<CreateObjective>,
) -> impl IntoResponse {
    if body.objective.trim().is_empty() {
        return (StatusCode::BAD_REQUEST, "objective must not be empty").into_response();
    }
    if state.is_stopped() {
        return (StatusCode::CONFLICT, "Mycel is stopped. Resume it before starting new work.").into_response();
    }
    match orchestrate::submit(&state, body.objective, body.inject_failure, body.require_approval, body.dry_run).await {
        Ok(id) => Json(serde_json::json!({ "id": id })).into_response(),
        Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response(),
    }
}

pub async fn list(State(state): State<Arc<AppState>>) -> impl IntoResponse {
    let rows = state
        .db
        .run(|conn| {
            let mut stmt = conn.prepare(
                "SELECT id, objective, status, result, created_at FROM workspaces ORDER BY created_at DESC",
            )?;
            let rows = stmt
                .query_map([], |r| {
                    Ok((
                        r.get::<_, String>(0)?,
                        r.get::<_, String>(1)?,
                        r.get::<_, String>(2)?,
                        r.get::<_, Option<String>>(3)?,
                        r.get::<_, String>(4)?,
                    ))
                })?
                .collect::<Result<Vec<_>, _>>()?;
            Ok(rows)
        })
        .await;
    match rows {
        Ok(rows) => Json(
            rows.into_iter()
                .map(|(id, objective, status, result, created_at)| Workspace {
                    id,
                    objective,
                    status,
                    result,
                    created_at,
                })
                .collect::<Vec<_>>(),
        )
        .into_response(),
        Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response(),
    }
}

pub async fn get_one(
    State(state): State<Arc<AppState>>,
    Path(id): Path<String>,
) -> impl IntoResponse {
    let lookup_id = id.clone();
    let row = state
        .db
        .run(move |conn| {
            conn.query_row(
                "SELECT id, objective, status, result, created_at FROM workspaces WHERE id = ?1",
                [&lookup_id],
                |r| {
                    Ok((
                        r.get::<_, String>(0)?,
                        r.get::<_, String>(1)?,
                        r.get::<_, String>(2)?,
                        r.get::<_, Option<String>>(3)?,
                        r.get::<_, String>(4)?,
                    ))
                },
            )
            .optional()
        })
        .await;
    match row {
        Ok(Some((id, objective, status, result, created_at))) => {
            Json(Workspace { id, objective, status, result, created_at }).into_response()
        }
        Ok(None) => (StatusCode::NOT_FOUND, "no such workspace").into_response(),
        Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response(),
    }
}

/// Replays every persisted event for this workspace, then streams live ones
/// as they're emitted. A client reconnecting after a drop sees the full
/// history, not just what happened after it reconnected.
pub async fn events(
    State(state): State<Arc<AppState>>,
    Path(id): Path<String>,
) -> Sse<impl Stream<Item = Result<Event, Infallible>>> {
    let lookup_id = id.clone();
    let past = state
        .db
        .run(move |conn| {
            let mut stmt = conn.prepare(
                "SELECT seq, kind, payload FROM events WHERE workspace_id = ?1 ORDER BY seq",
            )?;
            let rows = stmt
                .query_map([&lookup_id], |r| {
                    Ok((
                        r.get::<_, i64>(0)?,
                        r.get::<_, String>(1)?,
                        r.get::<_, String>(2)?,
                    ))
                })?
                .collect::<Result<Vec<_>, _>>()?;
            Ok(rows)
        })
        .await
        .unwrap_or_default();

    let replay = stream::iter(past.into_iter().map(|(seq, kind, payload)| {
        Ok(Event::default()
            .event(kind)
            .id(seq.to_string())
            .data(payload))
    }));

    let rx = state.subscribe(&id).await;
    let live = tokio_stream::wrappers::BroadcastStream::new(rx).filter_map(|r| async move {
        let ev = r.ok()?;
        Some(Ok(Event::default()
            .event(ev.kind)
            .id(ev.seq.to_string())
            .data(ev.payload.to_string())))
    });

    Sse::new(replay.chain(live)).keep_alive(KeepAlive::new().interval(Duration::from_secs(15)))
}

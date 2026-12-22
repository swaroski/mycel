use std::sync::Arc;

use axum::Json;
use axum::extract::{Path, State};
use axum::http::StatusCode;
use axum::response::IntoResponse;
use chrono::Utc;
use serde::{Deserialize, Serialize};

use crate::state::AppState;

#[derive(Deserialize)]
pub struct Decide {
    pub approved: bool,
}

#[derive(Serialize)]
pub struct PendingApproval {
    pub id: String,
    pub workspace_id: String,
    pub objective: String,
    pub action: String,
    pub resource: String,
    pub reason: String,
    pub created_at: String,
    /// The exact command that runs if this is approved.
    pub command: Option<String>,
}

pub async fn list_pending(State(state): State<Arc<AppState>>) -> impl IntoResponse {
    let rows = state
        .db
        .run(|conn| {
            let mut stmt = conn.prepare(
                "SELECT a.id, a.workspace_id, w.objective, a.action, a.resource, a.reason, a.created_at, a.command \
                 FROM approvals a JOIN workspaces w ON w.id = a.workspace_id \
                 WHERE a.status = 'pending' ORDER BY a.created_at",
            )?;
            let rows = stmt
                .query_map([], |r| {
                    Ok(PendingApproval {
                        id: r.get(0)?,
                        workspace_id: r.get(1)?,
                        objective: r.get(2)?,
                        action: r.get(3)?,
                        resource: r.get(4)?,
                        reason: r.get(5)?,
                        created_at: r.get(6)?,
                        command: r.get(7)?,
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

pub async fn decide(
    State(state): State<Arc<AppState>>,
    Path(id): Path<String>,
    Json(body): Json<Decide>,
) -> impl IntoResponse {
    let status = if body.approved { "approved" } else { "rejected" };
    let (status, ts, id2) = (status.to_string(), Utc::now().to_rfc3339(), id.clone());
    let result = state
        .db
        .run(move |conn| {
            conn.execute(
                "UPDATE approvals SET status = ?1, decided_at = ?2 WHERE id = ?3 AND status = 'pending'",
                rusqlite::params![status, ts, id2],
            )
        })
        .await;
    match result {
        Ok(1) => StatusCode::NO_CONTENT.into_response(),
        Ok(_) => (StatusCode::NOT_FOUND, "no pending approval with that id").into_response(),
        Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response(),
    }
}

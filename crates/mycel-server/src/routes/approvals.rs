use std::sync::Arc;

use axum::Json;
use axum::extract::{Path, State};
use axum::http::StatusCode;
use axum::response::IntoResponse;
use chrono::Utc;
use serde::{Deserialize, Serialize};

use crate::state::AppState;

#[derive(Debug, Deserialize)]
pub struct Decide {
    pub approved: bool,
}

#[derive(Debug, Serialize)]
pub struct PendingApproval {
    pub id: String,
    /// The objective it holds up. `None` for a call from an outside AI.
    pub workspace_id: Option<String>,
    pub objective: String,
    /// The key of the outside AI that made the call.
    pub key: Option<String>,
    pub action: String,
    pub resource: String,
    pub reason: String,
    pub created_at: String,
    /// The exact command that runs if this is approved.
    pub command: Option<String>,
    /// The service, the tool and its arguments, when it is a call to a connected one.
    pub call: Option<(String, String, serde_json::Value)>,
}

fn parts(command: Option<&str>) -> Option<(String, String, serde_json::Value)> {
    let (capability, input) = crate::tool::parse_call(command?);
    let (service, tool, arguments) = crate::integrations::parse(input).filter(|_| capability == crate::tool::INTEGRATION_CALL)?;
    Some((service.into(), tool.into(), serde_json::from_str(arguments).ok()?))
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
            let mut rows = stmt
                .query_map([], |r| {
                    let command: Option<String> = r.get(7)?;
                    Ok(PendingApproval {
                        id: r.get(0)?,
                        workspace_id: r.get(1)?,
                        objective: r.get(2)?,
                        key: None,
                        action: r.get(3)?,
                        resource: r.get(4)?,
                        reason: r.get(5)?,
                        created_at: r.get(6)?,
                        call: parts(command.as_deref()),
                        command,
                    })
                })?
                .collect::<Result<Vec<_>, _>>()?;
            rows.extend(crate::access::waiting(conn)?.into_iter().map(|c| {
                let call = parts(Some(&c.command));
                PendingApproval {
                    id: c.id,
                    workspace_id: None,
                    objective: format!("Asked for by {}", c.key),
                    key: Some(c.key),
                    action: crate::tool::INTEGRATION_CALL.into(),
                    resource: call.as_ref().map(|(service, tool, _)| format!("service://{service}/{tool}")).unwrap_or_default(),
                    reason: mycel_core::ReasonCode::ApprovalRequired.code().into(),
                    created_at: c.created_at,
                    call,
                    command: Some(c.command),
                }
            }));
            rows.sort_by(|a, b| a.created_at.cmp(&b.created_at));
            Ok(rows)
        })
        .await;
    match rows {
        Ok(rows) => Json(rows).into_response(),
        Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response(),
    }
}

/// The call behind an approval a person gave, exactly as it was shown.
pub async fn approved_call(state: &AppState, id: String) -> anyhow::Result<Option<String>> {
    use rusqlite::OptionalExtension;
    state.db.run(move |conn| conn.query_row("SELECT command FROM approvals WHERE id = ?1 AND status = 'approved' AND command IS NOT NULL \
             UNION ALL SELECT command FROM calls WHERE id = ?1 AND decided_at IS NOT NULL AND status IN ('approved', 'running', 'done', 'failed', 'unknown')", [id], |r| r.get(0)).optional()).await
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
    if let Some(name) = crate::people::name() {
        let record = mycel_audit::AuditRecord { actor: Some(name), resource: Some(format!("approval://{id}")), detail: Some(if body.approved { "approved" } else { "rejected" }.into()), ..mycel_audit::AuditRecord::new("approval.answered") };
        if let Err(e) = state.audit.append(record) {
            return (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response();
        }
    }
    match result {
        Ok(1) => StatusCode::NO_CONTENT.into_response(),
        // It may be a call from an outside AI instead.
        Ok(_) => match crate::access::settle(&state, &id, body.approved).await {
            Ok(true) => StatusCode::NO_CONTENT.into_response(),
            Ok(false) => (StatusCode::NOT_FOUND, "no pending approval with that id").into_response(),
            Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response(),
        },
        Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response(),
    }
}

//! A small MCP server at `POST /mcp`, so another agent (Claude Code, Codex,
//! Cursor) can hand Mycel an objective and follow it. It sits behind the same
//! access token as the rest of the API and goes through `orchestrate::submit`,
//! so policy, approvals, limits and the stop switch all apply.
// ponytail: plain JSON responses only, no server-sent stream or sessions;
// add them when a tool needs to push progress.

use std::sync::Arc;

use axum::Json;
use axum::extract::State;
use axum::http::StatusCode;
use axum::response::{IntoResponse, Response};
use serde_json::{Value, json};

use crate::orchestrate;
use crate::routes::ops;
use crate::state::AppState;

const VERSIONS: [&str; 3] = ["2025-06-18", "2025-03-26", "2024-11-05"];
const MAX_OBJECTIVE: usize = 4000;

fn tools() -> Value {
    json!([
        {
            "name": "mycel_run_objective",
            "description": "Start an objective in Mycel and return its id. Every tool call waits for the user's approval in the Mycel inbox unless require_approval is false. Set dry_run to see what would run without running it.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "objective": { "type": "string", "description": "The outcome wanted, in plain words." },
                    "dry_run": { "type": "boolean", "default": false },
                    "require_approval": { "type": "boolean", "default": true }
                },
                "required": ["objective"]
            }
        },
        {
            "name": "mycel_objective_status",
            "description": "Status and result of one objective.",
            "inputSchema": { "type": "object", "properties": { "id": { "type": "string" } }, "required": ["id"] }
        },
        {
            "name": "mycel_list_objectives",
            "description": "The 20 most recent objectives with their status.",
            "inputSchema": { "type": "object", "properties": {} }
        },
        {
            "name": "mycel_stop",
            "description": "Stop everything: running objectives fail at their next step and nothing new starts until the user resumes Mycel in the app.",
            "inputSchema": { "type": "object", "properties": {} }
        }
    ])
}

async fn objectives(state: &Arc<AppState>, id: Option<String>) -> anyhow::Result<Vec<Value>> {
    Ok(state
        .db
        .run(move |conn| {
            let mut stmt = conn.prepare(
                "SELECT id, objective, status, result, created_at FROM workspaces \
                 WHERE (?1 IS NULL OR id = ?1) ORDER BY created_at DESC LIMIT 20",
            )?;
            stmt.query_map([id], |r| {
                Ok(json!({
                    "id": r.get::<_, String>(0)?,
                    "objective": r.get::<_, String>(1)?,
                    "status": r.get::<_, String>(2)?,
                    "result": r.get::<_, Option<String>>(3)?,
                    "created_at": r.get::<_, String>(4)?,
                }))
            })?
            .collect::<Result<Vec<_>, _>>()
        })
        .await?)
}

/// Runs one tool. `Err` is a message for the calling agent, not a protocol error.
async fn call(state: &Arc<AppState>, name: &str, args: &Value) -> Result<Value, String> {
    match name {
        "mycel_run_objective" => {
            let objective = args["objective"].as_str().unwrap_or_default().trim();
            if objective.is_empty() || objective.len() > MAX_OBJECTIVE {
                return Err(format!("objective must be between 1 and {MAX_OBJECTIVE} characters"));
            }
            let dry_run = args["dry_run"].as_bool().unwrap_or(false);
            let require_approval = args["require_approval"].as_bool().unwrap_or(true);
            let id = orchestrate::submit(state, objective.into(), false, require_approval, dry_run)
                .await
                .map_err(|e| e.to_string())?;
            Ok(json!({ "id": id, "status": "running" }))
        }
        "mycel_objective_status" => {
            let id = args["id"].as_str().ok_or("id is required")?.to_string();
            let mut rows = objectives(state, Some(id)).await.map_err(|e| e.to_string())?;
            rows.pop().ok_or_else(|| "no objective has that id".to_string())
        }
        "mycel_list_objectives" => Ok(Value::Array(objectives(state, None).await.map_err(|e| e.to_string())?)),
        "mycel_stop" => {
            let res = ops::set_stopped(State(state.clone()), Json(ops::Stop { stopped: true })).await;
            if !res.status().is_success() {
                return Err("could not stop Mycel".into());
            }
            Ok(json!({ "stopped": true }))
        }
        other => Err(format!("unknown tool {other:?}")),
    }
}

pub async fn handle(State(state): State<Arc<AppState>>, Json(msg): Json<Value>) -> Response {
    // A message without an id is a notification and gets no body back.
    let Some(id) = msg.get("id").filter(|v| !v.is_null()).cloned() else {
        return StatusCode::ACCEPTED.into_response();
    };
    let params = &msg["params"];
    let result = match msg["method"].as_str().unwrap_or_default() {
        "initialize" => {
            let asked = params["protocolVersion"].as_str().unwrap_or_default();
            let version = VERSIONS.iter().find(|v| **v == asked).unwrap_or(&VERSIONS[0]);
            Ok(json!({
                "protocolVersion": version,
                "capabilities": { "tools": {} },
                "serverInfo": { "name": "mycel", "version": env!("CARGO_PKG_VERSION") }
            }))
        }
        "ping" => Ok(json!({})),
        "tools/list" => Ok(json!({ "tools": tools() })),
        "tools/call" => {
            let out = call(&state, params["name"].as_str().unwrap_or_default(), &params["arguments"]).await;
            let text = match &out {
                Ok(v) => v.to_string(),
                Err(e) => e.clone(),
            };
            Ok(json!({ "content": [{ "type": "text", "text": text }], "isError": out.is_err() }))
        }
        _ => Err(json!({ "code": -32601, "message": "method not found" })),
    };
    let body = match result {
        Ok(r) => json!({ "jsonrpc": "2.0", "id": id, "result": r }),
        Err(e) => json!({ "jsonrpc": "2.0", "id": id, "error": e }),
    };
    Json(body).into_response()
}

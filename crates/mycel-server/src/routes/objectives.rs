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
    /// The project to file it under, if any.
    #[serde(default)]
    pub project: Option<String>,
    /// A model token limit of its own. The server's limit still holds.
    #[serde(default)]
    pub max_tokens: Option<u64>,
    /// The same in seconds, from start to end.
    #[serde(default)]
    pub max_seconds: Option<u64>,
    /// Files for its agents, each as a name and base64 content.
    #[serde(default)]
    pub attachments: Vec<AttachmentBody>,
    /// One of the server's `MYCEL_MODELS`, in place of its usual model.
    #[serde(default)]
    pub model: Option<String>,
    /// Give it to one agent whole. Otherwise the coordinator may split it.
    #[serde(default)]
    pub one_agent: bool,
    /// The only tools its agents get, by capability. Left out: every tool.
    #[serde(default)]
    pub tools: Option<Vec<String>>,
    /// The name of an installed agent, whose brief its agents follow and whose tools are the most they get.
    #[serde(default)]
    pub agent: Option<String>,
}

#[derive(Deserialize)]
pub struct AttachmentBody {
    pub name: String,
    pub content: String,
}

const MAX_ATTACHMENTS: usize = 5;

/// The files as bytes, or why they are refused.
fn attachments(files: Vec<AttachmentBody>) -> Result<Vec<orchestrate::Attachment>, String> {
    use base64::Engine as _;
    use crate::tool::{MAX_ATTACHMENT_BYTES, plain_file_name};
    if files.len() > MAX_ATTACHMENTS {
        return Err(format!("an objective takes at most {MAX_ATTACHMENTS} files"));
    }
    let mut out: Vec<orchestrate::Attachment> = Vec::new();
    for file in files {
        if !plain_file_name(&file.name) || out.iter().any(|a| a.name == file.name) {
            return Err(format!("{:?} is not a plain file name, or it is attached twice", file.name));
        }
        let content = base64::engine::general_purpose::STANDARD.decode(&file.content).map_err(|_| format!("{} is not base64", file.name))?;
        if content.len() > MAX_ATTACHMENT_BYTES {
            return Err(format!("{} is over {} MB", file.name, MAX_ATTACHMENT_BYTES >> 20));
        }
        out.push(orchestrate::Attachment { name: file.name, content });
    }
    Ok(out)
}

/// A project is its name. Blank means none.
pub(crate) fn project_name(raw: Option<String>) -> Result<Option<String>, &'static str> {
    match raw.as_deref().map(str::trim) {
        None | Some("") => Ok(None),
        // Where a partner organization's objectives are filed, and nothing else.
        Some(name) if name.starts_with(crate::federation::PARTNER_PROJECT) => Err("a project name cannot begin with partner:"),
        Some(name) if name.chars().count() > 60 || name.chars().any(char::is_control) => Err("a project name is at most 60 characters on one line"),
        Some(name) => Ok(Some(name.to_string())),
    }
}

#[derive(Serialize)]
pub struct Workspace {
    pub id: String,
    pub objective: String,
    pub status: String,
    pub result: Option<String>,
    pub created_at: String,
    pub project: Option<String>,
    /// Model tokens it has been reported to use, 0 until it ends.
    pub tokens: i64,
    /// From its start to its latest event.
    pub seconds: i64,
    /// Held by the operator: running, with its agents waiting.
    pub paused: bool,
    /// What its model calls came to by the operator's prices, if there are any.
    pub dollars: Option<f64>,
    /// It ended before it was finished, and can go on from there.
    pub can_continue: bool,
}

/// Token use and run time are read off the objective's own events.
const WORKSPACES: &str = "SELECT w.id, w.objective, w.status, w.result, w.created_at, w.project, \
     COALESCE((SELECT json_extract(e.payload, '$.tokens') FROM events e \
               WHERE e.workspace_id = w.id AND e.kind = 'model.usage' ORDER BY e.seq DESC LIMIT 1), 0), \
     COALESCE((SELECT MAX(0, CAST((julianday(MAX(e.created_at)) - julianday(w.created_at)) * 86400 AS INTEGER)) \
               FROM events e WHERE e.workspace_id = w.id), 0), \
     (SELECT json_extract(e.payload, '$.dollars') FROM events e \
      WHERE e.workspace_id = w.id AND e.kind = 'model.usage' ORDER BY e.seq DESC LIMIT 1), \
     w.status = 'failed' AND w.request IS NOT NULL AND COALESCE(w.project, '') NOT LIKE 'partner:%' \
     FROM workspaces w";

fn workspace(r: &rusqlite::Row<'_>) -> rusqlite::Result<Workspace> {
    Ok(Workspace { id: r.get(0)?, objective: r.get(1)?, status: r.get(2)?, result: r.get(3)?, created_at: r.get(4)?, project: r.get(5)?, tokens: r.get(6)?, seconds: r.get(7)?, paused: false, dollars: r.get(8)?, can_continue: r.get(9)? })
}

/// An installed agent, and the tools left when its own list narrows `asked`.
fn persona(state: &AppState, name: &str, asked: Option<&[String]>) -> Result<(orchestrate::Persona, Option<Vec<String>>), String> {
    let found = state.solvers.as_ref().map(|s| s.packages()).unwrap_or_default().into_iter().find(|p| p["name"] == name && p["kind"] == "agent");
    let found = found.ok_or("no agent with that name is installed")?;
    if let Some(why) = found["missing"].as_str() {
        return Err(why.to_string());
    }
    let own: Vec<String> = found["tools"].as_array().into_iter().flatten().filter_map(|t| t.as_str().map(String::from)).collect();
    let tools = match (own.is_empty(), asked) {
        (true, asked) => asked.map(<[String]>::to_vec),
        (false, None) => Some(own.into_iter().filter(|c| state.tool(c).is_ok()).collect()),
        (false, Some(asked)) => Some(own.into_iter().filter(|c| asked.contains(c)).collect()),
    };
    if tools.as_ref().is_some_and(Vec::is_empty) {
        return Err(format!("none of the tools {name} works with is available for this objective"));
    }
    let text = |key: &str| found[key].as_str().unwrap_or_default().to_string();
    Ok((orchestrate::Persona { name: text("name"), version: text("version"), brief: text("brief") }, tools))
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
    let project = match project_name(body.project) {
        Ok(project) => project,
        Err(why) => return (StatusCode::BAD_REQUEST, why).into_response(),
    };
    let attachments = match attachments(body.attachments) {
        Ok(files) => files,
        Err(why) => return (StatusCode::BAD_REQUEST, why).into_response(),
    };
    if body.max_tokens == Some(0) || body.max_seconds == Some(0) {
        return (StatusCode::BAD_REQUEST, "a limit is at least 1").into_response();
    }
    if body.model.as_ref().is_some_and(|m| !state.models.contains(m)) {
        return (StatusCode::BAD_REQUEST, "this server does not offer that model. MYCEL_MODELS lists the ones it does").into_response();
    }
    let (agent, tools) = match body.agent.as_deref().map(|name| persona(&state, name, body.tools.as_deref())).transpose() {
        Ok(Some((agent, tools))) => (Some(agent), tools),
        Ok(None) => (None, body.tools),
        Err(why) => return (StatusCode::BAD_REQUEST, why).into_response(),
    };
    if let Some(only) = &tools {
        if only.is_empty() || only.iter().any(|c| state.tool(c).is_err()) {
            return (StatusCode::BAD_REQUEST, "name at least one tool, and only tools this server has").into_response();
        }
        if !attachments.is_empty() && !only.iter().any(|c| c == crate::tool::SHELL_EXEC) {
            return (StatusCode::BAD_REQUEST, "agents need the terminal to use attached files").into_response();
        }
    }
    let request = orchestrate::ObjectiveRequest {
        workspace_id: String::new(),
        objective: body.objective,
        inject_failure: body.inject_failure,
        require_approval: body.require_approval,
        dry_run: body.dry_run,
        max_tokens: body.max_tokens,
        max_seconds: body.max_seconds,
        attachments,
        model: body.model,
        one_agent: body.one_agent,
        tools,
        agent,
        bounds: None,
        continued: false,
    };
    match orchestrate::submit_in(&state, project, request).await {
        Ok(id) => Json(serde_json::json!({ "id": id })).into_response(),
        Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response(),
    }
}

pub async fn list(State(state): State<Arc<AppState>>) -> impl IntoResponse {
    let rows = state
        .db
        .run(|conn| conn.prepare(&format!("{WORKSPACES} ORDER BY w.created_at DESC"))?.query_map([], workspace)?.collect::<Result<Vec<_>, _>>())
        .await;
    match rows {
        Ok(mut rows) => {
            rows.iter_mut().for_each(|w| w.paused = state.is_paused(&w.id));
            Json(rows).into_response()
        }
        Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response(),
    }
}

#[derive(Debug, Deserialize)]
pub struct Steer {
    pub text: String,
}

/// Tells a running objective's agents something. They see it at their next
/// step. It grants nothing: every call is still checked as before.
pub async fn steer(State(state): State<Arc<AppState>>, Path(id): Path<String>, Json(body): Json<Steer>) -> axum::response::Response {
    let text = body.text.trim();
    if text.is_empty() || text.chars().count() > 500 {
        return (StatusCode::BAD_REQUEST, "an instruction is 1 to 500 characters").into_response();
    }
    if !state.steer(&id, text.to_string()) {
        return (StatusCode::NOT_FOUND, "that objective is not running").into_response();
    }
    match state.emit(&id, "operator.steered", serde_json::json!({ "text": text })).await {
        Ok(_) => StatusCode::NO_CONTENT.into_response(),
        Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response(),
    }
}

#[derive(Debug, Deserialize)]
pub struct Pause {
    pub paused: bool,
}

/// Holds a running objective, or lets it go. Its agents finish the step
/// they are on and wait before the next one.
pub async fn pause(State(state): State<Arc<AppState>>, Path(id): Path<String>, Json(body): Json<Pause>) -> axum::response::Response {
    let kind = if body.paused { "operator.paused" } else { "operator.resumed" };
    match state.pause(&id, body.paused) {
        None => (StatusCode::NOT_FOUND, "that objective is not running").into_response(),
        Some(false) => StatusCode::NO_CONTENT.into_response(),
        Some(true) => match state.emit(&id, kind, serde_json::json!({})).await {
            Ok(_) => StatusCode::NO_CONTENT.into_response(),
            Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response(),
        },
    }
}

/// Goes on with an objective that was cut off or failed.
pub async fn resume(State(state): State<Arc<AppState>>, Path(id): Path<String>) -> axum::response::Response {
    match crate::orchestrate::resume(&state, &id).await {
        Ok(()) => StatusCode::ACCEPTED.into_response(),
        Err(why) => (StatusCode::CONFLICT, why).into_response(),
    }
}

/// Stops one running objective. It ends as failed at its next step.
pub async fn cancel(State(state): State<Arc<AppState>>, Path(id): Path<String>) -> axum::response::Response {
    match crate::orchestrate::cancel(&state, &id).await {
        Ok(true) => StatusCode::NO_CONTENT.into_response(),
        Ok(false) => (StatusCode::NOT_FOUND, "that objective is not running").into_response(),
        Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response(),
    }
}

pub async fn get_one(State(state): State<Arc<AppState>>, Path(id): Path<String>) -> impl IntoResponse {
    let row = state
        .db
        .run(move |conn| conn.query_row(&format!("{WORKSPACES} WHERE w.id = ?1"), [&id], workspace).optional())
        .await;
    match row {
        Ok(Some(mut workspace)) => {
            workspace.paused = state.is_paused(&workspace.id);
            Json(workspace).into_response()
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

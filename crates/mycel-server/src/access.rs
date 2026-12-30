//! Outside AIs with a key of their own: which connected services each may
//! use, and every call it makes.
//!
//! Such a call takes the same steps as an agent's: a grant for the services
//! of its key, the policy, the operator's rules, and a person where those ask
//! for one. A call that waits for a person is stored, and the stored call is
//! what runs, once.

use std::sync::Arc;
use std::time::Duration;

use chrono::Utc;
use mycel_audit::AuditRecord;
use mycel_core::{Capability, Outcome, ResourcePattern};
use rusqlite::{Connection, OptionalExtension, params};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use uuid::Uuid;

use crate::authz::{Held, WARRANT};
use crate::integrations::{self, RemoteTool};
use crate::orchestrate::{REFUSED, decide};
use crate::runner::plain_name;
use crate::state::{AppState, org};
use crate::tool::{INTEGRATION_CALL, parse_call};

/// What every key starts with, so that one is recognized as such.
pub const PREFIX: &str = "mcl_";
const MAX_WAITING: i64 = 50;
const MAX_CALL_BYTES: usize = 100 << 10;
/// How long an allowed call is waited for before its id is returned instead.
const PATIENCE: Duration = Duration::from_secs(25);
const MAX_TOOL_NAME: usize = 64;

pub(crate) fn hash(text: &str) -> String {
    Sha256::digest(text.as_bytes()).iter().map(|b| format!("{b:02x}")).collect()
}

#[derive(Debug, Clone, Serialize)]
pub struct Key {
    pub id: String,
    pub name: String,
    /// The services it may use. `None` stands for all of them.
    pub services: Option<Vec<String>>,
    pub created_at: String,
    pub revoked_at: Option<String>,
    pub last_used_at: Option<String>,
}

const KEY: &str = "id, name, services, created_at, revoked_at, last_used_at";

fn key_row(r: &rusqlite::Row<'_>) -> rusqlite::Result<Key> {
    // A list that cannot be read allows nothing.
    let services = r.get::<_, Option<String>>(2)?.map(|text| serde_json::from_str(&text).unwrap_or_default());
    Ok(Key { id: r.get(0)?, name: r.get(1)?, services, created_at: r.get(3)?, revoked_at: r.get(4)?, last_used_at: r.get(5)? })
}

impl Key {
    fn covers(&self, service: &str) -> bool {
        self.services.as_ref().is_none_or(|all| all.iter().any(|s| s == service))
    }

    fn agent(&self) -> String {
        format!("ai-{}", self.name)
    }
}

#[derive(Debug, Deserialize)]
pub struct New {
    pub name: String,
    #[serde(default)]
    pub services: Option<Vec<String>>,
}

fn noted(state: &AppState, event: &str, key: &Key) -> anyhow::Result<()> {
    let may = key.services.as_ref().map_or("every connected service".to_string(), |s| s.join(", "));
    state.audit.append(AuditRecord { resource: Some(format!("key://{}", key.id)), detail: Some(format!("{}: {may}", key.name)), ..AuditRecord::new(event) })?;
    Ok(())
}

/// Makes a key. It is returned this once and cannot be read again.
pub async fn create(state: &AppState, new: New) -> Result<(Key, String), String> {
    if !plain_name(&new.name) || new.name.len() > 40 {
        return Err("Name it with lower-case letters, digits and hyphens, 40 at most.".into());
    }
    if let Some(unknown) = new.services.iter().flatten().find(|s| !state.integrations.list().iter().any(|it| it.name == **s)) {
        return Err(format!("No service named {unknown} is connected."));
    }
    if new.services.as_ref().is_some_and(Vec::is_empty) {
        return Err("Choose at least one service.".into());
    }
    // Two random ids hold 244 random bits, far past guessing.
    let secret = format!("{PREFIX}{}{}", Uuid::new_v4().simple(), Uuid::new_v4().simple());
    let key = Key { id: Uuid::now_v7().to_string(), name: new.name, services: new.services, created_at: Utc::now().to_rfc3339(), revoked_at: None, last_used_at: None };
    let (row, hashed) = (key.clone(), hash(&secret));
    let services = row.services.as_ref().map(|s| json!(s).to_string());
    let made = state.db.run(move |conn| conn.execute("INSERT OR IGNORE INTO access_keys (id, name, hash, services, created_at) VALUES (?1, ?2, ?3, ?4, ?5)", params![row.id, row.name, hashed, services, row.created_at])).await.map_err(|e| e.to_string())?;
    if made == 0 {
        // The log knows a key by its name, so a name is never used again.
        return Err(format!("There is or was a key named {}. Choose another name.", key.name));
    }
    noted(state, "admin.key_made", &key).map_err(|e| e.to_string())?;
    Ok((key, secret))
}

pub async fn keys(state: &AppState) -> anyhow::Result<Vec<Key>> {
    state.db.run(|conn| conn.prepare(&format!("SELECT {KEY} FROM access_keys ORDER BY created_at DESC"))?.query_map([], key_row)?.collect()).await
}

/// Ends a key at once. Its calls that have not started do not run.
pub async fn revoke(state: &AppState, id: &str) -> anyhow::Result<bool> {
    let (id, now) = (id.to_string(), Utc::now().to_rfc3339());
    let key = state
        .db
        .run(move |conn| {
            if conn.execute("UPDATE access_keys SET revoked_at = ?2 WHERE id = ?1 AND revoked_at IS NULL", [&id, &now])? == 0 {
                return Ok(None);
            }
            conn.execute("UPDATE calls SET status = 'rejected', output = 'The key was revoked.', finished_at = ?2 WHERE key_id = ?1 AND status IN ('waiting', 'approved')", [&id, &now])?;
            conn.query_row(&format!("SELECT {KEY} FROM access_keys WHERE id = ?1"), [&id], key_row).optional()
        })
        .await?;
    if let Some(key) = &key {
        noted(state, "admin.key_revoked", key)?;
    }
    Ok(key.is_some())
}

/// The key behind a bearer token. Asked on every request, so a revoked one
/// stops working with the next.
pub async fn known(state: &AppState, bearer: &str) -> anyhow::Result<Option<Key>> {
    let (hashed, now) = (hash(bearer), Utc::now().to_rfc3339());
    state
        .db
        .run(move |conn| {
            conn.execute("UPDATE access_keys SET last_used_at = ?2 WHERE hash = ?1 AND revoked_at IS NULL", [&hashed, &now])?;
            conn.query_row(&format!("SELECT {KEY} FROM access_keys WHERE hash = ?1 AND revoked_at IS NULL"), [&hashed], key_row).optional()
        })
        .await
}

/// The name an outside AI sees: `service__tool`, in the characters and the
/// length that they all accept. One that had to be changed ends in a hash, so
/// that no two are the same.
fn shown(service: &str, tool: &str) -> String {
    let full = format!("{service}__{tool}");
    if full.len() <= MAX_TOOL_NAME && !tool.contains('.') {
        return full;
    }
    let end = &hash(&full)[..8];
    let start: String = full.replace('.', "_").chars().take(MAX_TOOL_NAME - 9).collect();
    format!("{start}_{end}")
}

fn offered(state: &AppState, key: &Key) -> Vec<(String, String, RemoteTool)> {
    state.integrations.list().into_iter().filter(|s| key.covers(&s.name)).flat_map(|s| s.tools.into_iter().map(move |t| (shown(&s.name, &t.name), s.name.clone(), t))).collect()
}

pub const RESULT: &str = "mycel_result";
pub const INSTRUCTIONS: &str = "These tools belong to services that an organization has connected. Some calls run at once. Others wait until a person approves them: they return the status waiting and an id. Ask mycel_result for that id later, and do not make the same call again meanwhile. The status unknown means that the call may have been carried out, so check before you repeat it.";

pub fn tools(state: &AppState, key: &Key) -> Value {
    let mut all: Vec<Value> = offered(state, key)
        .into_iter()
        .map(|(name, service, tool)| {
            let schema = tool.schema.filter(|s| s["type"] == "object").unwrap_or_else(|| {
                json!({ "type": "object", "description": format!("Takes: {}. A * marks what is required.", tool.arguments.join(", ")) })
            });
            let reads = tool.http.as_ref().is_some_and(|h| h.method.eq_ignore_ascii_case("GET"));
            json!({ "name": name, "description": format!("{} ({service})", tool.description), "inputSchema": schema, "annotations": { "readOnlyHint": reads, "destructiveHint": !reads } })
        })
        .collect();
    all.push(json!({
        "name": RESULT,
        "description": "The status of a call you made, and what came back once it has run.",
        "inputSchema": { "type": "object", "properties": { "id": { "type": "string" } }, "required": ["id"] },
        "annotations": { "readOnlyHint": true }
    }));
    Value::Array(all)
}

#[derive(Debug, Clone, Serialize)]
pub struct Call {
    pub id: String,
    /// The name of the key that made it.
    pub key: String,
    pub command: String,
    #[serde(skip)]
    shape: String,
    pub status: String,
    pub output: Option<String>,
    pub created_at: String,
    pub finished_at: Option<String>,
}

const CALL: &str = "c.id, k.name, c.command, c.shape, c.status, c.output, c.created_at, c.finished_at FROM calls c JOIN access_keys k ON k.id = c.key_id";

fn call_row(r: &rusqlite::Row<'_>) -> rusqlite::Result<Call> {
    Ok(Call { id: r.get(0)?, key: r.get(1)?, command: r.get(2)?, shape: r.get(3)?, status: r.get(4)?, output: r.get(5)?, created_at: r.get(6)?, finished_at: r.get(7)? })
}

pub fn waiting(conn: &Connection) -> rusqlite::Result<Vec<Call>> {
    conn.prepare(&format!("SELECT {CALL} WHERE c.status = 'waiting' ORDER BY c.created_at"))?.query_map([], call_row)?.collect()
}

/// The latest calls of every key, newest first.
pub async fn calls(state: &AppState) -> anyhow::Result<Vec<Call>> {
    state.db.run(|conn| conn.prepare(&format!("SELECT {CALL} ORDER BY c.created_at DESC, c.id DESC LIMIT 100"))?.query_map([], call_row)?.collect()).await
}

/// What the AI that made the call is told about it.
async fn told(state: &AppState, key: &Key, id: &str) -> Result<Value, String> {
    let (id, key) = (id.to_string(), key.id.clone());
    let found = state.db.run(move |conn| conn.query_row(&format!("SELECT {CALL} WHERE c.id = ?1 AND c.key_id = ?2"), [id, key], call_row).optional()).await.map_err(|e| e.to_string())?;
    let call = found.ok_or("you made no call with that id")?;
    let status = if call.status == "approved" { "running" } else { &call.status };
    let mut out = json!({ "id": call.id, "status": status });
    if let Some(output) = call.output {
        out["output"] = output.into();
    }
    Ok(out)
}

/// One tool call from the AI that holds `key`. `Err` is a message for it.
pub async fn ask(state: &Arc<AppState>, key: &Key, name: &str, arguments: &Value) -> Result<Value, String> {
    if name == RESULT {
        return told(state, key, arguments["id"].as_str().ok_or("id is required")?).await;
    }
    state.ensure_running().map_err(|e| e.to_string())?;
    let (_, service, tool) = offered(state, key).into_iter().find(|(shown, ..)| shown == name).ok_or_else(|| format!("unknown tool {name:?}"))?;
    let arguments = if arguments.is_null() { json!({}) } else { arguments.clone() };
    if !arguments.is_object() {
        return Err("the arguments must be one JSON object".into());
    }
    let command = format!("use {service}.{} | {arguments}", tool.name);
    if command.len() > MAX_CALL_BYTES {
        return Err(format!("a call can hold {} KB at most", MAX_CALL_BYTES >> 10));
    }
    let id = Uuid::now_v7().to_string();
    let (outcome, why, refused) = permit(state, key, &id, &command, None).await.map_err(|e| e.to_string())?;
    let status = match outcome {
        Outcome::Allow => "running",
        Outcome::RequireApproval => "waiting",
        _ => return Err(if refused { REFUSED.trim_start_matches("[error] ").to_string() } else { format!("this call is not allowed: {why}") }),
    };
    let row = (id.clone(), key.id.clone(), command, tool.shape, status, Utc::now().to_rfc3339());
    let saved = state
        .db
        .run(move |conn| {
            if row.4 == "waiting" {
                // Asking again for what already waits is the same request.
                if let Some(same) = conn.query_row("SELECT id FROM calls WHERE key_id = ?1 AND command = ?2 AND status = 'waiting'", [&row.1, &row.2], |r| r.get::<_, String>(0)).optional()? {
                    return Ok(Some((same, false)));
                }
                if conn.query_row("SELECT COUNT(*) FROM calls WHERE key_id = ?1 AND status = 'waiting'", [&row.1], |r| r.get::<_, i64>(0))? >= MAX_WAITING {
                    return Ok(None);
                }
            }
            // The key may have been revoked since the request came in.
            let made = conn.execute("INSERT INTO calls (id, key_id, command, shape, status, created_at) SELECT ?1, ?2, ?3, ?4, ?5, ?6 FROM access_keys WHERE id = ?2 AND revoked_at IS NULL", params![row.0, row.1, row.2, row.3, row.4, row.5])?;
            Ok((made == 1).then_some((row.0, true)))
        })
        .await
        .map_err(|e| e.to_string())?;
    let (id, new) = saved.ok_or_else(|| format!("{MAX_WAITING} calls of this key already wait for a person"))?;
    if status == "waiting" {
        if let (Some(hook), true) = (&state.webhook, new) {
            hook.send("approval.requested", &id, "requested");
        }
        return told(state, key, &id).await;
    }
    // A task of its own: the caller may hang up, and the call still ends properly.
    let (st, run) = (state.clone(), id.clone());
    let _ = tokio::time::timeout(PATIENCE, tokio::spawn(async move { carry_out(&st, &run).await })).await;
    told(state, key, &id).await
}

/// A grant for the services of `key`, made for the call `id`.
fn grant(state: &AppState, key: &Key, id: &str) -> anyhow::Result<Held> {
    let may = match &key.services {
        None => vec![ResourcePattern::parse("service://*")?],
        Some(all) => all.iter().map(|s| ResourcePattern::parse(&format!("service://{s}/*"))).collect::<Result<_, _>>()?,
    };
    state.authority.root(crate::agents::agent_id(&key.agent()), vec![Capability::parse(INTEGRATION_CALL)?], may, id)
}

/// The same check an agent's call gets, on a grant for the key's services.
/// Also says whether a rule of the operator refused it.
async fn permit(state: &AppState, key: &Key, id: &str, command: &str, approval: Option<Uuid>) -> anyhow::Result<(Outcome, String, bool)> {
    let (service, tool, _) = integrations::parse(parse_call(command).1).ok_or_else(|| anyhow::anyhow!("that call cannot be read"))?;
    let me = crate::agents::agent_id(&key.agent());
    let action = Capability::parse(INTEGRATION_CALL)?;
    let resource = ResourcePattern::parse(&format!("service://{service}/{tool}"))?;
    let held = grant(state, key, id)?;
    let (outcome, reason, policy) = decide(state, id, &me, &held, &action, &resource, command, approval).await?;
    Ok((outcome, reason.describe().to_string(), policy.is_some_and(|p| p.starts_with(crate::orchestrate::RULE))))
}

async fn end(state: &AppState, id: &str, from: &'static str, to: &'static str, output: String) -> anyhow::Result<()> {
    let row = (id.to_string(), from, to, output, Utc::now().to_rfc3339());
    state.db.run(move |conn| conn.execute("UPDATE calls SET status = ?3, output = ?4, finished_at = ?5 WHERE id = ?1 AND status = ?2", row)).await?;
    Ok(())
}

/// Makes a call that is marked as running, and saves what came of it.
async fn carry_out(state: &Arc<AppState>, id: &str) {
    let made = async {
        let wanted = id.to_string();
        let (key, call) = state
            .db
            .run(move |conn| {
                let call = conn.query_row(&format!("SELECT {CALL} WHERE c.id = ?1 AND c.status = 'running'"), [wanted], call_row)?;
                Ok((conn.query_row(&format!("SELECT {KEY} FROM access_keys WHERE name = ?1"), [&call.key], key_row)?, call))
            })
            .await?;
        let (service, tool, arguments) = integrations::parse(parse_call(&call.command).1).ok_or_else(|| anyhow::anyhow!("that call cannot be read"))?;
        let (status, output) = match WARRANT.scope(grant(state, &key, id)?, state.integrations.call(service, tool, serde_json::from_str(arguments)?)).await {
            Ok(output) => ("done", output),
            Err(e) if e.lost() => ("unknown", format!("{e}. It may have been carried out. Check before trying again.")),
            Err(e) => ("failed", e.to_string()),
        };
        end(state, id, "running", status, output).await?;
        let record = AuditRecord {
            agent: Some(crate::agents::agent_id(&format!("ai-{}", call.key)).to_string()),
            organization: Some(org().into()),
            action: Some(INTEGRATION_CALL.into()),
            resource: Some(format!("service://{service}/{tool}")),
            protocol: Some("mcp".into()),
            purpose: Some(id.to_string()),
            detail: Some(status.into()),
            ..AuditRecord::new("call.finished")
        };
        state.audit.append(record)?;
        anyhow::Ok(())
    };
    if let Err(e) = made.await {
        tracing::error!(call = %id, error = %e, "a call from an outside AI did not end properly");
    }
}

/// What a person decided about a waiting call. False when none has that id.
/// An approved call runs from here, or after a restart if the server stops first.
pub async fn settle(state: &Arc<AppState>, id: &str, approved: bool) -> anyhow::Result<bool> {
    let row = (id.to_string(), if approved { "approved" } else { "rejected" }, (!approved).then_some("A person turned this call down."), Utc::now().to_rfc3339());
    let settled = state.db.run(move |conn| conn.execute("UPDATE calls SET status = ?2, output = ?3, decided_at = ?4, finished_at = CASE ?2 WHEN 'rejected' THEN ?4 END WHERE id = ?1 AND status = 'waiting'", row)).await? == 1;
    if settled && approved {
        let (state, id) = (state.clone(), id.to_string());
        tokio::spawn(async move { run_approved(&state, &id).await });
    }
    Ok(settled)
}

/// Runs an approved call if everything that allowed it still holds. It is
/// marked as running in one step, so it never runs twice.
async fn run_approved(state: &Arc<AppState>, id: &str) {
    let ready = async {
        let wanted = id.to_string();
        let found = state
            .db
            .run(move |conn| {
                let call = conn.query_row(&format!("SELECT {CALL} WHERE c.id = ?1 AND c.status = 'approved'"), [wanted], call_row).optional()?;
                call.map(|call| Ok((conn.query_row(&format!("SELECT {KEY} FROM access_keys WHERE name = ?1"), [&call.key], key_row)?, call))).transpose()
            })
            .await?;
        let Some((key, call)) = found else { return Ok(false) };
        state.ensure_running()?;
        anyhow::ensure!(key.revoked_at.is_none(), "the key was revoked");
        let now = integrations::parse(parse_call(&call.command).1).and_then(|(service, tool, _)| state.integrations.tool(service, tool));
        anyhow::ensure!(now.is_some_and(|t| t.shape == call.shape), "the service changed this tool after the call was made");
        let (outcome, why, _) = permit(state, &key, id, &call.command, Some(Uuid::parse_str(id)?)).await?;
        anyhow::ensure!(outcome == Outcome::Allow, "{why}");
        let id = id.to_string();
        Ok(state.db.run(move |conn| conn.execute("UPDATE calls SET status = 'running' WHERE id = ?1 AND status = 'approved'", [id])).await? == 1)
    };
    match ready.await {
        Ok(true) => carry_out(state, id).await,
        Ok(false) => {}
        Err(why) => {
            if let Err(e) = end(state, id, "approved", "rejected", format!("It was approved and did not run: {why}.")).await {
                tracing::error!(call = %id, error = %e, "could not save an outside AI's call");
            }
        }
    }
}

/// After a restart: a call that was being made may or may not have reached
/// its service, and one that was approved and not started runs now.
pub async fn recover(state: &Arc<AppState>) -> anyhow::Result<()> {
    let now = Utc::now().to_rfc3339();
    let approved: Vec<String> = state
        .db
        .run(move |conn| {
            conn.execute("UPDATE calls SET status = 'unknown', finished_at = ?1, output = 'The server restarted during this call. It may have been carried out. Check before trying again.' WHERE status = 'running'", [now])?;
            conn.prepare("SELECT id FROM calls WHERE status = 'approved' ORDER BY created_at")?.query_map([], |r| r.get(0))?.collect()
        })
        .await?;
    for id in approved {
        let state = state.clone();
        tokio::spawn(async move { run_approved(&state, &id).await });
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    #[test]
    fn tool_names_fit_every_client_and_never_collide() {
        assert_eq!(super::shown("books", "create_invoice"), "books__create_invoice");
        let (dot, line) = (super::shown("books", "invoice.create"), super::shown("books", "invoice_create"));
        assert!(dot != line && dot.starts_with("books__invoice_create_"));
        let long = super::shown(&"s".repeat(60), &"t".repeat(60));
        assert!(long.len() == 64 && long != super::shown(&"s".repeat(60), &"t".repeat(59)));
    }
}

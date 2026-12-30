//! Read and control endpoints behind the operations screens: system status
//! and fleet limits, learned skills, episodic memory, the capability
//! registry and a cross-workspace event feed.

use std::collections::BTreeMap;
use std::sync::Arc;

use axum::Json;
use axum::extract::{Path, State};
use axum::http::StatusCode;
use axum::response::{IntoResponse, Response};
use mycel_audit::AuditRecord;
use mycel_registry::DiscoveryQuery;
use mycel_swarm::SpawnLedger;
use serde::Deserialize;
use serde_json::{Value, json};

use crate::state::{AppState, org};

fn internal(e: impl std::fmt::Display) -> Response {
    (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response()
}

/// Ledger consumption and limits, audit-chain verification and what is
/// registered. Everything here is read from live state, nothing is assumed.
pub async fn system(State(state): State<Arc<AppState>>) -> Response {
    let ledger = match serde_json::to_value(&*state.spawn_ledger.lock().await) {
        Ok(v) => v,
        Err(e) => return internal(e),
    };
    let capabilities = state.registry.lock().await.discover(&DiscoveryQuery::default()).len();
    let (audit_events, chain_valid) = state.audit_status();
    Json(json!({
        "ledger": ledger,
        "audit": { "events": audit_events, "chain_valid": chain_valid },
        "model_provider": state.provider.name(),
        "models": state.models,
        "capabilities": capabilities,
        "stopped": state.is_stopped(),
    }))
    .into_response()
}

/// What this server trusts, allows, limits and sends out, read from the
/// state it is running with.
pub async fn security(State(state): State<Arc<AppState>>) -> Response {
    let key: serde_json::Value = serde_json::from_str(&state.authority.public_key()).unwrap_or_default();
    Json(json!({
        "organization": org(),
        "signing_key": key["kid"],
        "grant_minutes": crate::authz::GRANT_TTL_SECONDS / 60,
        "policies": state.policy.policies,
        "custom_policy": std::env::var("MYCEL_POLICY").is_ok(),
        "sandbox": match &state.sandbox {
            crate::tool::Sandbox::Bubblewrap => "bubblewrap",
            crate::tool::Sandbox::None => "none",
            crate::tool::Sandbox::Unavailable(_) => "unavailable",
        },
        "max_tokens": state.max_tokens,
        "max_cost": state.max_cost,
        "max_seconds": state.max_seconds,
        "priced": !state.prices.is_empty(),
        "max_steps": crate::orchestrate::MAX_STEPS,
        "mail": state.mail.as_ref().map(|m| json!({ "domain": m.domain(), "outside": m.sends_outside() })),
        "runners": state.runners.machines(),
        "tools": state.tools.iter().map(|t| t.capability()).collect::<Vec<_>>(),
    }))
    .into_response()
}

#[derive(Debug, Deserialize)]
pub struct Limits {
    pub max_concurrent_agents: u32,
    pub max_depth: u32,
}

/// Changes the spawn limits every later objective is held to. Agents already
/// running and cost already spent carry over, so lowering a limit can never
/// free up budget.
pub async fn set_limits(State(state): State<Arc<AppState>>, Json(body): Json<Limits>) -> Response {
    if !(1..=64).contains(&body.max_concurrent_agents) || body.max_depth > 8 {
        return (
            StatusCode::BAD_REQUEST,
            "max_concurrent_agents must be 1 to 64 and max_depth 0 to 8",
        )
            .into_response();
    }
    let mut ledger = state.spawn_ledger.lock().await;
    // The ledger's fields are private to mycel-swarm; its serde form is the
    // supported way to carry consumption over to a ledger with new limits.
    let mut value = match serde_json::to_value(&*ledger) {
        Ok(v) => v,
        Err(e) => return internal(e),
    };
    value["budget"]["max_concurrent_agents"] = json!(body.max_concurrent_agents);
    value["budget"]["max_depth"] = json!(body.max_depth);
    let next: SpawnLedger = match serde_json::from_value(value) {
        Ok(l) => l,
        Err(e) => return internal(e),
    };
    if let Err(e) = state.audit.append(AuditRecord {
        organization: Some(org().into()),
        action: Some("fleet.set_limits".into()),
        detail: Some(format!(
            "max_concurrent_agents={} max_depth={}",
            body.max_concurrent_agents, body.max_depth
        )),
        ..AuditRecord::new("admin.fleet_limits_changed")
    }) {
        return internal(e);
    }
    if let Err(e) = state.persist("ledger", &next).await {
        return internal(e);
    }
    *ledger = next;
    StatusCode::NO_CONTENT.into_response()
}

/// Every agent the workspace has, awake or asleep, with what each one owns.
pub async fn agents(State(state): State<Arc<AppState>>) -> Response {
    match crate::agents::list(&state).await {
        Ok(rows) => Json(rows).into_response(),
        Err(e) => internal(e),
    }
}

/// Retires one agent: it is cut off at once and never woken again.
pub async fn retire_agent(State(state): State<Arc<AppState>>, Path(name): Path<String>) -> Response {
    match crate::agents::retire(&state, &name).await {
        Ok(true) => {}
        Ok(false) => return (StatusCode::NOT_FOUND, "no such working agent").into_response(),
        Err(e) => return internal(e),
    }
    // Its own machine checks grants too, and has to hear of it. The server
    // sends that machine nothing more for this agent either way.
    if let Err(e) = state.runners.retire(&name).await {
        return (StatusCode::BAD_GATEWAY, format!("{name} is retired on this server, but its own machine could not be told: {e}. Its last grant there runs out within {} minutes.", crate::authz::GRANT_TTL_SECONDS / 60)).into_response();
    }
    // The agent is already cut off, so a failed write here is reported but undoes nothing.
    if let Err(e) = state.audit.append(AuditRecord {
        organization: Some(org().into()),
        action: Some("agent.retire".into()),
        detail: Some(name),
        ..AuditRecord::new("admin.agent_retired")
    }) {
        return internal(e);
    }
    StatusCode::NO_CONTENT.into_response()
}

#[derive(Debug, Deserialize)]
pub struct Connect {
    pub url: String,
    /// Left out, the name is made from the address.
    #[serde(default)]
    pub name: Option<String>,
    /// `mcp`, or `openapi` when the address is an OpenAPI document.
    #[serde(default)]
    pub kind: crate::integrations::Kind,
    /// Where an OpenAPI service takes requests, when that is not where its
    /// document is hosted.
    #[serde(default)]
    pub base: Option<String>,
    /// The tools to keep, by name or by the start of a name followed by `*`.
    /// Left out, the first 40 are kept.
    #[serde(default)]
    pub tools: Vec<String>,
}

/// A service name from its address: `mcp.example.com` becomes `mcp-example-com`.
fn name_from(url: &str) -> String {
    let host = reqwest::Url::parse(url.trim()).ok().and_then(|u| u.host_str().map(str::to_ascii_lowercase)).unwrap_or_default();
    let name: String = host.chars().map(|c| if c.is_ascii_alphanumeric() { c } else { '-' }).take(64).collect();
    name.trim_matches('-').to_string()
}

pub(super) fn admin(state: &AppState, event: &'static str, action: &str, detail: String) -> Result<(), Response> {
    let record = AuditRecord { organization: Some(org().into()), action: Some(action.into()), detail: Some(detail), ..AuditRecord::new(event) };
    state.audit.append(record).map(|_| ()).map_err(internal)
}

/// Who this organization is to others, and who it works with.
pub async fn federation(State(state): State<Arc<AppState>>) -> Response {
    let ours = &state.federation;
    Json(json!({ "organization": ours.org(), "public_key": ours.public_key(), "endpoint": "/federation/mcp", "partners": ours.list() })).into_response()
}

#[derive(Debug, Deserialize)]
pub struct AddPartner {
    pub domain: String,
    /// The partner's public key, as the JWK its server shows.
    pub public_key: serde_json::Value,
    /// Where it takes our calls, if it does.
    #[serde(default)]
    pub url: Option<String>,
}

pub async fn add_partner(State(state): State<Arc<AppState>>, Json(body): Json<AddPartner>) -> Response {
    // Pasted as text or sent as an object, it is the same key.
    let key = body.public_key.as_str().map_or_else(|| body.public_key.to_string(), String::from);
    match state.federation.add(&body.domain, &key, body.url.as_deref()).await {
        Ok(partner) => match admin(&state, "admin.partner_added", "federation.add_partner", format!("{} key {}", partner.domain, partner.public_key["kid"])) {
            Ok(()) => Json(partner).into_response(),
            Err(failed) => failed,
        },
        Err(why) => (StatusCode::UNPROCESSABLE_ENTITY, why).into_response(),
    }
}

pub async fn remove_partner(State(state): State<Arc<AppState>>, Path(domain): Path<String>) -> Response {
    match state.federation.remove(&domain).await {
        Ok(true) => match admin(&state, "admin.partner_removed", "federation.remove_partner", domain) {
            Ok(()) => StatusCode::NO_CONTENT.into_response(),
            Err(failed) => failed,
        },
        Ok(false) => (StatusCode::NOT_FOUND, "no such partner").into_response(),
        Err(e) => internal(e),
    }
}

pub async fn integrations(State(state): State<Arc<AppState>>) -> Response {
    // The web app needs the arguments by name, and not whole schemas.
    let mut all = state.integrations.list();
    all.iter_mut().flat_map(|it| &mut it.tools).for_each(|t| t.schema = None);
    Json(all).into_response()
}

/// Connects a service, or asks one already connected for its tools again.
pub async fn connect_integration(State(state): State<Arc<AppState>>, Json(body): Json<Connect>) -> Response {
    let name = body.name.map(|n| n.trim().to_string()).filter(|n| !n.is_empty()).unwrap_or_else(|| name_from(&body.url));
    let only: Vec<String> = body.tools.iter().map(|t| t.trim().to_string()).filter(|t| !t.is_empty()).collect();
    let base = body.base.as_deref().map(str::trim).filter(|b| !b.is_empty());
    match state.integrations.connect_with(&name, &body.url, body.kind, base, &only).await {
        Ok(connected) => match admin(&state, "admin.integration_connected", "integration.connect", format!("{name} at {}", connected.url)) {
            Ok(()) => Json(connected).into_response(),
            Err(failed) => failed,
        },
        Err(e) => (StatusCode::UNPROCESSABLE_ENTITY, e.to_string()).into_response(),
    }
}

pub async fn remove_integration(State(state): State<Arc<AppState>>, Path(name): Path<String>) -> Response {
    match state.integrations.remove(&name).await {
        Ok(true) => match admin(&state, "admin.integration_removed", "integration.remove", name) {
            Ok(()) => StatusCode::NO_CONTENT.into_response(),
            Err(failed) => failed,
        },
        Ok(false) => (StatusCode::NOT_FOUND, "no such service").into_response(),
        Err(e) => internal(e),
    }
}

/// Runs a file request as the operator. An agent on a machine of its own
/// is asked through a grant made for this one request, since that machine
/// does nothing on the server's word alone.
async fn as_operator<T>(state: &AppState, name: &str, request: impl Future<Output = Result<T, crate::tool::ToolError>>) -> Result<T, Response> {
    if !crate::runner::plain_name(name) {
        return Err((StatusCode::NOT_FOUND, "no such agent").into_response());
    }
    let grant = (|| {
        let action = mycel_core::Capability::parse(crate::tool::SHELL_EXEC)?;
        let scope = mycel_core::ResourcePattern::parse(&format!("sandbox://{name}/*"))?;
        state.authority.root(crate::agents::agent_id(name), vec![action], vec![scope], "operator")
    })()
    .map_err(internal)?;
    crate::authz::WARRANT.scope(grant, request).await.map_err(|e| (StatusCode::NOT_FOUND, e.to_string()).into_response())
}

/// What one agent's directory holds.
pub async fn agent_files(State(state): State<Arc<AppState>>, Path(name): Path<String>) -> Response {
    match as_operator(&state, &name, state.shell.files(&name)).await {
        Ok(files) => Json(files).into_response(),
        Err(refused) => refused,
    }
}

/// One file out of an agent's directory. An agent wrote it, so it is
/// always sent as a download and never as a page this site would show.
pub async fn agent_file(State(state): State<Arc<AppState>>, Path((name, path)): Path<(String, String)>) -> Response {
    use axum::http::header::{CONTENT_DISPOSITION, CONTENT_TYPE, X_CONTENT_TYPE_OPTIONS};
    match as_operator(&state, &name, state.shell.file(&name, &path)).await {
        Ok(bytes) => ([(CONTENT_TYPE, "application/octet-stream"), (CONTENT_DISPOSITION, "attachment"), (X_CONTENT_TYPE_OPTIONS, "nosniff")], bytes).into_response(),
        Err(refused) => refused,
    }
}

#[derive(Debug, Deserialize)]
pub struct InboundMail {
    pub from: String,
    pub to: String,
    #[serde(default)]
    pub subject: String,
    #[serde(default)]
    pub text: String,
}

/// Mail arriving for an agent, posted here by whatever receives mail for
/// the agents' domain.
/// It takes one JSON shape behind the server's own token, for whatever
/// receives the mail. Resend's own webhook goes to `resend_mail` instead.
pub async fn inbound_mail(State(state): State<Arc<AppState>>, Json(body): Json<InboundMail>) -> Response {
    let Some(mailbox) = &state.mail else {
        return (StatusCode::NOT_FOUND, "mail is not configured: set MYCEL_MAIL_DOMAIN").into_response();
    };
    let Some((local, domain)) = crate::mail::split_address(&body.from) else {
        return (StatusCode::BAD_REQUEST, "from is not an email address").into_response();
    };
    match mailbox.deliver(&format!("{local}@{domain}"), &body.to, &body.subject, &body.text).await {
        Ok(true) => match crate::changes::open_mail(&state).await {
            Ok(()) => StatusCode::NO_CONTENT.into_response(),
            Err(e) => internal(e),
        },
        Ok(false) => (StatusCode::NOT_FOUND, "no working agent has that address").into_response(),
        Err(e) => internal(e),
    }
}

/// Mail arriving for an agent, as the mail provider's own webhook. It
/// carries no access token: its signature is what lets it in.
pub async fn resend_mail(State(state): State<Arc<AppState>>, headers: axum::http::HeaderMap, raw: axum::body::Bytes) -> Response {
    let Some(mailbox) = &state.mail else {
        return (StatusCode::NOT_FOUND, "mail is not configured: set MYCEL_MAIL_DOMAIN").into_response();
    };
    let header = |name: &str| headers.get(name).and_then(|v| v.to_str().ok()).unwrap_or_default();
    match mailbox.receive(header("svix-id"), header("svix-timestamp"), header("svix-signature"), &raw).await {
        Ok(delivered) => match crate::changes::open_mail(&state).await {
            Ok(()) => Json(json!({ "delivered": delivered })).into_response(),
            Err(e) => internal(e),
        },
        Err(refused) => refused.into_response(),
    }
}

#[derive(Debug, Deserialize)]
pub struct Stop {
    pub stopped: bool,
}

/// The stop switch. Stopping refuses new objectives, holds automations and
/// fails every running objective at its next step; resuming lifts all three.
pub async fn set_stopped(State(state): State<Arc<AppState>>, Json(body): Json<Stop>) -> Response {
    if let Err(e) = state.audit.append(AuditRecord {
        organization: Some(org().into()),
        action: Some(if body.stopped { "workspace.stop" } else { "workspace.resume" }.into()),
        ..AuditRecord::new(if body.stopped { "admin.stopped" } else { "admin.resumed" })
    }) {
        return internal(e);
    }
    // Saved before it takes effect, so a stop is never lost to a restart.
    if let Err(e) = state.persist("stopped", &body.stopped).await {
        return internal(e);
    }
    state.stopped.store(body.stopped, std::sync::atomic::Ordering::SeqCst);
    if let (true, Some(solvers)) = (body.stopped, &state.solvers) {
        solvers.stop_all();
    }
    StatusCode::NO_CONTENT.into_response()
}

/// Every capability advertised in the registry. Being listed here grants
/// nothing: each use is still decided by the policy engine.
pub async fn registry(State(state): State<Arc<AppState>>) -> Response {
    let reg = state.registry.lock().await;
    let entries: Vec<Value> = reg
        .discover(&DiscoveryQuery::default())
        .into_iter()
        .map(|e| {
            json!({
                "id": e.id,
                "provider": e.provider.as_str(),
                "capability": e.capability.as_str(),
                "description": e.description,
                "tags": e.tags,
                "version": e.version,
            })
        })
        .collect();
    Json(entries).into_response()
}

/// Events from the 200 most recent objectives, oldest first, whole runs
/// only. An older objective's events are read from its own page.
pub async fn events(State(state): State<Arc<AppState>>) -> Response {
    let rows = state
        .db
        .run(|conn| {
            let mut stmt = conn.prepare(
                "SELECT workspace_id, seq, kind, payload, created_at FROM events \
                 WHERE workspace_id IN (SELECT id FROM workspaces ORDER BY created_at DESC LIMIT 200) \
                 ORDER BY id",
            )?;
            stmt.query_map([], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, i64>(1)?,
                    r.get::<_, String>(2)?,
                    r.get::<_, String>(3)?,
                    r.get::<_, String>(4)?,
                ))
            })?
            .collect::<Result<Vec<_>, _>>()
        })
        .await;
    match rows {
        Ok(rows) => Json(
            rows.into_iter()
                .map(|(workspace_id, seq, kind, payload, created_at)| {
                    json!({
                        "workspace_id": workspace_id,
                        "seq": seq,
                        "kind": kind,
                        "payload": serde_json::from_str::<Value>(&payload).unwrap_or(Value::Null),
                        "created_at": created_at,
                    })
                })
                .collect::<Vec<_>>(),
        )
        .into_response(),
        Err(e) => internal(e),
    }
}

/// Skills the workspace has promoted. The event log says which were ever
/// learned and how often they were reused; the memory store, which is saved
/// across restarts, says which are usable right now.
pub async fn skills(State(state): State<Arc<AppState>>) -> Response {
    let rows = state
        .db
        .run(|conn| {
            let mut stmt = conn.prepare(
                "SELECT kind, payload, created_at, workspace_id FROM events \
                 WHERE kind IN ('learning.skill_promoted', 'learning.skill_reused') ORDER BY id",
            )?;
            stmt.query_map([], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, String>(1)?,
                    r.get::<_, String>(2)?,
                    r.get::<_, String>(3)?,
                ))
            })?
            .collect::<Result<Vec<_>, _>>()
        })
        .await;
    let rows = match rows {
        Ok(rows) => rows,
        Err(e) => return internal(e),
    };
    let mut seen: BTreeMap<String, Value> = BTreeMap::new();
    for (kind, payload, created_at, workspace_id) in rows {
        let payload: Value = serde_json::from_str(&payload).unwrap_or(Value::Null);
        let Some(name) = payload["name"].as_str() else { continue };
        let entry = seen.entry(name.to_string()).or_insert_with(|| {
            json!({ "name": name, "promoted_at": null, "learned_in": null, "reused": 0, "last_used_at": null })
        });
        if kind == "learning.skill_promoted" {
            entry["promoted_at"] = json!(created_at);
            entry["learned_in"] = json!(workspace_id);
        } else {
            entry["reused"] = json!(entry["reused"].as_u64().unwrap_or(0) + 1);
            entry["last_used_at"] = json!(created_at);
        }
    }
    let memory = state.memory.lock().await;
    let list: Vec<Value> = seen
        .into_iter()
        .map(|(name, mut entry)| {
            let stored = memory.get_skill(&name);
            entry["active"] = json!(stored.is_some());
            entry["version"] = json!(stored.map(|s| s.version));
            entry["steps"] = json!(stored.map(|s| s.steps.clone()));
            entry
        })
        .collect();
    Json(list).into_response()
}

/// Removes a learned skill. Later runs stop applying it and have to recover
/// from the failure again before it can be relearned.
pub async fn forget_skill(State(state): State<Arc<AppState>>, Path(name): Path<String>) -> Response {
    let mut memory = state.memory.lock().await;
    if memory.get_skill(&name).is_none() {
        return (StatusCode::NOT_FOUND, "no such skill in memory").into_response();
    }
    if let Err(e) = state.audit.append(AuditRecord {
        organization: Some(org().into()),
        action: Some("skill.remove".into()),
        detail: Some(name.clone()),
        ..AuditRecord::new("admin.skill_removed")
    }) {
        return internal(e);
    }
    memory.remove_skill(&name);
    if let Err(e) = state.persist("memory", &*memory).await {
        return internal(e);
    }
    StatusCode::NO_CONTENT.into_response()
}

/// Episodic records held in memory, newest objective first.
pub async fn memory(State(state): State<Arc<AppState>>) -> Response {
    let workspaces = state
        .db
        .run(|conn| {
            let mut stmt = conn.prepare("SELECT id, objective FROM workspaces ORDER BY created_at DESC")?;
            stmt.query_map([], |r| Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?)))?
                .collect::<Result<Vec<_>, _>>()
        })
        .await;
    let workspaces = match workspaces {
        Ok(w) => w,
        Err(e) => return internal(e),
    };
    let memory = state.memory.lock().await;
    let list: Vec<Value> = workspaces
        .iter()
        .flat_map(|(id, objective)| {
            memory.episodes_for(id).into_iter().map(move |e| {
                json!({
                    "task_id": e.task_id,
                    "objective": objective,
                    "summary": e.summary,
                    "recorded_at": e.recorded_at,
                })
            })
        })
        .collect();
    Json(list).into_response()
}

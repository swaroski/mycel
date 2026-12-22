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

use crate::state::{AppState, ORG};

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
    // MINIMAL: reads and re-verifies the whole audit chain on every poll, and
    // the chain now grows across restarts. Cache the verified tip once the log
    // reaches tens of thousands of events.
    let audit_events = state.audit.read_all().map(|e| e.len()).unwrap_or(0);
    Json(json!({
        "ledger": ledger,
        "audit": { "events": audit_events, "chain_valid": state.audit.verify().is_ok() },
        "model_provider": state.provider.name(),
        "capabilities": capabilities,
        "stopped": state.is_stopped(),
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
        organization: Some(ORG.into()),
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
    // The agent is already cut off, so a failed write here is reported but undoes nothing.
    if let Err(e) = state.audit.append(AuditRecord {
        organization: Some(ORG.into()),
        action: Some("agent.retire".into()),
        detail: Some(name),
        ..AuditRecord::new("admin.agent_retired")
    }) {
        return internal(e);
    }
    StatusCode::NO_CONTENT.into_response()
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
// MINIMAL: one JSON shape behind the server's own token. Map a provider's
// webhook format, and check its signature, here once a provider is chosen.
pub async fn inbound_mail(State(state): State<Arc<AppState>>, Json(body): Json<InboundMail>) -> Response {
    let Some(mailbox) = &state.mail else {
        return (StatusCode::NOT_FOUND, "mail is not configured: set MYCEL_MAIL_DOMAIN").into_response();
    };
    let Some((local, domain)) = crate::mail::split_address(&body.from) else {
        return (StatusCode::BAD_REQUEST, "from is not an email address").into_response();
    };
    match mailbox.deliver(&format!("{local}@{domain}"), &body.to, &body.subject, &body.text).await {
        Ok(true) => StatusCode::NO_CONTENT.into_response(),
        Ok(false) => (StatusCode::NOT_FOUND, "no working agent has that address").into_response(),
        Err(e) => internal(e),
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
        organization: Some(ORG.into()),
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

/// Events from the most recent objectives, oldest first, whole runs only.
pub async fn events(State(state): State<Arc<AppState>>) -> Response {
    // ponytail: the 200 most recent objectives; paginate when history matters.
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
        organization: Some(ORG.into()),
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

//! Keeps a plan under watch. When new facts arrive, the plan in force is
//! checked against them and the problem is solved again, with as few changes as
//! the solver can manage. A person decides whether the new plan replaces the old.

use std::collections::BTreeSet;
use std::sync::{Arc, OnceLock, Weak};

use async_trait::async_trait;
use base64::Engine as _;
use chrono::Utc;
use rusqlite::OptionalExtension as _;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use uuid::Uuid;

use crate::solvers::{self, Request};
use crate::state::AppState;
use crate::tool::{Tool, ToolError};

pub const WATCH_TELL: &str = "watch.tell";
/// How many events a watch shows.
const SHOWN: usize = 200;

fn hash(token: &str) -> String {
    Sha256::digest(token).iter().map(|b| format!("{b:02x}")).collect()
}

/// A watch on a finished solve, and the token that lets events in. The token
/// is shown once, and only its hash is kept.
pub async fn create(state: &AppState, solve: &str, name: &str) -> Result<Value, String> {
    let found = solvers::get(state, solve.into()).await.map_err(|e| e.to_string())?.ok_or("no solve has that id")?;
    if found["status"] != "solved" {
        return Err("only a solve that passed its checks can be watched".into());
    }
    let (id, token) = (Uuid::now_v7().to_string(), format!("{}{}", Uuid::new_v4().simple(), Uuid::new_v4().simple()));
    let begun = (id.clone(), solve.to_string(), Utc::now().to_rfc3339(), "This plan was put under watch.", numbers(&found["result"]).to_string());
    let row = (id.clone(), name.to_string(), found["solver"].as_str().unwrap_or_default().to_string(), solve.to_string(), hash(&token), Utc::now().to_rfc3339());
    let both = move |conn: &rusqlite::Connection| {
        let tx = conn.unchecked_transaction()?;
        tx.execute("INSERT INTO watches (id, name, solver, plan, latest, token_hash, created_at) VALUES (?1, ?2, ?3, ?4, ?4, ?5, ?6)", row)?;
        tx.execute("INSERT INTO watch_events (watch, solve, at, state, detail, metrics) VALUES (?1, ?2, ?3, 'waiting', ?4, ?5)", begun)?;
        tx.commit()
    };
    state.db.run(both).await.map_err(|e| e.to_string())?;
    crate::problems::watched_solve(state, solve).await;
    Ok(json!({ "path": format!("/hooks/watch/{id}"), "id": id, "token": token }))
}

const COLUMNS: &str = "id, name, solver, plan, latest, running, state, detail, created_at, last_at";

fn row(r: &rusqlite::Row<'_>) -> rusqlite::Result<Value> {
    let mut one = serde_json::Map::new();
    for (i, name) in COLUMNS.split(", ").enumerate() {
        one.insert(name.into(), json!(r.get::<_, Option<String>>(i)?));
    }
    Ok(one.into())
}

pub async fn list(state: &AppState) -> anyhow::Result<Vec<Value>> {
    state.db.run(|conn| conn.prepare(&format!("SELECT {COLUMNS} FROM watches ORDER BY created_at DESC"))?.query_map([], row)?.collect()).await
}

async fn get(state: &AppState, id: &str) -> Result<Value, String> {
    let id = id.to_string();
    let found = state.db.run(move |conn| conn.query_row(&format!("SELECT {COLUMNS} FROM watches WHERE id = ?1"), [id], row).optional()).await;
    found.map_err(|e| e.to_string())?.ok_or_else(|| "no watch has that id".into())
}

pub async fn delete(state: &AppState, id: &str) -> Result<(), String> {
    let id = id.to_string();
    let both = move |conn: &rusqlite::Connection| {
        let tx = conn.unchecked_transaction()?;
        tx.execute("DELETE FROM watch_events WHERE watch = ?1", [&id])?;
        tx.execute("DELETE FROM watches WHERE id = ?1", [&id])?;
        tx.commit()
    };
    state.db.run(both).await.map_err(|e| e.to_string())
}

/// What the latest events did, oldest first, after the numbers the watch began with.
pub async fn history(state: &AppState, id: &str) -> Result<Value, String> {
    let id = get(state, id).await?["id"].as_str().unwrap_or_default().to_string();
    let read = move |conn: &rusqlite::Connection| {
        let row = |r: &rusqlite::Row<'_>| {
            let metrics: String = r.get(4)?;
            Ok(json!({ "solve": r.get::<_, String>(0)?, "at": r.get::<_, String>(1)?, "state": r.get::<_, String>(2)?, "detail": r.get::<_, String>(3)?, "metrics": serde_json::from_str::<Value>(&metrics).unwrap_or_default() }))
        };
        let mut found = conn.prepare("SELECT solve, at, state, detail, metrics FROM watch_events WHERE watch = ?1 ORDER BY id DESC LIMIT ?2")?.query_map((&id, SHOWN as i64), row)?.collect::<rusqlite::Result<Vec<_>>>()?;
        found.reverse();
        Ok(Value::from(found))
    };
    state.db.run(read).await.map_err(|e| e.to_string())
}

fn numbers(result: &Value) -> Value {
    result["metrics"].as_object().into_iter().flatten().filter(|(_, v)| v.is_number()).map(|(k, v)| (k.clone(), v.clone())).collect::<serde_json::Map<_, _>>().into()
}

/// The `tell` tool: an agent passes on what it learned to a watch. That can
/// start a new plan, and never puts one in force.
#[derive(Debug)]
pub struct Tell {
    pub state: Arc<OnceLock<Weak<AppState>>>,
}

/// `<watch id> | {event}` as its two parts.
pub fn parse(call: &str) -> Option<(&str, &str)> {
    let (id, event) = call.split_once('|')?;
    let (id, event) = (id.trim(), event.trim());
    (Uuid::parse_str(id).is_ok() && event.starts_with('{')).then_some((id, event))
}

#[async_trait]
impl Tool for Tell {
    fn capability(&self) -> &'static str {
        WATCH_TELL
    }
    fn description(&self) -> &'static str {
        "news for the plans that are kept under watch"
    }
    fn usage(&self) -> String {
        "`tell <watch id> | {\"add\": {\"<table>\": [{\"<column>\": <value>}]}, \"changes\": [\"<table>.<column> = 5 where <column> = <value>\"], \"tables\": {\"<table>\": \"<the whole new file as text>\"}}` on one line, with only the parts you need, to pass new facts to a watched plan whose id is in your task. Mycel then checks whether the plan still works".into()
    }
    fn providers(&self) -> &'static [&'static str] {
        &["watches"]
    }
    fn scope(&self, _agent: Option<&str>) -> String {
        "watch://*".into()
    }
    fn resource(&self, _agent: &str, input: &str) -> String {
        format!("watch://{}", parse(input).map_or("", |(id, _)| id))
    }
    async fn call(&self, _agent: &str, input: &str) -> Result<String, ToolError> {
        let refuse = |why: String| ToolError::Refused(why);
        let (id, text) = parse(input).ok_or_else(|| refuse("write it as: tell <watch id> | {event as JSON}".into()))?;
        let news: Value = serde_json::from_str(text).map_err(|e| refuse(format!("the event is not valid JSON: {e}")))?;
        let state = self.state.get().and_then(Weak::upgrade).ok_or_else(|| refuse("the server is stopping".into()))?;
        let solve = event(&state, id, news).await.map_err(refuse)?;
        // The agent should hear what its news did, so it waits for the verdict.
        loop {
            let found = solvers::get_short(&state, solve.clone()).await.map_err(|e| refuse(e.to_string()))?.unwrap_or_default();
            if found["status"] != "running" {
                let watch = get(&state, id).await.map_err(refuse)?;
                return Ok(format!("{}: {}", watch["state"].as_str().unwrap_or_default(), watch["detail"].as_str().unwrap_or_default()));
            }
            tokio::time::sleep(std::time::Duration::from_millis(500)).await;
        }
    }
}

/// Puts the newest plan in force. Only the operator's own interface gets here.
/// `seen` is the plan the person looked at, so that one that arrived since is
/// not accepted unread.
pub async fn accept(state: &AppState, id: &str, seen: &str) -> Result<(), String> {
    let watch = get(state, id).await?;
    if watch["latest"] != seen {
        return Err("newer facts have arrived since. Look at the newest plan first".into());
    }
    let plan = solvers::get(state, seen.into()).await.map_err(|e| e.to_string())?.ok_or("that plan was deleted")?;
    if plan["status"] != "solved" {
        return Err("that plan did not pass its checks".into());
    }
    let row = (id.to_string(), seen.to_string());
    let done = state.db.run(move |conn| conn.execute("UPDATE watches SET plan = latest, state = 'holds', detail = 'You put a new plan in force.' WHERE id = ?1 AND latest = ?2", row)).await.map_err(|e| e.to_string())?;
    if done == 1 { Ok(()) } else { Err("newer facts have arrived since. Look at the newest plan first".into()) }
}

/// Whether `token` opens this watch. An unknown watch and a wrong token look the same.
pub async fn opens(state: &AppState, id: &str, token: &str) -> anyhow::Result<bool> {
    let row = (id.to_string(), hash(token));
    // Hashes are compared, so the time this takes says nothing about the token.
    Ok(state.db.run(move |conn| conn.query_row("SELECT 1 FROM watches WHERE id = ?1 AND token_hash = ?2", row, |_| Ok(())).optional()).await?.is_some())
}

/// What a result says in words, to see what a later one says anew.
fn says(result: &Value) -> BTreeSet<String> {
    let lists = [&result["solution"]["findings"], &result["solution"]["rises"], &result["solution"]["flags"]];
    lists.into_iter().filter_map(Value::as_array).flatten().map(|f| f["text"].as_str().map_or_else(|| f.to_string(), String::from)).collect()
}

/// The verdict on an event: `holds`, `broken`, `changed` or `unsolved`, and why.
fn verdict(met: &Value, before: &Value, after: &Value) -> (&'static str, String) {
    let breaks: Vec<&str> = met["breaks"].as_array().into_iter().flatten().filter_map(Value::as_str).collect();
    let solved = after["status"] == "solved";
    let anew = says(after).difference(&says(before)).take(5).cloned().collect::<Vec<_>>();
    match met["holds"].as_bool() {
        Some(false) => ("broken", format!("The plan in force no longer works. {}.{}", breaks.join("; "), if solved { "" } else { " No other plan keeps every limit either." })),
        _ if !solved => ("unsolved", after["summary"].as_str().unwrap_or_default().into()),
        Some(true) => ("holds", "The plan in force still keeps every limit.".into()),
        None if anew.is_empty() => ("holds", "Nothing new was found.".into()),
        None => ("changed", format!("New: {}", anew.join("; "))),
    }
}

/// Takes in new facts and starts to look at them. Returns the id of the solve.
pub async fn event(state: &Arc<AppState>, id: &str, event: Value) -> Result<String, String> {
    state.ensure_running().map_err(|e| e.to_string())?;
    let watch = get(state, id).await?;
    let text = |key: &str| watch[key].as_str().unwrap_or_default().to_string();
    let (plan, latest) = (text("plan"), text("latest"));
    let before = solvers::get(state, plan).await.map_err(|e| e.to_string())?.ok_or("the plan of this watch was deleted")?["result"].take();
    let kept = solvers::request(state, &latest).await?;
    let decode = |f: &Value| Some((f["name"].as_str()?.to_string(), base64::engine::general_purpose::STANDARD.decode(f["content"].as_str()?).ok()?));
    let request = Request { solver: text("solver"), problem: kept["problem"].clone(), files: kept["files"].as_array().into_iter().flatten().filter_map(decode).collect() };

    let solve = Uuid::now_v7().to_string();
    // One event at a time, and the claim is a single write, so two that arrive together cannot both win.
    let row = (id.to_string(), solve.clone(), Utc::now().to_rfc3339());
    let claimed = state.db.run(move |conn| conn.execute("UPDATE watches SET running = ?2, last_at = ?3 WHERE id = ?1 AND NOT EXISTS (SELECT 1 FROM solves WHERE id = watches.running AND status = 'running')", row)).await.map_err(|e| e.to_string())?;
    if claimed == 0 {
        return Err("busy: the last event is still being looked at. Send this one again in a minute".into());
    }
    let (whole, watch_id, shown) = (state.clone(), id.to_string(), solve.clone());
    let solution = before["solution"].clone();
    let work = move |met: Value, after: Value| async move {
        let (verdict, detail) = verdict(&met, &before, &after);
        // Facts that could not be read must not become the ones the next event builds on.
        let row = (watch_id.clone(), shown, verdict, detail.clone(), after["status"] != "needs_input" && after["status"] != "failed");
        let (at, reached) = (Utc::now().to_rfc3339(), numbers(&after).to_string());
        let kept = move |conn: &rusqlite::Connection| {
            let tx = conn.unchecked_transaction()?;
            // Nothing is written for a watch that was deleted meanwhile.
            if tx.execute("UPDATE watches SET state = ?3, detail = ?4, latest = CASE WHEN ?5 THEN ?2 ELSE latest END WHERE id = ?1", (&row.0, &row.1, row.2, &row.3, row.4))? == 1 {
                tx.execute("INSERT INTO watch_events (watch, solve, at, state, detail, metrics) VALUES (?1, ?2, ?3, ?4, ?5, ?6)", (&row.0, &row.1, at, row.2, &row.3, reached))?;
            }
            tx.commit()
        };
        if let Err(e) = whole.db.run(kept).await {
            tracing::error!(error = %e, "a watch could not be updated");
        }
        if let (true, Some(hook)) = (verdict != "holds", &whole.webhook) {
            hook.send("watch.alert", &watch_id, verdict);
        }
        json!({ "id": watch_id, "state": verdict, "detail": detail })
    };
    solvers::react(state, solve, request, event, solution, work).await
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn an_event_is_judged_by_what_it_does_to_the_plan() {
        let result = |status: &str, found: &[&str]| json!({ "status": status, "summary": "no", "solution": { "findings": found.iter().map(|f| json!({ "text": f })).collect::<Vec<_>>() } });
        let judged = |holds: Value, status: &str, found: &[&str]| verdict(&json!({ "holds": holds, "breaks": ["rest: too short"] }), &result("solved", &["old"]), &result(status, found)).0;
        assert_eq!(judged(json!(true), "solved", &["old"]), "holds");
        assert_eq!((judged(json!(false), "solved", &[]), judged(json!(false), "infeasible", &[])), ("broken", "broken"));
        assert_eq!((judged(Value::Null, "solved", &["old"]), judged(Value::Null, "solved", &["old", "new"]), judged(Value::Null, "needs_input", &[])), ("holds", "changed", "unsolved"));
    }
}

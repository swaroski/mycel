//! Agents that outlive an objective. An agent keeps its name, its SPIFFE id
//! and everything the tools scope to that name (its terminal's directory
//! today) from one objective to the next; between objectives it sleeps.

use chrono::Utc;
use mycel_core::AgentId;
use mycel_swarm::AgentState;
use rusqlite::{Connection, OptionalExtension};
use serde::Serialize;

use crate::state::{AppState, org};

#[derive(Debug, Clone)]
pub struct Agent {
    pub name: String,
    pub id: AgentId,
    pub role: &'static str,
}

pub fn agent_id(name: &str) -> AgentId {
    AgentId::parse(&format!("spiffe://{}/agents/{name}", org())).expect("agent names are valid SPIFFE path segments")
}

fn state_name(state: AgentState) -> String {
    format!("{state:?}")
}

/// Moves `name` through `steps` in order. The inner error names a step the
/// lifecycle does not allow; nothing is written past it.
fn transition(conn: &Connection, name: &str, steps: &[AgentState]) -> rusqlite::Result<Result<(), String>> {
    for &next in steps {
        let current: String = conn.query_row("SELECT status FROM agents WHERE name = ?1", [name], |r| r.get(0))?;
        let legal = serde_json::from_value::<AgentState>(current.clone().into())
            .is_ok_and(|from| from.can_transition_to(next));
        if !legal {
            return Ok(Err(format!("agent {name} cannot go from {current} to {next:?}")));
        }
        conn.execute(
            "UPDATE agents SET status = ?2, last_active_at = ?3 WHERE name = ?1",
            rusqlite::params![name, state_name(next), Utc::now().to_rfc3339()],
        )?;
    }
    Ok(Ok(()))
}

/// Wakes a sleeping agent of `role`, or creates one when all are busy.
pub async fn acquire(state: &AppState, role: &'static str) -> anyhow::Result<Agent> {
    let name = state
        .db
        .run(move |conn| {
            // Dropped without a commit on any early return, which rolls back.
            let tx = conn.unchecked_transaction()?;
            let asleep: Option<String> = tx
                .query_row(
                    "SELECT name FROM agents WHERE role = ?1 AND status = ?2 ORDER BY created_at, name LIMIT 1",
                    [role, &state_name(AgentState::Sleeping)],
                    |r| r.get(0),
                )
                .optional()?;
            let (name, steps): (String, &[AgentState]) = match asleep {
                Some(name) => (name, &[AgentState::Running]),
                None => {
                    let count: i64 = tx.query_row("SELECT COUNT(*) FROM agents WHERE role = ?1", [role], |r| r.get(0))?;
                    let name = format!("{role}-{}", count + 1);
                    tx.execute(
                        "INSERT INTO agents (name, role, status, created_at) VALUES (?1, ?2, ?3, ?4)",
                        rusqlite::params![name, role, state_name(AgentState::Created), Utc::now().to_rfc3339()],
                    )?;
                    (name, &[AgentState::Ready, AgentState::Running])
                }
            };
            if let Err(why) = transition(&tx, &name, steps)? {
                return Ok(Err(why));
            }
            tx.execute("UPDATE agents SET runs = runs + 1 WHERE name = ?1", [&name])?;
            tx.commit()?;
            Ok(Ok(name))
        })
        .await?
        .map_err(anyhow::Error::msg)?;
    Ok(Agent { id: agent_id(&name), name, role })
}

/// Puts an agent back to sleep once its part in an objective is over. An
/// agent retired in the meantime stays retired.
pub async fn release(state: &AppState, name: &str) -> anyhow::Result<()> {
    let name = name.to_string();
    state
        .db
        .run(move |conn| {
            let status: String = conn.query_row("SELECT status FROM agents WHERE name = ?1", [&name], |r| r.get(0))?;
            if status == state_name(AgentState::Terminated) {
                return Ok(Ok(()));
            }
            transition(conn, &name, &[AgentState::Sleeping])
        })
        .await?
        .map_err(anyhow::Error::msg)
}

/// Ends an agent for good. Its grants stop verifying at once, so a call it
/// has in flight is refused, and it is never woken again. Its directory is
/// left in place. `Ok(false)` when there is no such working agent.
pub async fn retire(state: &AppState, name: &str) -> anyhow::Result<bool> {
    let known = name.to_string();
    let working = state
        .db
        .run(move |conn| {
            conn.query_row(
                "SELECT 1 FROM agents WHERE name = ?1 AND status != ?2",
                [known, state_name(AgentState::Terminated)],
                |_| Ok(()),
            )
            .optional()
        })
        .await?
        .is_some();
    if !working {
        return Ok(false);
    }
    // Cut off first: from here no call by this agent passes the grant check.
    state.authority.revoke(&agent_id(name));
    let name = name.to_string();
    state
        .db
        .run(move |conn| transition(conn, &name, &[AgentState::Terminated]))
        .await?
        .map_err(anyhow::Error::msg)?;
    Ok(true)
}

/// After a restart nothing is running: agents that were mid-objective when
/// the process stopped go back to sleep. Retired agents are cut off again,
/// since the key that signed their last grants is still the server's key.
pub async fn sleep_all(state: &AppState) -> anyhow::Result<()> {
    let retired: Vec<String> = state
        .db
        .run(|conn| {
            conn.execute(
                "UPDATE agents SET status = ?1 WHERE status = ?2",
                [state_name(AgentState::Sleeping), state_name(AgentState::Running)],
            )?;
            conn.prepare("SELECT name FROM agents WHERE status = ?1")?.query_map([state_name(AgentState::Terminated)], |r| r.get(0))?.collect()
        })
        .await?;
    for name in retired {
        state.authority.revoke(&agent_id(&name));
    }
    Ok(())
}

#[derive(Debug, Serialize)]
pub struct AgentRow {
    pub id: String,
    pub name: String,
    pub role: String,
    pub status: String,
    pub runs: i64,
    pub created_at: String,
    pub last_active_at: Option<String>,
    /// The agent's own address, when mail is configured.
    pub email: Option<String>,
    /// Where the agent's terminal runs, when that is a machine of its own.
    pub machine: Option<String>,
    /// What this agent alone may use.
    pub resources: Vec<String>,
}

pub async fn list(state: &AppState) -> anyhow::Result<Vec<AgentRow>> {
    let mut rows = state
        .db
        .run(|conn| {
            let mut stmt = conn.prepare(
                "SELECT name, role, status, runs, created_at, last_active_at FROM agents ORDER BY created_at, name",
            )?;
            stmt.query_map([], |r| {
                let name: String = r.get(0)?;
                Ok(AgentRow {
                    id: agent_id(&name).to_string(),
                    name,
                    role: r.get(1)?,
                    status: r.get(2)?,
                    runs: r.get(3)?,
                    created_at: r.get(4)?,
                    last_active_at: r.get(5)?,
                    email: None,
                    machine: None,
                    resources: vec![],
                })
            })?
            .collect::<Result<Vec<_>, _>>()
        })
        .await?;
    for row in &mut rows {
        row.email = state.mail.as_ref().map(|m| m.address(&row.name));
        row.machine = state.runners.machine(&row.name).map(str::to_string);
        for scope in state.tools.iter().map(|t| t.scope(Some(&row.name))) {
            // Tools that share a resource (the web reader and the browser) list it once.
            if !row.resources.contains(&scope) {
                row.resources.push(scope);
            }
        }
    }
    Ok(rows)
}

//! The people who share this server, and what each may do.
//!
//! The owner signs in with `MYCEL_TOKEN` and may do everything. Everybody else
//! joins with a link that works once, and has one of four roles. The role is
//! looked up on every request, so a change counts from the next one. A request
//! that no rule here names needs an admin.

use axum::http::Method;
use chrono::{Duration, Utc};
use mycel_audit::AuditRecord;
use rusqlite::{OptionalExtension, params};
use serde::{Deserialize, Serialize};
use uuid::Uuid;

use crate::access::hash;
use crate::state::{AppState, org};

pub const SESSION: &str = "mcs_";
const INVITATION: &str = "mci_";
pub const SESSION_DAYS: i64 = 30;
const INVITATION_DAYS: i64 = 7;
const MAX_PEOPLE: i64 = 500;

/// Each may do what the ones before it may.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Role {
    /// Sees everything and changes nothing.
    Reader,
    /// Runs checks and agents, and works on problems.
    Member,
    /// Also approves: plans, calls and what is proved gone.
    Manager,
    /// Also sets rules, connections, keys and people.
    Admin,
}

impl Role {
    fn name(self) -> &'static str {
        match self {
            Role::Reader => "reader",
            Role::Member => "member",
            Role::Manager => "manager",
            Role::Admin => "admin",
        }
    }

    fn read(name: &str) -> Role {
        // The table takes no other word. If one is there anyway, it gives the least.
        [Role::Member, Role::Manager, Role::Admin].into_iter().find(|r| r.name() == name).unwrap_or(Role::Reader)
    }
}

#[derive(Debug, Clone, Serialize)]
pub struct Person {
    pub id: String,
    pub name: String,
    pub role: Role,
    pub created_at: String,
    /// When they first signed in.
    pub joined_at: Option<String>,
    pub seen_at: Option<String>,
    pub removed_at: Option<String>,
}

const PERSON: &str = "p.id, p.name, p.role, p.created_at, p.joined_at, p.seen_at, p.removed_at";

fn row(r: &rusqlite::Row<'_>) -> rusqlite::Result<Person> {
    Ok(Person { id: r.get(0)?, name: r.get(1)?, role: Role::read(&r.get::<_, String>(2)?), created_at: r.get(3)?, joined_at: r.get(4)?, seen_at: r.get(5)?, removed_at: r.get(6)? })
}

/* ───────────────────────── Who is asking ───────────────────────── */

tokio::task_local! {
    /// The person behind the request that is being answered. Not set for the owner.
    static ASKING: Person;
}

/// Answers a request as this person.
pub async fn as_person<F: Future>(person: Person, answer: F) -> F::Output {
    ASKING.scope(person, answer).await
}

/// The name of the person who is asking, or `None` for the owner and for work that nobody waits for.
pub fn name() -> Option<String> {
    ASKING.try_with(|p| p.name.clone()).ok()
}

/// Whether whoever asks may do what needs this role.
pub fn may(needed: Role) -> bool {
    ASKING.try_with(|p| p.role >= needed).unwrap_or(true)
}

/// The role a request needs, from its method and its path as it was sent.
pub fn needed(method: &Method, path: &str) -> Role {
    let parts: Vec<&str> = path.trim_matches('/').split('/').collect();
    let ["api", area, rest @ ..] = parts.as_slice() else { return Role::Admin };
    if matches!(*method, Method::GET | Method::HEAD) {
        return if *area == "people" { Role::Admin } else { Role::Reader };
    }
    match (*area, rest) {
        ("watches", [_, "accept"]) => Role::Manager,
        ("objectives" | "solves" | "discover" | "problems" | "knowledge" | "watches", _) | ("agents", ["review"]) => Role::Member,
        ("approvals" | "automations" | "changes" | "corrections" | "policies", _) => Role::Manager,
        _ => Role::Admin,
    }
}

/* ───────────────────────── Keeping them ───────────────────────── */

fn secret(kind: &str) -> String {
    // Two random ids hold 244 random bits, far past guessing.
    format!("{kind}{}{}", Uuid::new_v4().simple(), Uuid::new_v4().simple())
}

fn noted(state: &AppState, event: &str, name: &str, detail: String) -> Result<(), String> {
    let record = AuditRecord { organization: Some(org().into()), actor: self::name(), resource: Some(format!("person://{name}")), detail: Some(detail), ..AuditRecord::new(event) };
    state.audit.append(record).map(|_| ()).map_err(|e| e.to_string())
}

#[derive(Debug, Deserialize)]
pub struct New {
    pub name: String,
    pub role: Role,
}

/// Names that the log uses for somebody else.
fn taken(name: &str) -> bool {
    let lower = name.to_lowercase();
    ["you", "owner", "the owner", "operator", "an outside agent", "mycel"].contains(&lower.as_str()) || ["worker-", "coordinator-", "verifier-", "ai-"].iter().any(|start| lower.starts_with(start))
}

/// Adds a person. Returns them with the code of their link, which cannot be read again.
pub async fn add(state: &AppState, new: New) -> Result<(Person, String), String> {
    let name = new.name.split_whitespace().collect::<Vec<_>>().join(" ");
    if !(2..=60).contains(&name.chars().count()) || name.chars().any(char::is_control) {
        return Err("A name has 2 to 60 characters.".into());
    }
    if taken(&name) {
        return Err(format!("{name} stands for somebody else in the log. Choose another name."));
    }
    let now = Utc::now();
    let person = Person { id: Uuid::now_v7().to_string(), name, role: new.role, created_at: now.to_rfc3339(), joined_at: None, seen_at: None, removed_at: None };
    let (p, code) = (person.clone(), secret(INVITATION));
    let (hashed, until) = (hash(&code), (now + Duration::days(INVITATION_DAYS)).to_rfc3339());
    let made = state
        .db
        .run(move |conn| {
            let tx = conn.unchecked_transaction()?;
            let count: i64 = tx.query_row("SELECT count(*) FROM people WHERE removed_at IS NULL", [], |r| r.get(0))?;
            if count >= MAX_PEOPLE || tx.execute("INSERT OR IGNORE INTO people (id, name, role, created_at) VALUES (?1, ?2, ?3, ?4)", params![p.id, p.name, p.role.name(), p.created_at])? == 0 {
                return Ok(false);
            }
            tx.execute("INSERT INTO people_secrets (hash, person, kind, expires_at) VALUES (?1, ?2, 'invitation', ?3)", params![hashed, p.id, until])?;
            tx.commit()?;
            Ok(true)
        })
        .await
        .map_err(|e| e.to_string())?;
    if !made {
        return Err(format!("There is or was somebody called {} here, or there are {MAX_PEOPLE} people already.", person.name));
    }
    noted(state, "person.added", &person.name, person.role.name().into())?;
    Ok((person, code))
}

pub async fn all(state: &AppState) -> anyhow::Result<Vec<Person>> {
    state.db.run(|conn| conn.prepare(&format!("SELECT {PERSON} FROM people p ORDER BY p.removed_at IS NOT NULL, p.name"))?.query_map([], row)?.collect()).await
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "snake_case", deny_unknown_fields)]
pub enum Change {
    Role(Role),
    /// A new link, for another browser or after the first one ran out. An unused one stops working.
    Invite,
    /// Ends their access at once.
    Remove,
}

/// Changes a person. Gives the code of a new link when one was asked for.
pub async fn change(state: &AppState, id: &str, change: Change) -> Result<Option<String>, String> {
    let (id, now) = (id.to_string(), Utc::now());
    let code = matches!(change, Change::Invite).then(|| secret(INVITATION));
    let (said, hashed) = (format!("{change:?}").to_lowercase(), code.as_deref().map(hash));
    let found = state
        .db
        .run(move |conn| {
            let tx = conn.unchecked_transaction()?;
            let Some(person) = tx.query_row(&format!("SELECT {PERSON} FROM people p WHERE p.id = ?1 AND p.removed_at IS NULL"), [&id], row).optional()? else { return Ok(None) };
            match change {
                Change::Role(role) => tx.execute("UPDATE people SET role = ?2 WHERE id = ?1", params![id, role.name()])?,
                Change::Invite => {
                    tx.execute("DELETE FROM people_secrets WHERE person = ?1 AND kind = 'invitation'", [&id])?;
                    tx.execute("INSERT INTO people_secrets (hash, person, kind, expires_at) VALUES (?1, ?2, 'invitation', ?3)", params![hashed, id, (now + Duration::days(INVITATION_DAYS)).to_rfc3339()])?
                }
                Change::Remove => {
                    tx.execute("DELETE FROM people_secrets WHERE person = ?1", [&id])?;
                    tx.execute("UPDATE people SET removed_at = ?2 WHERE id = ?1", params![id, now.to_rfc3339()])?
                }
            };
            tx.commit()?;
            Ok(Some(person))
        })
        .await
        .map_err(|e| e.to_string())?;
    let Some(person) = found else { return Err("nobody here has that id".into()) };
    noted(state, "person.changed", &person.name, said)?;
    Ok(code)
}

/* ───────────────────────── Signing in ───────────────────────── */

/// Trades the code of a link for a session. A code works once.
pub async fn join(state: &AppState, code: &str) -> anyhow::Result<Option<(Person, String)>> {
    if !code.starts_with(INVITATION) {
        return Ok(None);
    }
    let (session, now) = (secret(SESSION), Utc::now());
    let (code, hashed, until, now) = (hash(code), hash(&session), (now + Duration::days(SESSION_DAYS)).to_rfc3339(), now.to_rfc3339());
    let person = state
        .db
        .run(move |conn| {
            let tx = conn.unchecked_transaction()?;
            tx.execute("DELETE FROM people_secrets WHERE expires_at <= ?1", [&now])?;
            let Some(person) = tx.query_row(&format!("SELECT {PERSON} FROM people_secrets s JOIN people p ON p.id = s.person WHERE s.hash = ?1 AND s.kind = 'invitation' AND p.removed_at IS NULL"), [&code], row).optional()? else {
                tx.commit()?;
                return Ok(None);
            };
            tx.execute("DELETE FROM people_secrets WHERE hash = ?1", [&code])?;
            tx.execute("INSERT INTO people_secrets (hash, person, kind, expires_at) VALUES (?1, ?2, 'session', ?3)", params![hashed, person.id, until])?;
            tx.execute("UPDATE people SET joined_at = coalesce(joined_at, ?2), seen_at = ?2 WHERE id = ?1", [&person.id, &now])?;
            tx.commit()?;
            Ok(Some(person))
        })
        .await?;
    if let Some(p) = &person {
        noted(state, "person.joined", &p.name, "signed in with a link".into()).map_err(anyhow::Error::msg)?;
    }
    Ok(person.map(|p| (p, session)))
}

/// The person behind a session. `stay` keeps it going for another month.
pub async fn known(state: &AppState, session: &str, stay: bool) -> anyhow::Result<Option<Person>> {
    let (hashed, now) = (hash(session), Utc::now());
    state
        .db
        .run(move |conn| {
            let found = conn.query_row(&format!("SELECT {PERSON} FROM people_secrets s JOIN people p ON p.id = s.person WHERE s.hash = ?1 AND s.kind = 'session' AND s.expires_at > ?2 AND p.removed_at IS NULL"), [&hashed, &now.to_rfc3339()], row).optional()?;
            if let (true, Some(person)) = (stay, &found) {
                conn.execute("UPDATE people_secrets SET expires_at = ?2 WHERE hash = ?1", [&hashed, &(now + Duration::days(SESSION_DAYS)).to_rfc3339()])?;
                conn.execute("UPDATE people SET seen_at = ?2 WHERE id = ?1", [&person.id, &now.to_rfc3339()])?;
            }
            Ok(found)
        })
        .await
}

pub async fn leave(state: &AppState, session: &str) -> anyhow::Result<()> {
    let hashed = hash(session);
    state.db.run(move |conn| conn.execute("DELETE FROM people_secrets WHERE hash = ?1 AND kind = 'session'", [hashed])).await.map(|_| ())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn what_no_rule_names_needs_an_admin() {
        let (get, post, put, delete) = (Method::GET, Method::POST, Method::PUT, Method::DELETE);
        for (method, path, role) in [
            (&get, "/api/problems", Role::Reader),
            (&get, "/api/people", Role::Admin),
            (&post, "/api/solves", Role::Member),
            (&post, "/api/problems/1/carry-out", Role::Member),
            (&post, "/api/watches", Role::Member),
            (&post, "/api/watches/1/accept", Role::Manager),
            (&post, "/api/approvals/1/decide", Role::Manager),
            (&post, "/api/rules", Role::Admin),
            (&put, "/api/autonomy", Role::Admin),
            (&put, "/api/solvers/mine", Role::Admin),
            (&post, "/api/challenges/1/evolve", Role::Admin),
            (&post, "/api/agents/worker-1/retire", Role::Admin),
            (&delete, "/api/keys/1", Role::Admin),
            (&put, "/api/system/stopped", Role::Admin),
            (&post, "/mcp", Role::Admin),
            (&get, "/mcp", Role::Admin),
            (&post, "/api/something-new", Role::Admin),
            (&post, "/api//solves", Role::Admin),
            (&post, "/API/solves", Role::Admin),
        ] {
            assert_eq!(needed(method, path), role, "{method} {path}");
        }
        assert!(Role::Reader < Role::Member && Role::Member < Role::Manager && Role::Manager < Role::Admin);
    }
}

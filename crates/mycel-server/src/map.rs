//! A map of the business, read from the files of checked answers: suppliers,
//! invoices, products, machines, and what connects them. Each connection says
//! in which file and line it was read, and when it was seen first and last.
//! Problems are laid over it, so that it shows what is behind them.

use std::collections::{BTreeSet, HashMap};

use rusqlite::{Connection, OptionalExtension as _, params};
use serde::Deserialize;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

use crate::problems::{self, Entity, Problem};
use crate::state::AppState;

/// How many connections the page of one thing shows.
const SHOWN: usize = 300;
const LEGAL: [&str; 17] = ["ltd", "limited", "inc", "incorporated", "llc", "llp", "gmbh", "ag", "plc", "corp", "corporation", "co", "bv", "sa", "sarl", "srl", "oy"];

/// `Related` in `mycel/core.py`.
#[derive(Debug, Clone, Deserialize)]
pub(crate) struct Related {
    subject: Entity,
    relation: String,
    object: Entity,
    table: String,
    line: u64,
}

/// A name without case, signs and legal form.
// MINIMAL: two spellings that differ in more than that stay two things. Let a
// person join them if files turn out to need it.
pub(crate) fn key(name: &str) -> String {
    let lower = name.to_lowercase();
    let mut words: Vec<&str> = lower.split(|c: char| !c.is_alphanumeric()).filter(|w| !w.is_empty()).collect();
    while words.len() > 1 && words.last().is_some_and(|w| LEGAL.contains(w)) {
        words.pop();
    }
    words.concat()
}

fn thing_id(e: &Entity) -> String {
    Sha256::digest(json!([e.kind, key(&e.name)]).to_string()).iter().take(16).map(|b| format!("{b:02x}")).collect()
}

/// Adds what one run read. An older run only moves the first time back.
pub(crate) fn take_in(conn: &Connection, solve: &str, at: &str, all: &[Related]) -> rusqlite::Result<()> {
    let tx = conn.unchecked_transaction()?;
    {
        let mut thing = tx.prepare("INSERT INTO things (id, type, name_key, name, first_seen, last_seen) VALUES (?1, ?2, ?3, ?4, ?5, ?5) ON CONFLICT (id) DO UPDATE SET first_seen = min(first_seen, ?5), last_seen = max(last_seen, ?5)")?;
        let mut relation = tx.prepare(
            "INSERT INTO relations (from_id, relation, to_id, first_seen, last_seen, solve, place) VALUES (?1, ?2, ?3, ?4, ?4, ?5, ?6) \
             ON CONFLICT (from_id, relation, to_id) DO UPDATE SET first_seen = min(first_seen, ?4), solve = CASE WHEN ?4 >= last_seen THEN ?5 ELSE solve END, place = CASE WHEN ?4 >= last_seen THEN ?6 ELSE place END, last_seen = max(last_seen, ?4)",
        )?;
        for r in all.iter().filter(|r| !key(&r.subject.name).is_empty() && !key(&r.object.name).is_empty()) {
            for e in [&r.subject, &r.object] {
                thing.execute(params![thing_id(e), e.kind, key(&e.name), e.name, at])?;
            }
            relation.execute(params![thing_id(&r.subject), r.relation, thing_id(&r.object), at, solve, format!("{}, line {}", r.table, r.line)])?;
        }
    }
    tx.commit()
}

struct Thing {
    id: String,
    kind: String,
    key: String,
    name: String,
    first: String,
    last: String,
}

fn thing(r: &rusqlite::Row<'_>) -> rusqlite::Result<Thing> {
    Ok(Thing { id: r.get(0)?, kind: r.get(1)?, key: r.get(2)?, name: r.get(3)?, first: r.get(4)?, last: r.get(5)? })
}

type Edge = (String, String, String);

/// Open problems by the name of each thing they are about.
fn by_name(all: &[Problem]) -> HashMap<String, Vec<usize>> {
    let mut out: HashMap<String, Vec<usize>> = HashMap::new();
    for (i, p) in all.iter().enumerate().filter(|(_, p)| !p.state.closed()) {
        for k in p.entities.iter().map(|e| key(&e.name)).collect::<BTreeSet<_>>() {
            out.entry(k).or_default().push(i);
        }
    }
    out
}

/// The problems of a thing and of what it is connected to directly.
fn touching<'a>(at: &Thing, near: &[&Thing], names: &HashMap<String, Vec<usize>>, all: &'a [Problem]) -> Vec<&'a Problem> {
    let found: BTreeSet<usize> = std::iter::once(at).chain(near.iter().copied()).filter_map(|t| names.get(&t.key)).flatten().copied().collect();
    found.into_iter().map(|i| &all[i]).collect()
}

/// Everything on the map in short. With `at`, as it was known at that time.
pub async fn list(state: &AppState, at: Option<String>) -> anyhow::Result<Value> {
    let all = problems::all(state).await?;
    let (things, edges): (Vec<Thing>, Vec<Edge>) = state
        .db
        .run(move |conn| {
            let things = conn.prepare("SELECT id, type, name_key, name, first_seen, last_seen FROM things WHERE ?1 IS NULL OR first_seen <= ?1")?.query_map([&at], thing)?.collect::<Result<_, _>>()?;
            let edges = conn.prepare("SELECT from_id, relation, to_id FROM relations WHERE ?1 IS NULL OR first_seen <= ?1")?.query_map([&at], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)))?.collect::<Result<_, _>>()?;
            Ok((things, edges))
        })
        .await?;
    let places: HashMap<&str, usize> = things.iter().enumerate().map(|(i, t)| (t.id.as_str(), i)).collect();
    let mut near: Vec<BTreeSet<usize>> = vec![BTreeSet::new(); things.len()];
    for (a, _, b) in &edges {
        if let (Some(&a), Some(&b)) = (places.get(a.as_str()), places.get(b.as_str())) {
            near[a].insert(b);
            near[b].insert(a);
        }
    }
    let names = by_name(&all);
    let rows: Vec<Value> = things
        .iter()
        .zip(&near)
        .map(|(t, near)| {
            let found = touching(t, &near.iter().map(|&i| &things[i]).collect::<Vec<_>>(), &names, &all);
            json!({ "id": t.id, "type": t.kind, "name": t.name, "first_seen": t.first, "last_seen": t.last, "connections": near.len(), "problems": found.len(), "at_stake": problems::exposure(found.into_iter()) })
        })
        .collect();
    // Problems of more than one department that meet in one thing. A larger group
    // stands for the smaller ones inside it.
    let mut cases: Vec<(f64, &Thing, BTreeSet<&str>, BTreeSet<&str>)> = things
        .iter()
        .zip(&near)
        .filter_map(|(t, near)| {
            let found: Vec<&Problem> = touching(t, &near.iter().map(|&i| &things[i]).collect::<Vec<_>>(), &names, &all).into_iter().filter(|p| p.parent.is_none()).collect();
            let departments: BTreeSet<&str> = found.iter().map(|p| p.department.as_str()).collect();
            (departments.len() > 1).then(|| (problems::exposure(found.iter().copied()), t, found.iter().map(|p| p.id.as_str()).collect(), departments))
        })
        .collect();
    // Of two things with the same problems, the one most of them name is meant.
    let named = |t: &Thing| names.get(&t.key).map_or(0, Vec::len);
    cases.sort_by(|a, b| b.2.len().cmp(&a.2.len()).then(named(b.1).cmp(&named(a.1))).then(b.0.total_cmp(&a.0)).then(a.1.id.cmp(&b.1.id)));
    let mut kept: Vec<&(f64, &Thing, BTreeSet<&str>, BTreeSet<&str>)> = Vec::new();
    for case in &cases {
        if !kept.iter().any(|k| case.2.is_subset(&k.2)) {
            kept.push(case);
        }
    }
    let cases: Vec<Value> = kept.into_iter().map(|(at_stake, t, found, departments)| json!({ "thing": t.id, "name": t.name, "type": t.kind, "at_stake": at_stake, "departments": departments, "problems": found })).collect();
    Ok(json!({ "things": rows, "relations": edges.len(), "cases": cases }))
}

/// One thing with what it is connected to, where that was read, and the open
/// problems of all of them.
pub async fn one(state: &AppState, id: &str) -> anyhow::Result<Option<Value>> {
    let all = problems::all(state).await?;
    let id = id.to_string();
    let found = state
        .db
        .run(move |conn| {
            let columns = "id, type, name_key, name, first_seen, last_seen";
            let Some(at) = conn.query_row(&format!("SELECT {columns} FROM things WHERE id = ?1"), [&id], thing).optional()? else { return Ok(None) };
            let sql = "SELECT t.id, t.type, t.name_key, t.name, t.first_seen, t.last_seen, r.relation, r.from_id = ?1, r.first_seen, r.last_seen, r.solve, r.place FROM relations r JOIN things t ON t.id = CASE WHEN r.from_id = ?1 THEN r.to_id ELSE r.from_id END WHERE r.from_id = ?1 OR r.to_id = ?1 ORDER BY r.last_seen DESC, t.name";
            let near = conn
                .prepare(sql)?
                .query_map([&id], |r| Ok((thing(r)?, json!({ "relation": r.get::<_, String>(6)?, "outward": r.get::<_, bool>(7)?, "first_seen": r.get::<_, String>(8)?, "last_seen": r.get::<_, String>(9)?, "solve": r.get::<_, String>(10)?, "place": r.get::<_, String>(11)? }))))?
                .collect::<Result<Vec<_>, _>>()?;
            Ok(Some((at, near)))
        })
        .await?;
    Ok(found.map(|(at, near)| {
        let names = by_name(&all);
        let here = touching(&at, &near.iter().map(|(t, _)| t).collect::<Vec<_>>(), &names, &all);
        let count = near.len();
        let links: Vec<Value> = near
            .into_iter()
            .take(SHOWN)
            .map(|(t, mut link)| {
                (link["id"], link["type"], link["name"], link["problems"]) = (json!(t.id), json!(t.kind), json!(t.name), json!(names.get(&t.key).map_or(0, Vec::len)));
                link
            })
            .collect();
        json!({ "id": at.id, "type": at.kind, "name": at.name, "first_seen": at.first, "last_seen": at.last, "links": links, "link_count": count, "at_stake": problems::exposure(here.iter().copied()), "problems": here.into_iter().map(problems::short).collect::<Vec<_>>() })
    }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn one_supplier_has_many_spellings_and_keeps_its_history() {
        assert!(["ACME LTD", "Acme Ltd.", "acme", "Acme Co. Ltd"].iter().all(|n| key(n) == "acme"));
        assert!(key("Co") == "co" && key("Acme Tools") != key("Acme") && key("INV-0101") == "inv0101" && key("--").is_empty());
        let conn = Connection::open_in_memory().unwrap();
        conn.execute_batch(include_str!("../migrations/0021_business_map.sql")).unwrap();
        let row = |vendor: &str, line: u64| -> Related { serde_json::from_value(json!({ "subject": { "type": "invoice", "name": "A1" }, "relation": "BILLED_BY", "object": { "type": "supplier", "name": vendor }, "table": "invoices", "line": line })).unwrap() };
        take_in(&conn, "b", "2027-01-02", &[row("Acme Ltd", 2)]).unwrap();
        take_in(&conn, "c", "2027-01-03", &[row("ACME LTD", 7), row("--", 8)]).unwrap();
        // One that comes in late moves the beginning only.
        take_in(&conn, "a", "2027-01-01", &[row("acme", 9)]).unwrap();
        let all: Vec<(String, String, String, String)> = conn.prepare("SELECT first_seen, last_seen, solve, place FROM relations").unwrap().query_map([], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?))).unwrap().collect::<Result<_, _>>().unwrap();
        assert_eq!(all, [("2027-01-01".into(), "2027-01-03".into(), "c".into(), "invoices, line 7".into())]);
    }
}

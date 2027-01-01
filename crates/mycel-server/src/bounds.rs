//! What an objective may change outside, on top of grants, policy and rules:
//! whether a person sees each change first, and how much money all of them
//! together may move. And how much agents may do in each department.
//!
//! The model never reads or sets any of this. A limit counts the amounts that
//! stand in the calls themselves. A call whose amount cannot be read waits for
//! a person, so a limit is never passed because something was not understood.

use std::collections::BTreeMap;

use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

use crate::integrations;
use crate::rules;
use crate::state::AppState;
use crate::tool::{BROWSER_ACT, BROWSER_SECRET, INTEGRATION_CALL, MAIL_SEND};

/* ───────────────────────── Autonomy ───────────────────────── */

const KEY: &str = "autonomy";
/// Agents carry out an approved plan, and a person sees every change outside first.
pub const DEFAULT: u8 = 3;

/// How far agents may go. 0: nothing. 1: look for causes. 2: also write plans.
/// 3: also carry out an approved plan, each change outside approved on its own.
/// 4: the same, with the changes that the rules let through.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Autonomy {
    /// For departments that are not named.
    pub other: u8,
    #[serde(default)]
    pub departments: BTreeMap<String, u8>,
}

impl Default for Autonomy {
    fn default() -> Self {
        Self { other: DEFAULT, departments: BTreeMap::new() }
    }
}

impl Autonomy {
    pub async fn load(state: &AppState) -> anyhow::Result<Self> {
        Ok(crate::state::load(&state.db, KEY).await?.unwrap_or_default())
    }

    pub async fn save(self, state: &AppState) -> Result<Self, String> {
        let departments: BTreeMap<String, u8> = self.departments.into_iter().map(|(name, level)| (name.trim().to_string(), level)).filter(|(name, _)| !name.is_empty()).collect();
        if departments.len() > 100 || departments.keys().any(|n| n.chars().count() > 100) || departments.values().chain([&self.other]).any(|level| *level > 4) {
            return Err("a level is a whole number from 0 to 4, for at most 100 departments".into());
        }
        let new = Self { other: self.other, departments };
        state.persist(KEY, &new).await.map_err(|e| e.to_string())?;
        Ok(new)
    }

    pub fn of(&self, department: &str) -> u8 {
        let wanted = department.trim().to_lowercase();
        // Two spellings of one department: the stricter one counts.
        self.departments.iter().filter(|(name, _)| name.to_lowercase() == wanted).map(|(_, level)| *level).min().unwrap_or(self.other)
    }
}

/* ───────────────────────── Limits of one objective ───────────────────────── */

const RESERVED: &str = "money.reserved";

#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct Bounds {
    /// A person sees every change outside first, whatever a rule says.
    pub ask: bool,
    /// The most that all calls together may move, as a plain decimal.
    pub most: Option<String>,
    /// What the limit belongs to. Objectives with the same one share it.
    pub under: String,
}

#[derive(Debug, PartialEq, Eq)]
pub enum Say {
    Fine,
    Ask,
    Refuse(String),
}

/// What a call does outside, as far as it can be told from the call.
#[derive(Debug, PartialEq, Eq)]
enum Effect {
    /// It only reads, or stays in here.
    None,
    /// Money that cannot move with this kind of call, such as in an email.
    Free,
    /// Millionths.
    Money(i128),
    Unknown,
}

/// Whether a kind of call can change something outside.
pub fn writes(capability: &str) -> bool {
    matches!(capability, INTEGRATION_CALL | MAIL_SEND | BROWSER_ACT | BROWSER_SECRET)
}

/// Whether this call may have changed something outside, which one that only reads has not.
pub fn changes(state: &AppState, capability: &str, input: &str) -> bool {
    writes(capability) && effect(state, capability, input) != Effect::None
}

fn effect(state: &AppState, capability: &str, input: &str) -> Effect {
    match capability {
        MAIL_SEND => Effect::Free,
        BROWSER_ACT | BROWSER_SECRET => Effect::Unknown,
        INTEGRATION_CALL => {
            let Some((service, tool, arguments)) = integrations::parse(input) else { return Effect::Unknown };
            // Only HTTP says for certain that a call reads. What a service writes about itself is no proof.
            if state.integrations.tool(service, tool).and_then(|t| t.http).is_some_and(|h| h.method.eq_ignore_ascii_case("get")) {
                return Effect::None;
            }
            serde_json::from_str(arguments).ok().and_then(|a| amount(&a)).map_or(Effect::Unknown, Effect::Money)
        }
        _ => Effect::None,
    }
}

/// The money a call names: the larger of its totals and its amounts added up.
/// `None` when it names none, or one that is no plain number from zero up.
fn amount(arguments: &Value) -> Option<i128> {
    fn walk(at: &Value, found: &mut [Vec<Option<i128>>; 2]) {
        match at {
            Value::Object(fields) => {
                for (key, value) in fields {
                    // `totalAmount`, `amount_due` and `Amount` all name money.
                    let spaced: String = key.chars().flat_map(|c| [c.is_uppercase().then_some(' '), Some(c)]).flatten().collect::<String>().to_lowercase();
                    let words: Vec<&str> = spaced.split(|c: char| !c.is_alphanumeric()).collect();
                    let kind = if words.contains(&"total") { Some(0) } else if words.contains(&"amount") { Some(1) } else { None };
                    match (kind, value) {
                        (Some(_), Value::Object(_) | Value::Array(_)) | (None, _) => walk(value, found),
                        (Some(kind), _) => found[kind].push(rules::digits(value).and_then(|d| millionths(&d))),
                    }
                }
            }
            Value::Array(all) => all.iter().for_each(|v| walk(v, found)),
            _ => {}
        }
    }
    let mut found = [Vec::new(), Vec::new()];
    walk(arguments, &mut found);
    if found.iter().all(Vec::is_empty) {
        return None;
    }
    let sum = |all: &[Option<i128>]| all.iter().try_fold(0i128, |sum, one| sum.checked_add((*one)?));
    Some(sum(&found[0])?.max(sum(&found[1])?))
}

/// A plain decimal from zero up, exactly. Finer than a millionth is refused.
fn millionths(text: &str) -> Option<i128> {
    let (negative, whole, fraction) = rules::decimal(text)?;
    if negative || whole.len() > 24 || fraction.len() > 6 {
        return None;
    }
    format!("{whole}{fraction:0<6}").parse().ok()
}

fn written(n: i128) -> String {
    let (whole, rest) = (n / 1_000_000, format!("{:06}", n % 1_000_000));
    match rest.trim_end_matches('0') {
        "" => whole.to_string(),
        rest => format!("{whole}.{rest:0<2}"),
    }
}

/// A limit as a person writes it.
pub fn checked(most: &str) -> Result<String, String> {
    millionths(most.trim()).map(written).ok_or_else(|| "the most it may move has to be a plain number, such as 500 or 99.95".into())
}

/// What calls under this limit have moved. One that failed counts too, as it
/// may have taken effect.
pub async fn moved(state: &AppState, under: &str) -> anyhow::Result<String> {
    Ok(written(used(state, under).await?))
}

async fn used(state: &AppState, under: &str) -> anyhow::Result<i128> {
    let under = under.to_string();
    let rows: Vec<String> = state
        .db
        .run(move |conn| {
            conn.prepare("SELECT json_extract(payload, '$.amount') FROM events WHERE kind = ?1 AND json_extract(payload, '$.under') = ?2")?
                .query_map([RESERVED, &under], |r| r.get(0))?
                .collect()
        })
        .await?;
    rows.iter().try_fold(0i128, |sum, amount| Ok(sum + millionths(amount).ok_or_else(|| anyhow::anyhow!("a counted amount is unreadable: {amount}"))?))
}

impl Bounds {
    fn limit(&self) -> anyhow::Result<Option<i128>> {
        self.most.as_deref().map(|m| millionths(m).ok_or_else(|| anyhow::anyhow!("the limit {m} is unreadable"))).transpose()
    }

    /// Looks at a call before anyone is asked about it.
    pub async fn judge(&self, state: &AppState, capability: &str, input: &str) -> anyhow::Result<Say> {
        let effect = effect(state, capability, input);
        if effect == Effect::None {
            return Ok(Say::Fine);
        }
        if let (Some(most), Effect::Money(amount)) = (self.limit()?, &effect) {
            let used = used(state, &self.under).await?;
            if used + amount > most {
                return Ok(Say::Refuse(format!("this plan may move {} in all. {} is used, and this call would move {}", written(most), written(used), written(*amount))));
            }
        }
        Ok(if self.ask || (self.most.is_some() && effect == Effect::Unknown) { Say::Ask } else { Say::Fine })
    }

    /// Counts a call just before it is made, so that one which is cut off
    /// stays counted. The answer says why it may not be made, if it may not.
    pub async fn reserve(&self, state: &AppState, ws: &str, capability: &str, input: &str) -> anyhow::Result<Option<String>> {
        // One at a time, or two calls could each find room for themselves alone.
        static COUNTING: tokio::sync::Mutex<()> = tokio::sync::Mutex::const_new(());
        let _held = COUNTING.lock().await;
        let Effect::Money(amount) = effect(state, capability, input) else { return Ok(None) };
        if let Say::Refuse(why) = self.judge(state, capability, input).await? {
            return Ok(Some(why));
        }
        state.emit(ws, RESERVED, json!({ "under": self.under, "amount": written(amount) })).await?;
        Ok(None)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_money_of_a_call_is_read_exactly_or_not_at_all() {
        let read = |v: Value| amount(&v).map(written);
        assert_eq!(read(json!({ "body": { "amount": "960.10", "to": "B" } })).as_deref(), Some("960.10"));
        assert_eq!(read(json!({ "totalAmount": 100, "lines": [{ "amount": 60 }, { "amount": 40.5 }] })).as_deref(), Some("100.50"));
        // A name, a price without a total, a debt and a number nobody can be sure of.
        for odd in [json!({ "invoice": "INV-1" }), json!({ "unit_price": 10, "quantity": 100 }), json!({ "amount": -5 }), json!({ "amount": "1e9" }), json!({ "amount": "1,000" }), json!({ "amount": null }), json!({ "amount": 5, "total": "all" })] {
            assert_eq!(read(odd.clone()), None, "{odd}");
        }
        assert_eq!((checked(" 500 ").as_deref(), checked("99.95").as_deref(), checked("-1").is_err(), checked("many").is_err()), (Ok("500"), Ok("99.95"), true, true));
    }

    #[test]
    fn a_department_has_its_own_level_or_the_common_one() {
        let set: Autonomy = serde_json::from_value(json!({ "other": 2, "departments": { "Finance": 1, "finance ": 4 } })).unwrap();
        // The stricter spelling counts once both are trimmed.
        assert_eq!((set.of("FINANCE"), set.of("Sales"), Autonomy::default().of("")), (1, 2, 3));
    }
}

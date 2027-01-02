//! Rules a person made about calls to connected services: let calls like this
//! one through, ask every time, or refuse them.
//!
//! A rule only ever decides between running, waiting and refusing a call that
//! the agent's grant and the built-in policy already let it make. No model can
//! reach this module: rules come in through the signed-in API alone.

use std::cmp::Ordering;

use chrono::Utc;
use rusqlite::Connection;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use uuid::Uuid;

use crate::integrations::{self, RemoteTool};
use crate::state::AppState;
use crate::tool::{INTEGRATION_CALL, parse_call};

/// The server has one sign-in, so every rule is made by whoever holds it.
// MINIMAL: name the person here once each user signs in as themselves.
const OPERATOR: &str = "operator";
const MAX_LIMITS: usize = 10;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Effect {
    Allow,
    Ask,
    Refuse,
}

/// What one named argument has to be. `body.amount` is `amount` inside `body`.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(try_from = "Written")]
pub struct Limit {
    pub argument: String,
    #[serde(flatten)]
    pub must: Must,
}

/// A limit as it is sent, with exactly one of the two.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Written {
    argument: String,
    equal: Option<Value>,
    most: Option<String>,
}

impl TryFrom<Written> for Limit {
    type Error = &'static str;
    fn try_from(w: Written) -> Result<Self, Self::Error> {
        let must = match (w.equal, w.most) {
            (Some(value), None) => Must::Equal(value),
            (None, Some(most)) => Must::Most(most),
            _ => return Err("a limit is either equal to something or at most something"),
        };
        Ok(Self { argument: w.argument, must })
    }
}

#[derive(Debug, Clone, PartialEq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Must {
    /// Exactly this text, number or yes/no.
    Equal(Value),
    /// A number from zero up to this one, written out as a decimal.
    Most(String),
}

/// A plain decimal as sign, whole digits and fraction digits. Anything else,
/// such as `1e9` or ` 5`, is not read as a number.
pub(crate) fn decimal(text: &str) -> Option<(bool, &str, &str)> {
    let (negative, digits) = text.strip_prefix('-').map_or((false, text), |rest| (true, rest));
    let (whole, fraction) = digits.split_once('.').unwrap_or((digits, "0"));
    let plain = |s: &str| !s.is_empty() && s.bytes().all(|b| b.is_ascii_digit());
    let (whole_kept, fraction_kept) = (whole.trim_start_matches('0'), fraction.trim_end_matches('0'));
    (plain(whole) && plain(fraction) && text.len() <= 60).then_some((negative && !(whole_kept.is_empty() && fraction_kept.is_empty()), whole_kept, fraction_kept))
}

/// Compares two decimals digit by digit, so no amount is ever rounded.
fn compare(a: &str, b: &str) -> Option<Ordering> {
    let (a, b) = (decimal(a)?, decimal(b)?);
    let size = |a: (bool, &str, &str), b: (bool, &str, &str)| a.1.len().cmp(&b.1.len()).then(a.1.cmp(b.1)).then(a.2.cmp(b.2));
    Some(match (a.0, b.0) {
        (false, false) => size(a, b),
        (true, true) => size(b, a),
        (true, false) => Ordering::Less,
        (false, true) => Ordering::Greater,
    })
}

/// A number, or a number sent as text, as the digits the service will get.
pub(crate) fn digits(value: &Value) -> Option<String> {
    match value {
        Value::Number(n) => Some(n.to_string()),
        Value::String(s) => Some(s.clone()),
        _ => None,
    }
    .filter(|s| decimal(s).is_some())
}

impl Limit {
    /// Whether the call keeps to the limit. `None` when the argument is
    /// missing or is another kind of value, so the limit says nothing.
    fn holds(&self, arguments: &Value) -> Option<bool> {
        let given = self.argument.split('.').try_fold(arguments, |at, name| at.as_object()?.get(name))?;
        match &self.must {
            Must::Most(most) => {
                let given = digits(given)?;
                Some(compare(&given, "0")? != Ordering::Less && compare(&given, most)? != Ordering::Greater)
            }
            Must::Equal(Value::Number(wanted)) => match given {
                Value::Number(given) => Some(compare(&given.to_string(), &wanted.to_string())? == Ordering::Equal),
                _ => None,
            },
            Must::Equal(wanted) => (std::mem::discriminant(wanted) == std::mem::discriminant(given)).then(|| wanted == given),
        }
    }

    fn checked(&self) -> Result<(), String> {
        let named = !self.argument.is_empty() && self.argument.len() <= 200 && self.argument.split('.').all(|part| !part.is_empty());
        match &self.must {
            _ if !named => Err("A limit has to name an argument.".into()),
            Must::Most(most) if decimal(most).is_none_or(|(negative, ..)| negative) => Err(format!("The most for {} has to be a plain number, such as 500 or 99.95.", self.argument)),
            Must::Equal(Value::Number(n)) if decimal(&n.to_string()).is_none() => Err(format!("{n} is not a plain number.")),
            Must::Equal(Value::Array(_) | Value::Object(_) | Value::Null) => Err(format!("{} can only be compared with text, a number or yes and no.", self.argument)),
            _ => Ok(()),
        }
    }

    fn sentence(&self) -> String {
        match &self.must {
            Must::Most(most) => format!("{} is at most {most}", self.argument),
            Must::Equal(Value::String(text)) => format!("{} is \"{text}\"", self.argument),
            Must::Equal(Value::Bool(yes)) => format!("{} is {}", self.argument, if *yes { "yes" } else { "no" }),
            Must::Equal(value) => format!("{} is {value}", self.argument),
        }
    }
}

#[derive(Debug, Clone, Serialize)]
pub struct Rule {
    pub id: String,
    pub service: String,
    pub tool: String,
    pub effect: Effect,
    pub limits: Vec<Limit>,
    #[serde(skip)]
    shape: String,
    /// The tool's arguments when the rule was made or last confirmed.
    pub arguments: Vec<String>,
    pub enabled: bool,
    pub made_by: String,
    pub made_at: String,
    pub approval_id: Option<String>,
    pub uses: i64,
    pub last_used_at: Option<String>,
}

impl Rule {
    pub fn sentence(&self) -> String {
        let what = match self.effect {
            Effect::Allow => "Allow",
            Effect::Ask => "Always ask before",
            Effect::Refuse => "Refuse",
        };
        let when = self.limits.iter().map(Limit::sentence).collect::<Vec<_>>().join(" and ");
        format!("{what} {}.{}{}{when}", self.service, self.tool, if when.is_empty() { " with any arguments" } else { " when " })
    }

    /// Whether every limit holds. `None` when one of them cannot be read off
    /// the call, and none of the others fails.
    fn matches(&self, arguments: &Value) -> Option<bool> {
        let held: Vec<Option<bool>> = self.limits.iter().map(|l| l.holds(arguments)).collect();
        match held.contains(&Some(false)) {
            true => Some(false),
            false => held.into_iter().collect::<Option<Vec<_>>>().map(|_| true),
        }
    }
}

/// What the rules say about one call: the effect, and the rule behind it.
/// Refusing beats asking, and asking beats allowing. A limit that cannot be
/// read off the call makes it wait, as if a rule asked for that.
fn weigh<'a>(rules: &'a [Rule], shape: &str, arguments: &Value) -> Option<(Effect, Option<&'a Rule>)> {
    let live: Vec<(&Rule, Option<bool>)> = rules.iter().filter(|r| r.enabled && (r.effect != Effect::Allow || r.shape == shape)).map(|r| (r, r.matches(arguments))).collect();
    let first = |effect: Effect| live.iter().find(|(r, m)| r.effect == effect && *m == Some(true)).map(|(r, _)| (effect, Some(*r)));
    let unread = |allow: bool| live.iter().any(|(r, m)| (r.effect == Effect::Allow) == allow && m.is_none()).then_some((Effect::Ask, None));
    first(Effect::Refuse).or_else(|| first(Effect::Ask)).or_else(|| unread(false)).or_else(|| first(Effect::Allow)).or_else(|| unread(true))
}

/// Decides one call to a connected service. The answer names the rule behind
/// it, if one is. `None` leaves the call to policy.
pub async fn judge(state: &AppState, action: &str, call: &str) -> anyhow::Result<Option<(Effect, Option<String>)>> {
    let (capability, input) = parse_call(call);
    let Some((service, tool, arguments)) = (action == INTEGRATION_CALL && capability == INTEGRATION_CALL).then(|| integrations::parse(input)).flatten() else { return Ok(None) };
    let rules = for_tool(state, service, tool).await?;
    let shape = state.integrations.tool(service, tool).map(|t| t.shape).unwrap_or_default();
    // Arguments that cannot be read are refused by the tool itself.
    let arguments = serde_json::from_str(arguments).unwrap_or_default();
    Ok(weigh(&rules, &shape, &arguments).map(|(effect, rule)| (effect, rule.map(|r| r.id.clone()))))
}

/// Counts one more call a rule decided.
pub async fn used(state: &AppState, id: &str) -> anyhow::Result<()> {
    let (id, now) = (id.to_string(), Utc::now().to_rfc3339());
    state.db.run(move |conn| conn.execute("UPDATE rules SET uses = uses + 1, last_used_at = ?2 WHERE id = ?1", [id, now])).await?;
    Ok(())
}

fn read(conn: &Connection, only: Option<(&str, &str)>) -> rusqlite::Result<Vec<Rule>> {
    let json = |text: String| serde_json::from_str::<Value>(&text).unwrap_or_default();
    conn.prepare(
        "SELECT id, service, tool, effect, limits, shape, arguments, enabled, made_by, made_at, approval_id, uses, last_used_at \
         FROM rules WHERE ?1 IS NULL OR (service = ?1 AND tool = ?2) ORDER BY made_at DESC, id",
    )?
    .query_map(rusqlite::params![only.map(|o| o.0), only.map(|o| o.1)], |r| {
        let bad = |e: serde_json::Error| rusqlite::Error::FromSqlConversionFailure(4, rusqlite::types::Type::Text, Box::new(e));
        Ok(Rule {
            id: r.get(0)?,
            service: r.get(1)?,
            tool: r.get(2)?,
            effect: serde_json::from_value(Value::String(r.get(3)?)).map_err(bad)?,
            // A rule that cannot be read must not turn into one without limits.
            limits: serde_json::from_str(&r.get::<_, String>(4)?).map_err(bad)?,
            shape: r.get(5)?,
            arguments: serde_json::from_value(json(r.get(6)?)).unwrap_or_default(),
            enabled: r.get(7)?,
            made_by: r.get(8)?,
            made_at: r.get(9)?,
            approval_id: r.get(10)?,
            uses: r.get(11)?,
            last_used_at: r.get(12)?,
        })
    })?
    .collect()
}

async fn for_tool(state: &AppState, service: &str, tool: &str) -> anyhow::Result<Vec<Rule>> {
    let (service, tool) = (service.to_string(), tool.to_string());
    state.db.run(move |conn| read(conn, Some((&service, &tool)))).await
}

/// A rule as the web app shows it.
#[derive(Debug, Serialize)]
pub struct Shown {
    #[serde(flatten)]
    pub rule: Rule,
    pub sentence: String,
    /// The tool changed since, so an allow rule rests until it is confirmed.
    pub changed: bool,
    /// The tool's arguments now. `None` when it is no longer connected.
    pub now: Option<Vec<String>>,
}

pub async fn list(state: &AppState) -> anyhow::Result<Vec<Shown>> {
    let rules = state.db.run(|conn| read(conn, None)).await?;
    Ok(rules
        .into_iter()
        .map(|rule| {
            let tool = state.integrations.tool(&rule.service, &rule.tool);
            Shown { sentence: rule.sentence(), changed: tool.as_ref().is_some_and(|t| t.shape != rule.shape), now: tool.map(|t| t.arguments), rule }
        })
        .collect())
}

#[derive(Debug, Deserialize)]
pub struct New {
    pub service: String,
    pub tool: String,
    pub effect: Effect,
    #[serde(default)]
    pub limits: Vec<Limit>,
    /// The approved call this rule comes from.
    #[serde(default)]
    pub approval_id: Option<String>,
}

/// Saves a rule. One made from an approval is about the very tool that was
/// approved, and has to cover the call that was.
pub async fn create(state: &AppState, new: New) -> Result<String, String> {
    if new.limits.len() > MAX_LIMITS {
        return Err(format!("A rule can have {MAX_LIMITS} limits at most."));
    }
    new.limits.iter().try_for_each(Limit::checked)?;
    let Some(RemoteTool { shape, arguments, .. }) = state.integrations.tool(&new.service, &new.tool) else { return Err(format!("No connected service has a tool named {}.{}.", new.service, new.tool)) };
    let rule = Rule {
        id: Uuid::now_v7().to_string(),
        service: new.service,
        tool: new.tool,
        effect: new.effect,
        limits: new.limits,
        shape,
        arguments,
        enabled: true,
        made_by: crate::people::name().unwrap_or_else(|| OPERATOR.into()),
        made_at: Utc::now().to_rfc3339(),
        approval_id: new.approval_id,
        uses: 0,
        last_used_at: None,
    };
    if let Some(approval) = rule.approval_id.clone() {
        let call = crate::routes::approvals::approved_call(state, approval).await.map_err(|e| e.to_string())?.ok_or("That is not a call you approved.")?;
        let Some((service, tool, arguments)) = integrations::parse(parse_call(&call).1) else { return Err("That was not a call to a connected service.".into()) };
        if (service, tool) != (rule.service.as_str(), rule.tool.as_str()) {
            return Err("The rule has to be about the tool you approved.".into());
        }
        if rule.matches(&serde_json::from_str(arguments).unwrap_or_default()) != Some(true) {
            return Err("These limits would not have covered the call you just approved.".into());
        }
    }
    let (id, sentence) = (rule.id.clone(), rule.sentence());
    state
        .db
        .run(move |conn| {
            let effect = serde_json::to_value(rule.effect).unwrap_or_default();
            conn.execute(
                "INSERT INTO rules (id, service, tool, effect, limits, shape, arguments, made_by, made_at, approval_id) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10)",
                rusqlite::params![rule.id, rule.service, rule.tool, effect.as_str(), serde_json::json!(rule.limits).to_string(), rule.shape, serde_json::json!(rule.arguments).to_string(), rule.made_by, rule.made_at, rule.approval_id],
            )
        })
        .await
        .map_err(|e| e.to_string())?;
    noted(state, "admin.rule_made", &id, sentence)?;
    Ok(id)
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Edit {
    On,
    Off,
    /// The person has seen what changed about the tool, and the rule stands.
    Confirm,
}

/// Switches a rule on or off, or confirms it for the tool as it is now. It
/// counts from the next call on.
pub async fn edit(state: &AppState, id: &str, edit: Edit) -> Result<bool, String> {
    let Some(rule) = state.db.run(|conn| read(conn, None)).await.map_err(|e| e.to_string())?.into_iter().find(|r| r.id == id) else { return Ok(false) };
    let sentence = rule.sentence();
    let key = rule.id.clone();
    match edit {
        Edit::On | Edit::Off => state.db.run(move |conn| conn.execute("UPDATE rules SET enabled = ?2 WHERE id = ?1", rusqlite::params![key, edit == Edit::On])).await,
        Edit::Confirm => {
            let Some(now) = state.integrations.tool(&rule.service, &rule.tool) else { return Err("That tool is not connected any more.".into()) };
            state.db.run(move |conn| conn.execute("UPDATE rules SET shape = ?2, arguments = ?3 WHERE id = ?1", rusqlite::params![key, now.shape, serde_json::json!(now.arguments).to_string()])).await
        }
    }
    .map_err(|e| e.to_string())?;
    let event = match edit {
        Edit::On => "admin.rule_on",
        Edit::Off => "admin.rule_off",
        Edit::Confirm => "admin.rule_confirmed",
    };
    noted(state, event, id, sentence)?;
    Ok(true)
}

fn noted(state: &AppState, event: &'static str, id: &str, sentence: String) -> Result<(), String> {
    let record = mycel_audit::AuditRecord { organization: Some(crate::state::org().into()), policy: Some(format!("rule:{id}")), detail: Some(sentence), ..mycel_audit::AuditRecord::new(event) };
    state.audit.append(record).map(|_| ()).map_err(|e| e.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn rule(effect: Effect, limits: Value) -> Rule {
        Rule { id: format!("{effect:?}"), service: "bank".into(), tool: "pay".into(), effect, limits: serde_json::from_value(limits).unwrap(), shape: "s".into(), arguments: vec![], enabled: true, made_by: OPERATOR.into(), made_at: String::new(), approval_id: None, uses: 0, last_used_at: None }
    }

    #[test]
    fn money_is_compared_exactly() {
        let most = |most: &str, given: Value| Limit { argument: "a".into(), must: Must::Most(most.into()) }.holds(&json!({ "a": given }));
        for (limit, given, holds) in [
            ("500", json!(500), Some(true)),
            ("500", json!(501), Some(false)),
            ("500", json!(500.01), Some(false)),
            ("500", json!("500.00"), Some(true)),
            ("0.3", json!(0.30000000000000004), Some(false)),
            ("99999999999999999999.98", json!("99999999999999999999.99"), Some(false)),
            ("500", json!("0099.5"), Some(true)),
            // A negative amount can turn a payment round, so it is not "at most".
            ("500", json!(-5), Some(false)),
            ("500", json!("1e2"), None),
            ("500", json!(1e300), None),
            ("500", json!(" 5"), None),
            ("500", json!("5,0"), None),
            ("500", json!(true), None),
            ("500", json!(null), None),
        ] {
            assert_eq!(most(limit, given.clone()), holds, "{given} within {limit}");
        }
        let inside = Limit { argument: "body.total".into(), must: Must::Most("10".into()) };
        assert_eq!((inside.holds(&json!({ "body": { "total": 9 } })), inside.holds(&json!({ "body.total": 9 })), inside.holds(&json!({ "body": [9] }))), (Some(true), None, None));
        assert!(Limit { argument: "a".into(), must: Must::Most("-1".into()) }.checked().is_err());
        for bad in [json!({ "argument": "a" }), json!({ "argument": "a", "equal": 1, "most": "2" }), json!({ "argument": "a", "most": "2", "least": "1" })] {
            assert!(serde_json::from_value::<Limit>(bad).is_err());
        }
    }

    #[test]
    fn refusing_beats_asking_and_asking_beats_allowing() {
        let allow = rule(Effect::Allow, json!([{ "argument": "amount", "most": "500" }]));
        let ask = rule(Effect::Ask, json!([{ "argument": "to", "equal": "new" }]));
        let refuse = rule(Effect::Refuse, json!([{ "argument": "to", "equal": "mallory" }]));
        let all = [allow.clone(), ask, refuse];
        let says = |rules: &[Rule], args: Value| weigh(rules, "s", &args).map(|(e, r)| (e, r.is_some()));
        assert_eq!(says(&all, json!({ "amount": 5, "to": "bob" })), Some((Effect::Allow, true)));
        assert_eq!(says(&all, json!({ "amount": 5, "to": "new" })), Some((Effect::Ask, true)));
        assert_eq!(says(&all, json!({ "amount": 5, "to": "mallory" })), Some((Effect::Refuse, true)));
        // Over the limit no rule speaks, and policy decides.
        assert_eq!(says(&all, json!({ "amount": 501, "to": "bob" })), None);
        // A limit that cannot be read makes the call wait.
        assert_eq!(says(&all, json!({ "amount": 5 })), Some((Effect::Ask, false)));
        assert_eq!(says(&all[..1], json!({ "to": "bob" })), Some((Effect::Ask, false)));
        // Another shape of tool, or a rule switched off: the allow rule rests.
        assert_eq!(weigh(&all[..1], "other", &json!({ "amount": 5 })).map(|(e, _)| e), None);
        assert!(weigh(&[Rule { enabled: false, ..allow }], "s", &json!({ "amount": 5 })).is_none());
        assert_eq!(all[0].sentence(), "Allow bank.pay when amount is at most 500");
    }
}

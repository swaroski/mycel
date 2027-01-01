//! Services the operator connects: MCP servers and HTTP APIs described by
//! an OpenAPI document. Connecting one asks it what it offers and remembers
//! the answer. A call is `use <service>.<tool> | {arguments}` and goes
//! through the same grant, policy and audit steps as any other tool, on the
//! resource `service://<service>/<tool>`.
//!
//! A service's token comes from `MYCEL_INTEGRATION_<NAME>_TOKEN` and is never
//! stored, or from a person who signs in (`oauth.rs`). Tool names and descriptions come from the service and are shown
//! to the model, so only connect a service you trust to describe itself.

use std::collections::BTreeMap;
use std::sync::{Arc, RwLock};
use std::time::Duration;

use async_trait::async_trait;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

use crate::connectors::Connectors;
use crate::db::Db;
use crate::oauth::SignIns;
use crate::runner::plain_name;
use crate::tool::{INTEGRATION_CALL, Tool, ToolError, clip};

const PROTOCOL: &str = "2025-06-18";
const MAX_REPLY_BYTES: usize = 1 << 20;
/// The largest OpenAPI document read. Whole-product ones run to megabytes.
const MAX_SPEC_BYTES: usize = 16 << 20;
/// Tools kept from one service: the first 40 in its own order, of those the
/// operator asked for. The rest are left out of the model's instructions.
const MAX_TOOLS: usize = 40;

/// How a service is spoken to.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Kind {
    #[default]
    Mcp,
    Openapi,
    /// A program on a computer that runs the connector.
    Connector,
}

impl Kind {
    fn as_str(self) -> &'static str {
        match self {
            Kind::Mcp => "mcp",
            Kind::Openapi => "openapi",
            Kind::Connector => "connector",
        }
    }
}

/// The HTTP request behind one operation of an OpenAPI service.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Http {
    pub method: String,
    /// The path as the document writes it, with `{name}` where an argument goes.
    pub path: String,
    /// Arguments sent in the query string.
    #[serde(default)]
    pub query: Vec<String>,
    /// Whether the argument `body` is sent as the JSON body.
    #[serde(default)]
    pub body: bool,
}

/// One tool a connected service offers.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct RemoteTool {
    pub name: String,
    pub description: String,
    /// Its arguments by name, a `*` after each one that is required.
    #[serde(default)]
    pub arguments: Vec<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub http: Option<Http>,
    /// Its arguments as a JSON Schema, for an outside AI. Left out when the
    /// service describes them at great length.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub schema: Option<Value>,
    /// Stands for where the tool is and exactly what it takes. It changes
    /// when any of that does.
    #[serde(default)]
    pub shape: String,
}

/// The longest schema that is kept.
const MAX_SCHEMA_BYTES: usize = 32 << 10;
/// The most fields of one argument that agents are told about.
const MAX_FIELDS: usize = 40;

impl RemoteTool {
    /// Fills in `shape`, and drops a schema too long to pass on.
    fn sealed(mut self, url: &str, base: Option<&str>) -> Self {
        use sha2::{Digest, Sha256};
        let schema = self.schema.take().unwrap_or_default();
        let all = json!([url, base, self.name, self.arguments, self.http, schema]).to_string();
        self.shape = Sha256::digest(all.as_bytes()).iter().map(|b| format!("{b:02x}")).collect();
        self.schema = Some(schema).filter(|s| s.is_object() && s.to_string().len() <= MAX_SCHEMA_BYTES);
        self
    }

    /// What one argument takes, with a reference to a shared part followed.
    fn takes(&self, argument: &str) -> Option<&Value> {
        let schema = self.schema.as_ref()?;
        let at = &schema["properties"][argument];
        match at["$ref"].as_str() {
            Some(to) => schema.pointer(to.strip_prefix('#')?),
            None => Some(at),
        }
    }

    /// The fields an argument has inside, written like the arguments. Empty
    /// when it is a plain value, or the service does not say.
    fn fields(&self, argument: &str) -> Vec<String> {
        let Some((at, inside)) = self.takes(argument).and_then(|at| Some((at, at["properties"].as_object()?))) else { return Vec::new() };
        let needed = |name: &String| at["required"].as_array().is_some_and(|all| all.iter().any(|r| r == name));
        inside.keys().take(MAX_FIELDS).map(|name| format!("{}{}", one_line(name), if needed(name) { "*" } else { "" })).collect()
    }

    /// Its arguments for an agent: `body* {to*, amount*}`.
    fn written(&self) -> String {
        let each = self.arguments.iter().map(|a| match self.fields(a.trim_end_matches('*')) {
            inside if inside.is_empty() => a.clone(),
            inside => format!("{a} {{{}}}", inside.join(", ")),
        });
        each.collect::<Vec<_>>().join(", ")
    }

    /// Text where the service wants an object. It never leaves, because nobody
    /// could say afterwards what the service made of it.
    fn misfit(&self, arguments: &Value) -> Option<String> {
        arguments.as_object()?.iter().find_map(|(name, value)| {
            let object = self.takes(name).is_some_and(|at| at["type"] == "object" || at["properties"].is_object());
            (object && !value.is_object() && !value.is_null()).then(|| format!("{name} has to be a JSON object{}", match self.fields(name) {
                inside if inside.is_empty() => String::new(),
                inside => format!(" with these fields: {}", inside.join(", ")),
            }))
        })
    }
}

#[derive(Debug, Clone, Serialize)]
pub struct Integration {
    pub name: String,
    pub kind: Kind,
    /// Where it was connected: the MCP endpoint, or the OpenAPI document.
    pub url: String,
    /// Where an OpenAPI service takes requests.
    pub base: Option<String>,
    pub tools: Vec<RemoteTool>,
    pub created_at: String,
    /// Whether the server holds a token for it. The token is never sent out.
    pub has_token: bool,
    /// The tools the operator asked to keep. Empty keeps them all.
    pub only: Vec<String>,
}

/// Whether `tool` is one the operator asked to keep. A pattern is a tool's
/// name, or the start of one followed by `*`.
fn kept(only: &[String], tool: &str) -> bool {
    only.is_empty() || only.iter().any(|pattern| match pattern.strip_suffix('*') {
        Some(start) => tool.starts_with(start),
        None => pattern == tool,
    })
}

/// Tokens for connected services, by service name.
#[derive(Clone, Default)]
pub struct Tokens(BTreeMap<String, String>);

impl std::fmt::Debug for Tokens {
    // Names only: the values stay out of logs.
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_set().entries(self.0.keys()).finish()
    }
}

impl Tokens {
    /// `MYCEL_INTEGRATION_<NAME>_TOKEN=<token>`, for the service named `<name>`.
    pub fn from_env() -> Self {
        Self::parse(std::env::vars().filter_map(|(key, value)| {
            Some((key.strip_prefix("MYCEL_INTEGRATION_")?.strip_suffix("_TOKEN")?.to_string(), value))
        }))
    }

    pub fn get(&self, service: &str) -> Option<&str> {
        self.0.get(service).map(String::as_str)
    }

    pub fn parse(named: impl IntoIterator<Item = (String, String)>) -> Self {
        Self(named.into_iter().filter(|(_, token)| !token.is_empty()).map(|(name, token)| (name.to_ascii_lowercase().replace('_', "-"), token)).collect())
    }
}

/// A tool name that can stand in a resource and in a call.
fn tool_name(name: &str) -> bool {
    (1..=64).contains(&name.len()) && name.bytes().all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'-' | b'.'))
}

/// `<service>.<tool> | {arguments}` as its three parts. The arguments may be left out.
pub fn parse(input: &str) -> Option<(&str, &str, &str)> {
    let (head, arguments) = input.split_once('|').unwrap_or((input, "{}"));
    let (service, tool) = head.trim().split_once('.')?;
    (plain_name(service) && tool_name(tool)).then_some((service, tool, arguments.trim()))
}

/// The token and every call travel on this link, so it is https unless the
/// service is on this machine. The operator chose the address, so a private
/// one is allowed.
pub(crate) fn checked_url(url: &str) -> Result<reqwest::Url, ToolError> {
    let parsed = reqwest::Url::parse(url.trim()).map_err(|e| ToolError::Refused(format!("that is not an address: {e}")))?;
    let this_machine = matches!(parsed.host_str(), Some("127.0.0.1" | "localhost" | "[::1]"));
    if parsed.scheme() != "https" && !(parsed.scheme() == "http" && this_machine) {
        return Err(ToolError::Refused("a service address must be https, unless the service is on this machine".into()));
    }
    Ok(parsed)
}

/// One line of a service's own words, short enough to sit in the model's instructions.
fn one_line(text: &str) -> String {
    text.split_whitespace().collect::<Vec<_>>().join(" ").chars().take(160).collect()
}

/// Where an OpenAPI service takes requests: its first `servers` entry, read
/// against the document's own address. The document names it, and the
/// operator only chose the document, so it has to be on the same host
/// unless the operator names the API's address too.
fn api_base(spec: &Value, from: &reqwest::Url) -> Result<reqwest::Url, ToolError> {
    let named = spec["servers"][0]["url"].as_str().unwrap_or("/");
    let base = from.join(named).map_err(|e| ToolError::Refused(format!("the document's server address cannot be read: {e}")))?;
    if base.origin() != from.origin() {
        return Err(ToolError::Refused(format!("the document sends requests to {}, which is not where it was read from. If that is the API's address, give it when you connect", base.origin().ascii_serialization())));
    }
    Ok(base)
}

/// Tools as MCP lists them: those that can be named, and that the operator keeps.
fn listed_tools(tools: &Value, only: &[String]) -> Vec<RemoteTool> {
    let tools = tools.as_array().map(Vec::as_slice).unwrap_or_default().iter().filter(|t| t["name"].as_str().is_some_and(|name| tool_name(name) && kept(only, name))).take(MAX_TOOLS);
    tools
        .map(|t| {
            let required: Vec<&str> = t["inputSchema"]["required"].as_array().into_iter().flatten().filter_map(Value::as_str).collect();
            let properties = t["inputSchema"]["properties"].as_object();
            RemoteTool {
                name: t["name"].as_str().unwrap_or_default().to_string(),
                description: one_line(t["description"].as_str().unwrap_or_default()),
                arguments: properties.into_iter().flatten().take(12).map(|(key, _)| format!("{}{}", one_line(key), if required.contains(&key.as_str()) { "*" } else { "" })).collect(),
                http: None,
                schema: Some(t["inputSchema"].clone()),
                shape: String::new(),
            }
        })
        .collect()
}

/// The operations of an OpenAPI document as tools: one per path and method,
/// named by its `operationId`.
fn operations(spec: &Value) -> Vec<RemoteTool> {
    /// Copies the shared parts `value` points at into `defs`, and points it there.
    fn gather(spec: &Value, value: &mut Value, defs: &mut serde_json::Map<String, Value>) {
        match value {
            Value::Object(map) => {
                if let Some(Value::String(at)) = map.get_mut("$ref")
                    && let Some(mut found) = at.strip_prefix('#').and_then(|p| spec.pointer(p)).cloned()
                {
                    let name = at.trim_start_matches("#/").replace(['/', '~', '%'], "_");
                    *at = format!("#/$defs/{name}");
                    if !defs.contains_key(&name) {
                        // Entered before it is followed, so a part that points at itself ends.
                        defs.insert(name.clone(), Value::Null);
                        gather(spec, &mut found, defs);
                        defs.insert(name, found);
                    }
                }
                map.values_mut().for_each(|v| gather(spec, v, defs));
            }
            Value::Array(list) => list.iter_mut().for_each(|v| gather(spec, v, defs)),
            _ => {}
        }
    }
    // A parameter is often a `$ref` into the document's shared ones.
    let resolve = |v: &Value| v["$ref"].as_str().and_then(|r| spec.pointer(r.strip_prefix('#')?)).unwrap_or(v).clone();
    let mut tools: Vec<RemoteTool> = Vec::new();
    for (path, item) in spec["paths"].as_object().into_iter().flatten() {
        for method in ["get", "post", "put", "patch", "delete"] {
            let op = &item[method];
            if !op.is_object() {
                continue;
            }
            let wanted = op["operationId"].as_str().map(String::from).unwrap_or_else(|| format!("{method}{path}"));
            let name: String = wanted.chars().map(|c| if c.is_ascii_alphanumeric() || "_-.".contains(c) { c } else { '_' }).take(64).collect();
            let name = name.trim_matches('_').to_string();
            if !tool_name(&name) || tools.iter().any(|t| t.name == name) {
                continue;
            }
            let (mut arguments, mut query) = (Vec::new(), Vec::new());
            let mut properties = serde_json::Map::new();
            for p in [&item["parameters"], &op["parameters"]].into_iter().filter_map(Value::as_array).flatten().map(resolve) {
                let (Some(arg), Some(place)) = (p["name"].as_str().filter(|n| tool_name(n)), p["in"].as_str()) else { continue };
                if !matches!(place, "path" | "query") || arguments.iter().any(|a: &String| a.trim_end_matches('*') == arg) {
                    continue;
                }
                let required = place == "path" || p["required"].as_bool().unwrap_or(false);
                arguments.push(format!("{arg}{}", if required { "*" } else { "" }));
                properties.insert(arg.to_string(), if p["schema"].is_object() { p["schema"].clone() } else { json!({}) });
                if place == "query" {
                    query.push(arg.to_string());
                }
            }
            let body = resolve(&op["requestBody"]);
            if body.is_object() {
                arguments.push(format!("body{}", if body["required"].as_bool().unwrap_or(false) { "*" } else { "" }));
                let written = &body["content"]["application/json"]["schema"];
                properties.insert("body".into(), if written.is_object() { written.clone() } else { json!({}) });
            }
            let required: Vec<&str> = arguments.iter().filter_map(|a| a.strip_suffix('*')).collect();
            let mut schema = json!({ "type": "object", "properties": properties, "required": required });
            let mut defs = serde_json::Map::new();
            gather(spec, &mut schema, &mut defs);
            if !defs.is_empty() {
                schema["$defs"] = Value::Object(defs);
            }
            let about = op["summary"].as_str().or(op["description"].as_str()).unwrap_or_default();
            let http = Http { method: method.to_uppercase(), path: path.clone(), query, body: body.is_object() };
            tools.push(RemoteTool { name, description: one_line(about), arguments, http: Some(http), schema: Some(schema), shape: String::new() });
        }
    }
    tools
}

/// The address of one request: `base`, then `path` with each `{name}` filled
/// from `args`, then the query arguments that were given.
fn request_url(base: &reqwest::Url, http: &Http, args: &Value) -> Result<reqwest::Url, ToolError> {
    let text = |v: &Value| match v {
        Value::String(s) => Some(s.clone()),
        Value::Number(_) | Value::Bool(_) => Some(v.to_string()),
        _ => None,
    };
    let mut segments = Vec::new();
    for segment in http.path.split('/').filter(|s| !s.is_empty()) {
        let mut filled = String::new();
        let mut rest = segment;
        while let Some((before, after)) = rest.split_once('{') {
            let (name, after) = after.split_once('}').ok_or_else(|| ToolError::Refused(format!("the path {} cannot be read", http.path)))?;
            let value = text(&args[name]).filter(|v| !v.is_empty()).ok_or_else(|| ToolError::Refused(format!("the argument {name} is required")))?;
            filled.push_str(before);
            filled.push_str(&value);
            rest = after;
        }
        filled.push_str(rest);
        // A value may not climb out of the path it was given a place in.
        if filled == "." || filled == ".." {
            return Err(ToolError::Refused("an argument may not be . or ..".into()));
        }
        segments.push(filled);
    }
    let mut url = base.clone();
    // Each segment is encoded as it is added, so a `/` in a value stays inside it.
    url.path_segments_mut().map_err(|()| ToolError::Refused("the service address has no path".into()))?.pop_if_empty().extend(&segments);
    for name in &http.query {
        if let Some(value) = text(&args[name.as_str()]) {
            url.query_pairs_mut().append_pair(name, &value);
        }
    }
    Ok(url)
}

/// The services connected to this server.
pub struct Integrations {
    db: Db,
    client: reqwest::Client,
    tokens: Tokens,
    pub sign_ins: Arc<SignIns>,
    pub connectors: Connectors,
    federation: Arc<crate::federation::Federation>,
    list: RwLock<BTreeMap<String, Integration>>,
    /// The MCP session open with each service, if it gave one a name.
    sessions: std::sync::Mutex<BTreeMap<String, Option<String>>>,
}

/// What came back for one MCP message.
enum Sent {
    Reply(Value, Option<String>),
    /// The service does not know the session it was shown.
    Forgotten,
}

impl std::fmt::Debug for Integrations {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("Integrations").field("tokens", &self.tokens).finish_non_exhaustive()
    }
}

impl Integrations {
    pub async fn open(db: Db, tokens: Tokens, sign_ins: Arc<SignIns>, federation: Arc<crate::federation::Federation>) -> anyhow::Result<Arc<Self>> {
        type Saved = (String, String, String, String, String, Option<String>, String);
        let saved: Vec<Saved> = db
            .run(|conn| {
                conn.prepare("SELECT name, url, tools, created_at, kind, base, only_tools FROM integrations")?
                    .query_map([], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?, r.get(4)?, r.get(5)?, r.get(6)?)))?
                    .collect()
            })
            .await?;
        let mut list = BTreeMap::new();
        for (name, url, tools, created_at, kind, base, only) in saved {
            let only = serde_json::from_str(&only).unwrap_or_default();
            let tools = serde_json::from_str(&tools).map_err(|e| anyhow::anyhow!("saved tools of the service {name} are unreadable: {e}"))?;
            let kind = match kind.as_str() {
                "openapi" => Kind::Openapi,
                "connector" => Kind::Connector,
                _ => Kind::Mcp,
            };
            let has_token = tokens.0.contains_key(&name);
            list.insert(name.clone(), Integration { name, kind, url, base, tools, created_at, has_token, only });
        }
        let client = reqwest::Client::builder()
            .timeout(Duration::from_secs(30))
            // A redirect could carry the token to another host.
            .redirect(reqwest::redirect::Policy::none())
            .build()?;
        Ok(Arc::new(Self { connectors: Connectors::new(db.clone()), db, client, tokens, sign_ins, federation, list: RwLock::new(list), sessions: Default::default() }))
    }

    fn read(&self) -> std::sync::RwLockReadGuard<'_, BTreeMap<String, Integration>> {
        // Whole entries are swapped in and out, so the map is sound after a panic.
        self.list.read().unwrap_or_else(|e| e.into_inner())
    }

    pub fn list(&self) -> Vec<Integration> {
        self.read().values().cloned().collect()
    }

    /// One tool of a connected service as it is now.
    pub fn tool(&self, service: &str, tool: &str) -> Option<RemoteTool> {
        self.read().get(service)?.tools.iter().find(|t| t.name == tool).cloned()
    }

    /// Connects the service at `url`, or asks one already connected what it
    /// offers again. Nothing is saved unless it answers.
    pub async fn connect(&self, name: &str, url: &str, kind: Kind) -> Result<Integration, ToolError> {
        self.connect_with(name, url, kind, None, &[]).await
    }

    /// As `connect`, keeping only the tools `only` names, and sending an
    /// OpenAPI service's requests to `base` when its document is hosted
    /// somewhere other than the API.
    pub async fn connect_with(&self, name: &str, url: &str, kind: Kind, base: Option<&str>, only: &[String]) -> Result<Integration, ToolError> {
        if !plain_name(name) {
            return Err(ToolError::Refused("a service name is lower-case letters, digits and hyphens".into()));
        }
        if only.len() > MAX_TOOLS || !only.iter().all(|pattern| tool_name(pattern.strip_suffix('*').unwrap_or(pattern))) {
            return Err(ToolError::Refused(format!("tools to keep are given by name, or by the start of a name followed by *, {MAX_TOOLS} at most")));
        }
        if kind == Kind::Connector || self.read().get(name).is_some_and(|it| it.kind == Kind::Connector) {
            return Err(ToolError::Refused(format!("{name} is a program on a computer. It is connected by pairing that computer")));
        }
        let url = checked_url(url)?;
        // Asked afresh: the address may have changed.
        self.session(name, None);
        let (tools, base) = match kind {
            Kind::Mcp => (self.mcp_tools(name, url.as_str(), self.token(name).await?.as_deref(), only).await?, None),
            Kind::Connector => return Err(ToolError::Refused("a program on a computer is paired".into())),
            Kind::Openapi => {
                // The token is for the API. A document hosted elsewhere is read
                // without it, and so is one read before anybody signed in.
                let elsewhere = base.map(checked_url).transpose()?.is_some_and(|b| b.origin() != url.origin());
                let token = if elsewhere { None } else { self.token(name).await.unwrap_or(None) };
                let spec = self.document(name, url.clone(), token.as_deref()).await?;
                let all = operations(&spec);
                if all.is_empty() {
                    return Err(ToolError::Refused("that document describes no operations. It has to be an OpenAPI document in JSON or YAML".into()));
                }
                // The operator's own word for where the API is, or the document's if it stays on its host.
                let base = match base {
                    Some(given) => checked_url(given)?,
                    None => api_base(&spec, &url)?,
                };
                (all.into_iter().filter(|t| kept(only, &t.name)).take(MAX_TOOLS).collect::<Vec<_>>(), Some(base.to_string()))
            }
        };
        if tools.is_empty() && !only.is_empty() {
            return Err(ToolError::Refused(format!("the service {name} has no tool with the names you gave")));
        }
        let tools: Vec<RemoteTool> = tools.into_iter().map(|t| t.sealed(url.as_str(), base.as_deref())).collect();
        let created_at = self.read().get(name).map_or_else(|| chrono::Utc::now().to_rfc3339(), |old| old.created_at.clone());
        let entry = Integration { name: name.to_string(), kind, url: url.to_string(), base, tools, created_at, has_token: self.tokens.0.contains_key(name), only: only.to_vec() };
        self.keep(entry).await
    }

    /// Whether a computer may be paired as `name`.
    pub fn may_pair(&self, name: &str) -> Result<(), ToolError> {
        match self.read().get(name).map(|it| it.kind) {
            _ if !plain_name(name) => Err(ToolError::Refused("a service name is lower-case letters, digits and hyphens".into())),
            Some(Kind::Mcp | Kind::Openapi) => Err(ToolError::Refused(format!("there is another service named {name}"))),
            _ => Ok(()),
        }
    }

    /// Saves what the program on a paired computer can do, as that computer says.
    pub async fn connector_offers(&self, name: &str, tools: &Value) -> Result<(), ToolError> {
        self.may_pair(name)?;
        let url = format!("connector:{name}");
        let tools: Vec<RemoteTool> = listed_tools(tools, &[]).into_iter().map(|t| t.sealed(&url, None)).collect();
        if tools.is_empty() {
            return Err(ToolError::Refused("the connector offers nothing".into()));
        }
        let created_at = self.read().get(name).map_or_else(|| chrono::Utc::now().to_rfc3339(), |old| old.created_at.clone());
        self.keep(Integration { name: name.to_string(), kind: Kind::Connector, url, base: None, tools, created_at, has_token: false, only: vec![] }).await.map(|_| ())
    }

    async fn keep(&self, entry: Integration) -> Result<Integration, ToolError> {
        let (row, saved_tools, saved_only) = (entry.clone(), serde_json::to_string(&entry.tools).unwrap_or_default(), serde_json::to_string(&entry.only).unwrap_or_default());
        self.db
            .run(move |conn| {
                conn.execute(
                    "INSERT INTO integrations (name, url, tools, created_at, kind, base, only_tools) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7) \
                     ON CONFLICT(name) DO UPDATE SET url = excluded.url, tools = excluded.tools, kind = excluded.kind, base = excluded.base, only_tools = excluded.only_tools",
                    rusqlite::params![row.name, row.url, saved_tools, row.created_at, row.kind.as_str(), row.base, saved_only],
                )
            })
            .await
            .map_err(|e| ToolError::Refused(format!("could not save the service: {e}")))?;
        self.list.write().unwrap_or_else(|e| e.into_inner()).insert(entry.name.clone(), entry.clone());
        Ok(entry)
    }

    /// Disconnects a service. Agents can no longer call it, at once.
    pub async fn remove(&self, name: &str) -> anyhow::Result<bool> {
        let gone = self.list.write().unwrap_or_else(|e| e.into_inner()).remove(name).is_some();
        self.session(name, None);
        self.sign_ins.remove(name).await?;
        self.connectors.remove(name).await?;
        let name = name.to_string();
        self.db.run(move |conn| conn.execute("DELETE FROM integrations WHERE name = ?1", [&name])).await?;
        Ok(gone)
    }

    /// Calls one tool of a connected service and returns its text.
    pub async fn call(&self, service: &str, tool: &str, arguments: Value) -> Result<String, ToolError> {
        let token = self.token(service).await?;
        // A service may repeat what it was sent, and its token is for no reader.
        let clean = |text: String| match &token {
            Some(token) => text.replace(token.as_str(), "[hidden]"),
            None => text,
        };
        match self.call_as_is(service, tool, arguments, token.as_deref()).await {
            Ok(text) => Ok(clean(text)),
            Err(ToolError::Refused(why)) => Err(ToolError::Refused(clean(why))),
            Err(ToolError::Lost(why)) => Err(ToolError::Lost(clean(why))),
            Err(other) => Err(other),
        }
    }

    async fn call_as_is(&self, service: &str, tool: &str, arguments: Value, token: Option<&str>) -> Result<String, ToolError> {
        let known = self.read().get(service).map(|it| (it.kind, it.url.clone(), it.base.clone(), it.tools.iter().find(|t| t.name == tool).cloned()));
        let (kind, url, base, found) = match known {
            Some((kind, url, base, Some(found))) => (kind, url, base, found),
            Some(_) => return Err(ToolError::Refused(format!("the service {service} has no tool named {tool}"))),
            None => return Err(ToolError::Refused(format!("no service named {service} is connected"))),
        };
        if let Some(why) = found.misfit(&arguments) {
            return Err(ToolError::Refused(format!("{service}.{tool} was not called: {why}")));
        }
        if kind == Kind::Connector {
            return self.connectors.call(service, tool, arguments).await;
        }
        if let (Some(http), Some(base)) = (&found.http, &base) {
            return self.http_call(service, tool, base, http, &arguments, token).await;
        }
        let result = self.ask(service, &url, token, "tools/call", json!({ "name": tool, "arguments": arguments })).await?;
        let text = result["content"]
            .as_array()
            .into_iter()
            .flatten()
            .map(|part| match part["text"].as_str() {
                Some(text) => text.to_string(),
                None => format!("[{} content left out]", part["type"].as_str().unwrap_or("other")),
            })
            .collect::<Vec<_>>()
            .join("\n");
        match result["isError"].as_bool() {
            Some(true) => Err(ToolError::Refused(format!("{service}.{tool} failed: {}", clip(&text)))),
            _ => Ok(clip(&text)),
        }
    }

    /// The tools an MCP server says it has.
    async fn mcp_tools(&self, service: &str, url: &str, token: Option<&str>, only: &[String]) -> Result<Vec<RemoteTool>, ToolError> {
        let listed = self.ask(service, url, token, "tools/list", json!({})).await?;
        Ok(listed_tools(&listed["tools"], only))
    }

    /// The token for `service`: from a person who signed in, or a fixed one.
    async fn token(&self, service: &str) -> Result<Option<String>, ToolError> {
        Ok(self.sign_ins.token(service).await?.or_else(|| self.tokens.get(service).map(String::from)))
    }

    /// Sends a request with the token. One that the service turns down is
    /// renewed before the next call, and this call is not made again.
    async fn signed(&self, service: &str, token: Option<&str>, request: reqwest::RequestBuilder) -> Result<reqwest::Response, ToolError> {
        let Some(token) = token else { return Ok(request.send().await?) };
        let response = request.bearer_auth(token).send().await?;
        if response.status() == reqwest::StatusCode::UNAUTHORIZED {
            self.sign_ins.turned_down(service, token).await;
        }
        Ok(response)
    }

    /// Reads a reply's body, up to `limit` bytes.
    async fn body(service: &str, mut response: reqwest::Response, limit: usize) -> Result<Vec<u8>, ToolError> {
        let mut body = Vec::new();
        while let Some(chunk) = response.chunk().await? {
            body.extend_from_slice(&chunk);
            if body.len() > limit {
                return Err(ToolError::Lost(format!("the service {service} sent more than {} MB", limit >> 20)));
            }
        }
        Ok(body)
    }

    /// Fetches an OpenAPI document, written in JSON or in YAML.
    async fn document(&self, service: &str, url: reqwest::Url, token: Option<&str>) -> Result<Value, ToolError> {
        let response = self.signed(service, token, self.client.get(url).header("accept", "application/json, application/yaml, */*")).await?;
        if !response.status().is_success() {
            return Err(ToolError::Refused(format!("the service {service} answered {}", response.status())));
        }
        let body = Self::body(service, response, MAX_SPEC_BYTES).await?;
        serde_json::from_slice(&body)
            .or_else(|_| yaml_serde::from_slice::<Value>(&body))
            .map_err(|_| ToolError::Refused("that address did not return an OpenAPI document in JSON or YAML".into()))
    }

    /// Makes the HTTP request behind one operation and returns what came back.
    async fn http_call(&self, service: &str, tool: &str, base: &str, http: &Http, args: &Value, token: Option<&str>) -> Result<String, ToolError> {
        let base = reqwest::Url::parse(base).map_err(|e| ToolError::Refused(format!("the saved address of {service} cannot be read: {e}")))?;
        let method = reqwest::Method::from_bytes(http.method.as_bytes()).map_err(|_| ToolError::Refused(format!("{service}.{tool} has no usable method")))?;
        let mut request = self.client.request(method, request_url(&base, http, args)?).header("accept", "application/json");
        if http.body && !args["body"].is_null() {
            request = request.json(&args["body"]);
        }
        let response = self.signed(service, token, request).await?;
        let status = response.status();
        let body = Self::body(service, response, MAX_REPLY_BYTES).await?;
        let text = clip(&String::from_utf8_lossy(&body));
        match status.as_u16() {
            _ if status.is_success() => Ok(text),
            502..=504 => Err(ToolError::Lost(format!("{service}.{tool} answered {status}"))),
            _ => Err(ToolError::Refused(format!("{service}.{tool} answered {status}: {text}"))),
        }
    }

    /// Remembers the session open with `service`, or forgets it.
    fn session(&self, service: &str, open: Option<Option<String>>) {
        let mut sessions = self.sessions.lock().unwrap_or_else(|e| e.into_inner());
        match open {
            Some(session) => sessions.insert(service.to_string(), session),
            None => sessions.remove(service),
        };
    }

    /// Makes one request in the session open with the service, and returns
    /// its result. A session is opened first when there is none, or when the
    /// service has forgotten the one it had. A request the service did take
    /// is never sent twice.
    async fn ask(&self, service: &str, url: &str, token: Option<&str>, method: &str, params: Value) -> Result<Value, ToolError> {
        let forgot = || ToolError::Refused(format!("the service {service} does not keep the session it opens"));
        let open = self.sessions.lock().unwrap_or_else(|e| e.into_inner()).get(service).cloned();
        if let Some(session) = open {
            match self.send(service, url, token, session.as_deref(), Some(2), method, params.clone()).await? {
                Sent::Reply(result, _) => return Ok(result),
                Sent::Forgotten => self.session(service, None),
            }
        }
        let hello = json!({ "protocolVersion": PROTOCOL, "capabilities": {}, "clientInfo": { "name": "mycel", "version": env!("CARGO_PKG_VERSION") } });
        let Sent::Reply(_, session) = self.send(service, url, token, None, Some(1), "initialize", hello).await? else { return Err(forgot()) };
        self.send(service, url, token, session.as_deref(), None, "notifications/initialized", json!({})).await?;
        let Sent::Reply(result, _) = self.send(service, url, token, session.as_deref(), Some(2), method, params).await? else { return Err(forgot()) };
        self.session(service, Some(session));
        Ok(result)
    }

    /// One JSON-RPC message. With an `id` the matching result comes back,
    /// whether the service answers with JSON or with an event stream.
    #[allow(clippy::too_many_arguments)]
    async fn send(&self, service: &str, url: &str, token: Option<&str>, session: Option<&str>, id: Option<u64>, method: &str, params: Value) -> Result<Sent, ToolError> {
        let mut message = json!({ "jsonrpc": "2.0", "method": method, "params": params });
        if let Some(id) = id {
            message["id"] = id.into();
        }
        let body = message.to_string();
        let mut request = self.client.post(url).header("accept", "application/json, text/event-stream").header("content-type", "application/json");
        // A partner organization is shown a grant made out to it, for these exact bytes.
        if let Some(partner) = self.federation.partner_at(url) {
            let shown = self.federation.warrant(&partner, body.as_bytes()).map_err(|e| ToolError::Refused(format!("no grant could be made for {partner}: {e}")))?;
            for (name, value) in shown {
                request = request.header(name, value);
            }
        }
        request = request.body(body);
        if method != "initialize" {
            request = request.header("mcp-protocol-version", PROTOCOL);
        }
        if let Some(session) = session {
            request = request.header("mcp-session-id", session);
        }
        let mut response = self.signed(service, token, request).await?;
        let status = response.status();
        let header = |name: &str| response.headers().get(name).and_then(|v| v.to_str().ok()).map(String::from);
        let (session, stream) = (header("mcp-session-id"), header("content-type").is_some_and(|t| t.contains("event-stream")));
        // 404 is how a service says a session is over, and 400 how it says one
        // is missing. It did not take the request either way.
        if method != "initialize" && matches!(status.as_u16(), 400 | 404) {
            return Ok(Sent::Forgotten);
        }
        if matches!(status.as_u16(), 502..=504) {
            return Err(ToolError::Lost(format!("the service {service} answered {status}")));
        }
        if !status.is_success() {
            return Err(ToolError::Refused(format!("the service {service} answered {status}")));
        }
        let Some(id) = id else { return Ok(Sent::Reply(Value::Null, session)) };
        let reply = match stream {
            // Each event's `data:` line is one message; ours is the one with
            // our id. A server may keep the stream open after it, so reading
            // stops there and never waits for the end.
            true => {
                let (mut seen, mut from) = (Vec::new(), 0);
                let mut found = None;
                while found.is_none() {
                    let Some(chunk) = response.chunk().await? else { break };
                    seen.extend_from_slice(&chunk);
                    if seen.len() > MAX_REPLY_BYTES {
                        return Err(ToolError::Lost(format!("the service {service} sent more than {} MB", MAX_REPLY_BYTES >> 20)));
                    }
                    // Only whole lines are read, each once.
                    while let Some(end) = seen[from..].iter().position(|b| *b == b'\n') {
                        let line = String::from_utf8_lossy(&seen[from..from + end]).into_owned();
                        from += end + 1;
                        let message = line.strip_prefix("data:").and_then(|data| serde_json::from_str::<Value>(data.trim()).ok());
                        if message.as_ref().is_some_and(|m| m["id"] == id) {
                            found = message;
                            break;
                        }
                    }
                }
                found
            }
            false => serde_json::from_slice::<Value>(&Self::body(service, response, MAX_REPLY_BYTES).await?).ok().filter(|m| m["id"] == id),
        };
        match reply {
            Some(reply) if reply.get("result").is_some() => Ok(Sent::Reply(reply["result"].clone(), session)),
            Some(reply) => Err(ToolError::Refused(format!("the service {service} refused {method}: {}", one_line(reply["error"]["message"].as_str().unwrap_or("no reason given"))))),
            None => Err(ToolError::Lost(format!("the service {service} did not answer {method} in a form MCP defines"))),
        }
    }
}

/// Calls a tool on a connected service.
#[derive(Debug)]
pub struct Call(pub Arc<Integrations>);

#[async_trait]
impl Tool for Call {
    fn capability(&self) -> &'static str {
        INTEGRATION_CALL
    }
    fn description(&self) -> &'static str {
        "tools on the services the operator connected"
    }
    fn usage(&self) -> String {
        let tools: Vec<String> = self
            .0
            .read()
            .values()
            .flat_map(|it| it.tools.iter().map(move |t| format!("{}.{} {{{}}} ({})", it.name, t.name, t.written(), t.description)))
            .collect();
        match tools.is_empty() {
            true => String::new(),
            false => format!("to use a connected service: the word use followed by `service.tool | {{JSON arguments}}`, where an argument marked * is required. The tools are: {}", tools.join(", ")),
        }
    }
    fn providers(&self) -> &'static [&'static str] {
        &["integrations"]
    }
    fn scope(&self, _agent: Option<&str>) -> String {
        "service://*".into()
    }
    fn resource(&self, _agent: &str, input: &str) -> String {
        // Unreadable input names nothing, so nothing is authorized or run.
        parse(input).map_or(String::new(), |(service, tool, _)| format!("service://{service}/{tool}"))
    }

    async fn call(&self, _agent: &str, input: &str) -> Result<String, ToolError> {
        let Some((service, tool, arguments)) = parse(input) else {
            return Err(ToolError::Refused("a connected service is used with: use <service>.<tool> | {JSON arguments}".into()));
        };
        match serde_json::from_str::<Value>(arguments) {
            Ok(arguments) if arguments.is_object() => self.0.call(service, tool, arguments).await,
            _ => Err(ToolError::Refused("the arguments must be one JSON object, like {\"name\": \"value\"}".into())),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_call_names_one_service_and_one_tool() {
        assert_eq!(parse("github.create_issue | {\"title\": \"x | y\"}"), Some(("github", "create_issue", "{\"title\": \"x | y\"}")));
        assert_eq!(parse("crm.contacts.find"), Some(("crm", "contacts.find", "{}")));
        for bad in ["github", "Git Hub.x", "../x.y", "github.create issue", "github. | {}", ".tool"] {
            assert_eq!(parse(bad), None, "{bad}");
        }
    }

    #[test]
    fn a_service_address_keeps_its_token_private_on_the_way() {
        assert!(checked_url("https://mcp.example.com/mcp").is_ok());
        assert!(checked_url("http://127.0.0.1:9000/mcp").is_ok());
        for bad in ["http://mcp.example.com/mcp", "ftp://x.example", "not an address"] {
            assert!(checked_url(bad).is_err(), "{bad}");
        }
        let tokens = Tokens::parse([("GITHUB_ISSUES".to_string(), "t0ken-value".to_string()), ("EMPTY".to_string(), String::new())]);
        assert_eq!(tokens.0.keys().collect::<Vec<_>>(), ["github-issues"]);
        assert!(!format!("{tokens:?}").contains("t0ken-value"));
    }

    /// Many MCP servers answer with an event stream, say other things on it
    /// first, and leave it open afterwards.
    #[tokio::test]
    async fn a_service_that_answers_on_an_open_event_stream_is_heard() {
        use axum::body::{Body, Bytes};
        use axum::http::StatusCode;
        use axum::response::IntoResponse;
        use futures::StreamExt;

        // The number of the session the server knows. Any other is forgotten.
        static OPENED: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(0);
        use std::sync::atomic::Ordering::SeqCst;
        let server = axum::Router::new().route(
            "/mcp",
            axum::routing::post(|headers: axum::http::HeaderMap, axum::Json(msg): axum::Json<Value>| async move {
                if msg["method"] == "initialize" {
                    let session = format!("s{}", OPENED.fetch_add(1, SeqCst) + 1);
                    return ([("mcp-session-id", session)], axum::Json(json!({ "jsonrpc": "2.0", "id": msg["id"], "result": { "protocolVersion": PROTOCOL } }))).into_response();
                }
                if headers.get("mcp-session-id").and_then(|v| v.to_str().ok()) != Some(format!("s{}", OPENED.load(SeqCst)).as_str()) {
                    return StatusCode::NOT_FOUND.into_response();
                }
                let result = match msg["method"].as_str().unwrap_or_default() {
                    "tools/list" => json!({ "tools": [{ "name": "echo", "description": "Says it back", "inputSchema": { "type": "object", "properties": { "text": {} }, "required": ["text"] } }] }),
                    "tools/call" => json!({ "content": [{ "type": "text", "text": msg["params"]["arguments"]["text"] }] }),
                    _ => return StatusCode::ACCEPTED.into_response(),
                };
                let reply = json!({ "jsonrpc": "2.0", "id": msg["id"], "result": result }).to_string();
                // A notice first, the reply split across two writes with the line
                // endings a real server was seen to use, then silence.
                let (head, tail) = reply.split_at(reply.len() / 2);
                let parts = [": hello\n\nevent: message\ndata: {\"jsonrpc\":\"2.0\",\"method\":\"notifications/progress\"}\n\n".to_string(), format!("event: message\r\ndata: {head}"), format!("{tail}\r\n\r\n")];
                let said = futures::stream::iter(parts).then(|part| async move {
                    tokio::time::sleep(Duration::from_millis(20)).await;
                    Ok::<_, std::io::Error>(Bytes::from(part))
                });
                ([("content-type", "text/event-stream")], Body::from_stream(said.chain(futures::stream::pending()))).into_response()
            }),
        );
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let url = format!("http://{}/mcp", listener.local_addr().unwrap());
        tokio::spawn(async move { axum::serve(listener, server).await });

        let db = crate::open_db(":memory:").unwrap();
        let federation = crate::federation::Federation::open(db.clone(), "a.example", mycel_grant::KeyPair::generate()).await.unwrap();
        let services = Integrations::open(db.clone(), Tokens::default(), SignIns::open(db, Default::default()).await.unwrap(), federation).await.unwrap();
        let heard = tokio::time::timeout(Duration::from_secs(5), async {
            let connected = services.connect("streamer", &url, Kind::Mcp).await.unwrap();
            assert_eq!((connected.tools[0].name.as_str(), connected.tools[0].arguments.as_slice()), ("echo", ["text*".to_string()].as_slice()));
            // Asked for by name, a tool is kept; asked for one it lacks, nothing is saved.
            assert_eq!(services.connect_with("streamer", &url, Kind::Mcp, None, &["ec*".to_string()]).await.unwrap().only, ["ec*"]);
            assert!(services.connect_with("other", &url, Kind::Mcp, None, &["write_file".to_string()]).await.unwrap_err().to_string().contains("no tool with the names you gave"));
            assert!(services.connect_with("other", &url, Kind::Mcp, None, &["not a name".to_string()]).await.is_err());
            assert_eq!(services.list().len(), 1);
            // One session serves call after call.
            let opened = OPENED.load(SeqCst);
            assert_eq!(services.call("streamer", "echo", json!({ "text": "one" })).await.unwrap(), "one");
            assert_eq!(services.call("streamer", "echo", json!({ "text": "two" })).await.unwrap(), "two");
            assert_eq!(OPENED.load(SeqCst), opened + 1, "the second call opened nothing");
            // The service forgets it, as one does when it restarts: a new one is opened, once.
            OPENED.fetch_add(7, SeqCst);
            let heard = services.call("streamer", "echo", json!({ "text": "over the stream" })).await.unwrap();
            assert_eq!(OPENED.load(SeqCst), opened + 9);
            heard
        })
        .await
        .expect("the reply is taken as soon as it arrives, without waiting for the stream to end");
        assert_eq!(heard, "over the stream");
    }

    #[test]
    fn an_agent_is_told_the_fields_inside_an_argument_and_held_to_them() {
        let spec = json!({ "components": { "schemas": { "Payment": { "type": "object", "required": ["to"], "properties": { "to": { "type": "string" }, "amount": { "type": "number" } } } } }, "paths": { "/pay": { "post": { "operationId": "pay", "parameters": [{ "name": "day", "in": "query", "schema": { "type": "string" } }], "requestBody": { "required": true, "content": { "application/json": { "schema": { "$ref": "#/components/schemas/Payment" } } } } } } } });
        let pay = operations(&spec).remove(0);
        let told = pay.written();
        assert!(told.contains("body* {") && told.contains("to*") && told.contains("amount") && !told.contains("amount*") && told.contains("day"), "{told}");
        assert!(pay.misfit(&json!({ "body": "Pay 120 to Norlight" })).unwrap().contains("to*"));
        assert_eq!((pay.misfit(&json!({ "body": { "to": "x" }, "day": "today" })), pay.misfit(&json!({ "other": 1 }))), (None, None));
    }

    #[test]
    fn an_openapi_document_becomes_tools_and_requests_that_stay_on_its_host() {
        let spec: Value = yaml_serde::from_str(
            r##"
openapi: 3.0.0
servers: [{ url: /v2 }]
components:
  parameters:
    limit: { name: limit, in: query }
paths:
  /pets/{petId}:
    parameters: [{ name: petId, in: path, required: true }]
    get:
      operationId: getPet
      summary: "One pet,\n  by id"
      parameters: [{ $ref: "#/components/parameters/limit" }, { name: X-Trace, in: header }]
    delete: { summary: no id given }
  /pets:
    post: { operationId: add pet!, requestBody: { required: true } }
"##,
        )
        .unwrap();
        let tools = operations(&spec);
        let mut names: Vec<&str> = tools.iter().map(|t| t.name.as_str()).collect();
        names.sort_unstable();
        assert_eq!(names, ["add_pet", "delete_pets__petId", "getPet"]);
        let tool = |name: &str| tools.iter().find(|t| t.name == name).unwrap();
        let get = tool("getPet");
        assert_eq!((get.description.as_str(), &get.arguments), ("One pet, by id", &vec!["petId*".to_string(), "limit".to_string()]));
        assert_eq!(tool("add_pet").arguments, ["body*"]);

        let from = reqwest::Url::parse("https://api.example.com/docs/openapi.yaml").unwrap();
        let base = api_base(&spec, &from).unwrap();
        assert_eq!(base.as_str(), "https://api.example.com/v2");
        let http = get.http.as_ref().unwrap();
        let url = request_url(&base, http, &json!({ "petId": "a/b ?", "limit": 5, "other": "ignored" })).unwrap();
        assert_eq!(url.as_str(), "https://api.example.com/v2/pets/a%2Fb%20%3F?limit=5");
        // A value cannot leave its place in the path, and a required one cannot be left out.
        assert!(request_url(&base, http, &json!({ "petId": ".." })).is_err());
        assert!(request_url(&base, http, &json!({ "limit": 5 })).is_err());
        assert!(request_url(&base, http, &json!({ "petId": { "a": 1 } })).is_err());
        // A document cannot point requests, and the token with them, at another host.
        for elsewhere in ["https://evil.example/v2", "http://127.0.0.1:8080/", "//evil.example"] {
            assert!(api_base(&json!({ "servers": [{ "url": elsewhere }] }), &from).is_err(), "{elsewhere}");
        }
    }
}

//! An agent's terminal, solvers and browser on a machine of its own. `mycel-server
//! runner` runs there, executes that agent's commands and solves in the same
//! sandbox and drives its browser. The server sends each step only after its own
//! grant, policy and audit steps, and the runner checks the grant again:
//! the token alone runs nothing. Every call has to carry a grant chain
//! signed under the organization's key and the agent's proof for those
//! exact bytes, used once.

use std::collections::HashMap;
use std::sync::Arc;
use std::time::Duration;

use axum::body::Bytes;
use axum::extract::State;
use axum::http::{HeaderMap, StatusCode};
use axum::response::{IntoResponse, Response};
use axum::routing::post;
use axum::Router;
use serde::Deserialize;
use serde_json::json;

use mycel_core::{Capability, ResourcePattern};

use crate::auth;
use crate::authz::{Gate, WARRANT};
use crate::solvers::{SOLVER_RUN, Solvers};
use crate::state::org;
use crate::tool::{BROWSER_ACT, BROWSER_READ, BROWSER_SECRET, Browser, SHELL_EXEC, Sandbox, Shell, Step, Tool, ToolError};

const GRANTS: &str = "x-mycel-grants";
const PROOF: &str = "x-mycel-proof";

const MAX_COMMAND_BYTES: usize = 16 * 1024;

/// Agent names become directory names on the runner, so only names with
/// nothing a path could use are accepted.
pub(crate) fn plain_name(name: &str) -> bool {
    (1..=64).contains(&name.len()) && name.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-')
}

#[derive(Debug, Deserialize)]
struct Exec {
    agent: String,
    command: String,
}

#[derive(Deserialize)]
struct Browse {
    agent: String,
    step: Step,
}

/// A problem about files that are in the agent's directory already.
#[derive(Deserialize)]
struct Solving {
    agent: String,
    solver: String,
    problem: serde_json::Value,
}

#[derive(Deserialize)]
struct Retire {
    agent: String,
}

/// Cuts an agent off on this machine. It takes the token and no grant: it
/// can only take away, and the agent it is about has none worth showing.
async fn retire(State(machine): State<Machine>, axum::Json(body): axum::Json<Retire>) -> Response {
    if !plain_name(&body.agent) {
        return (StatusCode::BAD_REQUEST, "not an agent name").into_response();
    }
    machine.gate.revoke(&crate::agents::agent_id(&body.agent));
    // Written down, so a restart of this runner does not let the agent back in.
    let root = &machine.shell.root;
    let noted = std::fs::create_dir_all(root)
        .and_then(|()| std::fs::OpenOptions::new().create(true).append(true).open(root.join(RETIRED)))
        .and_then(|mut file| std::io::Write::write_all(&mut file, format!("{}\n", body.agent).as_bytes()));
    match noted {
        Ok(()) => StatusCode::NO_CONTENT.into_response(),
        Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, format!("{} is cut off until this runner restarts, but that could not be written down: {e}", body.agent)).into_response(),
    }
}

/// The agents this machine was told are retired, one name a line, beside
/// the agents' directories. No agent can write there: each sees only its own.
const RETIRED: &str = ".retired";

/// A request about a file in an agent's directory. `name` and `content`
/// (base64) put one there, `path` reads one, and neither lists them all.
#[derive(Deserialize)]
struct Files {
    agent: String,
    #[serde(default)]
    name: Option<String>,
    /// `attachments` or `downloads`. Left out, attachments.
    #[serde(default)]
    folder: Option<String>,
    #[serde(default)]
    content: Option<String>,
    #[serde(default)]
    path: Option<String>,
}

#[derive(Clone)]
struct Machine {
    shell: Arc<Shell>,
    browser: Option<Arc<Browser>>,
    solvers: Option<Arc<Solvers>>,
    gate: Arc<Gate>,
}

impl Machine {
    /// Lets a call through only if it carries a grant chain this
    /// organization signed, held by `agent`, that covers `action` on
    /// `resource`, with that agent's unused proof for exactly `body`.
    fn admit(&self, headers: &HeaderMap, body: &[u8], agent: &str, action: &str, resource: &str) -> Result<(), Response> {
        let refuse = |why: String| (StatusCode::FORBIDDEN, why).into_response();
        let header = |name| headers.get(name).and_then(|v| v.to_str().ok()).ok_or_else(|| refuse("this call carries no grant".into()));
        let chain: Vec<String> = header(GRANTS)?.split_whitespace().map(String::from).collect();
        let (Ok(action), Ok(resource)) = (Capability::parse(action), ResourcePattern::parse(resource)) else {
            return Err(refuse("this call names nothing a grant could cover".into()));
        };
        let request = self.gate.authorize(&chain, header(PROOF)?, &action, &resource, body).map_err(|reason| refuse(reason.describe().to_string()))?;
        if request.subject.to_string() != format!("spiffe://{}/agents/{agent}", org()) {
            return Err(refuse(format!("this grant is not {agent}'s")));
        }
        Ok(())
    }
}

fn reply(outcome: Result<String, ToolError>) -> Response {
    match outcome {
        Ok(output) => output.into_response(),
        Err(ToolError::Timeout) => (StatusCode::GATEWAY_TIMEOUT, "tool timed out").into_response(),
        Err(e) => (StatusCode::UNPROCESSABLE_ENTITY, e.to_string()).into_response(),
    }
}

async fn exec(State(machine): State<Machine>, headers: HeaderMap, raw: Bytes) -> Response {
    let Ok(body) = serde_json::from_slice::<Exec>(&raw) else {
        return (StatusCode::BAD_REQUEST, "not a command").into_response();
    };
    if !plain_name(&body.agent) || body.command.len() > MAX_COMMAND_BYTES {
        return (StatusCode::BAD_REQUEST, "not an agent name, or the command is too long").into_response();
    }
    if let Err(refused) = machine.admit(&headers, &raw, &body.agent, SHELL_EXEC, &format!("sandbox://{}/exec", body.agent)) {
        return refused;
    }
    reply(machine.shell.call(&body.agent, &body.command).await)
}

async fn solve(State(machine): State<Machine>, headers: HeaderMap, raw: Bytes) -> Response {
    let Ok(body) = serde_json::from_slice::<Solving>(&raw) else {
        return (StatusCode::BAD_REQUEST, "not a problem").into_response();
    };
    if !plain_name(&body.agent) || !plain_name(&body.solver) {
        return (StatusCode::BAD_REQUEST, "not an agent name, or not a solver's").into_response();
    }
    if let Err(refused) = machine.admit(&headers, &raw, &body.agent, SOLVER_RUN, &format!("solver://{}/{}", body.agent, body.solver)) {
        return refused;
    }
    match &machine.solvers {
        Some(solvers) => reply(solvers.for_agent(&machine.shell.root, &body.agent, &body.solver, &body.problem).await),
        None => reply(Err(ToolError::Refused("this machine has no solvers. Install the package in python/ there and set MYCEL_PYTHON".into()))),
    }
}

async fn browse(State(machine): State<Machine>, headers: HeaderMap, raw: Bytes) -> Response {
    let Ok(body) = serde_json::from_slice::<Browse>(&raw) else {
        return (StatusCode::BAD_REQUEST, "not a browser step").into_response();
    };
    if !plain_name(&body.agent) {
        return (StatusCode::BAD_REQUEST, "not an agent name").into_response();
    }
    // The same action and resource the server asked its policy about.
    let (action, resource) = match &body.step {
        Step::Open(url) => (BROWSER_READ, url.clone()),
        Step::Act(_) => (BROWSER_ACT, format!("browser://{}/page", body.agent)),
        Step::Fill { name, .. } => (BROWSER_SECRET, format!("secret://{name}")),
    };
    if let Err(refused) = machine.admit(&headers, &raw, &body.agent, action, &resource) {
        return refused;
    }
    match &machine.browser {
        Some(browser) => reply(browser.local(&body.agent, body.step).await),
        None => reply(Err(ToolError::Refused("this machine has no browser installed".into()))),
    }
}

/// Files in and out of an agent's directory. Whoever may run commands in
/// that directory may read and write its files, so the same grant is asked for.
async fn files(State(machine): State<Machine>, headers: HeaderMap, raw: Bytes) -> Response {
    use base64::Engine as _;
    let Ok(body) = serde_json::from_slice::<Files>(&raw) else {
        return (StatusCode::BAD_REQUEST, "not a file request").into_response();
    };
    if !plain_name(&body.agent) {
        return (StatusCode::BAD_REQUEST, "not an agent name").into_response();
    }
    if let Err(refused) = machine.admit(&headers, &raw, &body.agent, SHELL_EXEC, &format!("sandbox://{}/exec", body.agent)) {
        return refused;
    }
    let outcome = match (body.name, body.content, body.path) {
        (Some(name), Some(content), None) => match base64::engine::general_purpose::STANDARD.decode(content) {
            Ok(content) => {
                // Only the two folders files are put into, whatever was asked for.
                let folder = match body.folder.as_deref() {
                    Some(crate::tool::DOWNLOADS) => crate::tool::DOWNLOADS,
                    _ => crate::tool::ATTACHMENTS,
                };
                machine.shell.save(&body.agent, folder, &name, content).await.map(|()| Vec::new())
            }
            Err(_) => return (StatusCode::BAD_REQUEST, "the file is not base64").into_response(),
        },
        (None, None, Some(path)) => machine.shell.file(&body.agent, &path).await,
        (None, None, None) => machine.shell.files(&body.agent).await.map(|list| serde_json::to_vec(&list).unwrap_or_default()),
        _ => return (StatusCode::BAD_REQUEST, "not a file request").into_response(),
    };
    match outcome {
        Ok(bytes) => bytes.into_response(),
        Err(e) => (StatusCode::UNPROCESSABLE_ENTITY, e.to_string()).into_response(),
    }
}

/// What a runner can be asked to do, and so all its gate will accept.
pub fn capabilities() -> Vec<Capability> {
    [SHELL_EXEC, SOLVER_RUN, BROWSER_READ, BROWSER_ACT, BROWSER_SECRET].iter().filter_map(|c| Capability::parse(c).ok()).collect()
}

/// The runner's API, closed to anyone without the token, and to any call
/// `gate` does not find a grant for.
pub fn router(shell: Shell, browser: Option<Browser>, solvers: Option<Solvers>, token: String, gate: Gate) -> Router {
    for name in std::fs::read_to_string(shell.root.join(RETIRED)).unwrap_or_default().lines().filter(|name| plain_name(name)) {
        gate.revoke(&crate::agents::agent_id(name));
    }
    let machine = Machine { shell: Arc::new(shell), browser: browser.map(Arc::new), solvers: solvers.map(Arc::new), gate: Arc::new(gate) };
    let api = Router::new().route("/api/retire", post(retire)).route("/api/exec", post(exec)).route("/api/solve", post(solve)).route("/api/browser", post(browse)).route("/api/files", post(files).layer(axum::extract::DefaultBodyLimit::max(32 << 20)));
    auth::protect(api.with_state(machine), Some(token))
}

/// Runs the runner until it is stopped. It has no approval step of its own,
/// so it refuses to start without a token or without a working sandbox.
pub async fn serve() -> anyhow::Result<()> {
    let addr = std::env::var("MYCEL_ADDR").unwrap_or_else(|_| "127.0.0.1:4100".into());
    let Some(token) = std::env::var("MYCEL_TOKEN").ok().filter(|t| !t.is_empty()) else {
        anyhow::bail!("a runner needs MYCEL_TOKEN, the same value as the server's MYCEL_RUNNER_TOKEN. Generate one with: openssl rand -hex 32");
    };
    auth::check_exposure(&addr, Some(&token))?;
    let Ok(key) = std::env::var("MYCEL_TRUST_KEY") else {
        anyhow::bail!("a runner needs MYCEL_TRUST_KEY, the public key the server signs grants with. The server prints it when it starts");
    };
    // A second machine's clock is rarely within the server's five seconds.
    let gate = Gate::new(org(), &key, &capabilities(), 30).map_err(|e| anyhow::anyhow!("MYCEL_TRUST_KEY: {e}"))?;
    let sandbox = Sandbox::detect().await;
    if !matches!(sandbox, Sandbox::Bubblewrap) {
        anyhow::bail!("a runner only runs commands inside bubblewrap (bwrap), which did not start on this machine");
    }
    let root = std::env::var("MYCEL_RUNNER_DIR").unwrap_or_else(|_| "mycel-agents".into());
    let root = std::path::PathBuf::from(root);
    let browser = Browser::detect(root.clone()).await;
    let python = std::env::var("MYCEL_PYTHON").ok().filter(|p| !p.is_empty());
    let solvers = Solvers::detect(python.as_deref(), sandbox.clone(), root.clone()).await?;
    let shell = Shell { root, sandbox, quota_bytes: crate::tool::QUOTA_BYTES, runners: Runners::default() };
    let listener = tokio::net::TcpListener::bind(&addr).await?;
    let with = |has: bool| if has { "with" } else { "without" };
    tracing::info!("mycel runner listening on {addr}, {} a browser and {} solvers", with(browser.is_some()), with(solvers.is_some()));
    axum::serve(listener, router(shell, browser, solvers, token, gate)).await?;
    Ok(())
}

/// Which agents have a machine of their own, and how to reach it.
#[derive(Clone, Default)]
pub struct Runners {
    by_agent: HashMap<String, String>,
    token: String,
    client: reqwest::Client,
}

impl std::fmt::Debug for Runners {
    // The token stays out of logs.
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("Runners").field("by_agent", &self.by_agent).finish_non_exhaustive()
    }
}

impl Runners {
    /// `MYCEL_RUNNERS` is `agent=url` pairs separated by commas, and
    /// `MYCEL_RUNNER_TOKEN` the token those runners were started with.
    pub fn from_env() -> anyhow::Result<Self> {
        match std::env::var("MYCEL_RUNNERS").ok().filter(|s| !s.trim().is_empty()) {
            Some(spec) => Self::parse(&spec, &std::env::var("MYCEL_RUNNER_TOKEN").unwrap_or_default()),
            None => Ok(Self::default()),
        }
    }

    pub fn parse(spec: &str, token: &str) -> anyhow::Result<Self> {
        if token.len() < 24 {
            anyhow::bail!("MYCEL_RUNNERS needs MYCEL_RUNNER_TOKEN, at least 24 characters");
        }
        let mut by_agent = HashMap::new();
        for pair in spec.split(',').map(str::trim).filter(|p| !p.is_empty()) {
            let (agent, url) = pair.split_once('=').ok_or_else(|| anyhow::anyhow!("MYCEL_RUNNERS entry {pair:?} is not agent=url"))?;
            let parsed = reqwest::Url::parse(url).map_err(|e| anyhow::anyhow!("MYCEL_RUNNERS {url:?}: {e}"))?;
            // The token and every command travel on this link.
            let this_machine = matches!(parsed.host_str(), Some("127.0.0.1" | "localhost" | "[::1]"));
            if parsed.scheme() != "https" && !(parsed.scheme() == "http" && this_machine) {
                anyhow::bail!("MYCEL_RUNNERS {url:?} must be https, unless the runner is on this machine");
            }
            if !plain_name(agent) {
                anyhow::bail!("MYCEL_RUNNERS {agent:?} is not an agent name");
            }
            by_agent.insert(agent.to_string(), url.trim_end_matches('/').to_string());
        }
        let client = reqwest::Client::builder()
            // A browser step can take most of a minute on a slow page.
            .timeout(Duration::from_secs(60))
            // A redirect could carry the token to another host.
            .redirect(reqwest::redirect::Policy::none())
            .build()?;
        Ok(Self { by_agent, token: token.to_string(), client })
    }

    /// Every agent with a machine of its own, and that machine's address.
    pub fn machines(&self) -> &HashMap<String, String> {
        &self.by_agent
    }

    /// The address of `agent`'s own machine, if it has one.
    pub fn machine(&self, agent: &str) -> Option<&str> {
        self.by_agent.get(agent).map(String::as_str)
    }

    /// Tells `agent`'s own machine, if it has one, that it is retired.
    pub async fn retire(&self, agent: &str) -> Result<(), ToolError> {
        let Some(machine) = self.machine(agent) else { return Ok(()) };
        let response = self.client.post(format!("{machine}/api/retire")).bearer_auth(&self.token).json(&json!({ "agent": agent })).send().await?;
        match response.status().is_success() {
            true => Ok(()),
            false => Err(ToolError::Refused(format!("{agent}'s machine answered {}", response.status()))),
        }
    }

    pub async fn exec(&self, machine: &str, agent: &str, command: &str) -> Result<String, ToolError> {
        let output = self.post(machine, "exec", agent, json!({ "agent": agent, "command": command })).await?;
        Ok(String::from_utf8_lossy(&output).into_owned())
    }

    /// What `Solve` gives an agent, from a solve on its own machine.
    pub async fn solve(&self, machine: &str, agent: &str, solver: &str, problem: &serde_json::Value) -> Result<String, ToolError> {
        let output = self.post(machine, "solve", agent, json!({ "agent": agent, "solver": solver, "problem": problem })).await?;
        Ok(String::from_utf8_lossy(&output).into_owned())
    }

    pub async fn browser(&self, machine: &str, agent: &str, step: &Step) -> Result<String, ToolError> {
        let output = self.post(machine, "browser", agent, json!({ "agent": agent, "step": step })).await?;
        Ok(String::from_utf8_lossy(&output).into_owned())
    }

    pub async fn put(&self, machine: &str, agent: &str, folder: &str, name: &str, content: &[u8]) -> Result<(), ToolError> {
        use base64::Engine as _;
        let content = base64::engine::general_purpose::STANDARD.encode(content);
        self.post(machine, "files", agent, json!({ "agent": agent, "folder": folder, "name": name, "content": content })).await.map(|_| ())
    }

    pub async fn files(&self, machine: &str, agent: &str) -> Result<Vec<crate::tool::FileEntry>, ToolError> {
        let list = self.post(machine, "files", agent, json!({ "agent": agent })).await?;
        serde_json::from_slice(&list).map_err(|_| ToolError::Refused(format!("{agent}'s machine sent a file list that cannot be read")))
    }

    pub async fn file(&self, machine: &str, agent: &str, path: &str) -> Result<Vec<u8>, ToolError> {
        self.post(machine, "files", agent, json!({ "agent": agent, "path": path })).await
    }

    async fn post(&self, machine: &str, call: &str, agent: &str, body: serde_json::Value) -> Result<Vec<u8>, ToolError> {
        // The proof is for these exact bytes, so they are what gets sent.
        let body = body.to_string();
        let shown = WARRANT.try_with(|held| held.prove(org(), body.as_bytes()).map(|proof| (held.chain.join(" "), proof)));
        let Ok(Ok((grants, proof))) = shown else {
            return Err(ToolError::Refused(format!("{agent}'s machine only takes a call that carries the agent's grant, and this one has none")));
        };
        let request = self.client.post(format!("{machine}/api/{call}")).bearer_auth(&self.token);
        let request = request.header(GRANTS, grants).header(PROOF, proof).header("content-type", "application/json");
        // The machine ends a solve by itself, and it may have to wait its turn.
        let request = if call == "solve" { request.timeout(2 * crate::solvers::TIMEOUT) } else { request };
        let response = request.body(body).send().await?;
        let status = response.status();
        let answer = response.bytes().await?.to_vec();
        match status {
            _ if status.is_success() => Ok(answer),
            StatusCode::GATEWAY_TIMEOUT => Err(ToolError::Timeout),
            _ => Err(ToolError::Refused(format!("{agent}'s machine answered {status}: {}", String::from_utf8_lossy(&answer)))),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::Runners;

    const TOKEN: &str = "0123456789abcdef01234567";

    #[test]
    fn a_runner_address_must_be_private_to_the_link_it_travels_on() {
        let runners = Runners::parse("worker-1=https://a.example:4100/, worker-2=http://127.0.0.1:4100", TOKEN).unwrap();
        assert_eq!(runners.machine("worker-1"), Some("https://a.example:4100"));
        assert_eq!(runners.machine("worker-2"), Some("http://127.0.0.1:4100"));
        assert_eq!(runners.machine("worker-3"), None);
        for bad in ["worker-1=http://a.example:4100", "worker-1", "../x=https://a.example", "worker-1=ftp://a.example"] {
            assert!(Runners::parse(bad, TOKEN).is_err(), "{bad}");
        }
        assert!(Runners::parse("worker-1=https://a.example", "short").is_err());
        assert!(!format!("{runners:?}").contains(TOKEN));
    }
}

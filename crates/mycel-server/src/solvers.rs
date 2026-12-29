//! The solvers in `python/`: optimization, reconciliation and scheduling
//! whose answers are checked by separate code. They are a Python program, so
//! each solve runs as one, in the sandbox agents' commands run in: no
//! network, and only its own files. Agents reach them with the `solve` tool,
//! under the same grant, policy and audit steps as any call. A person or
//! another agent reaches them through `/api/solves` and `/mcp`.

use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::sync::{Arc, Mutex, PoisonError};
use std::time::Duration;

use async_trait::async_trait;
use base64::Engine as _;
use chrono::Utc;
use mycel_audit::AuditRecord;
use mycel_core::Outcome;
use rusqlite::OptionalExtension;
use serde::Deserialize;
use serde_json::{Value, json};
use tokio::io::{AsyncBufReadExt, AsyncReadExt, BufReader};
use tokio::sync::{Notify, Semaphore};
use tokio::task::AbortHandle;
use uuid::Uuid;

use crate::state::{AppState, org};
use crate::tool::{Sandbox, Shell, Tool, ToolError, bwrap_with, plain_file_name};

pub const SOLVER_RUN: &str = "solver.run";
/// How long one solve may take, and what the solver is told to aim for.
pub(crate) const TIMEOUT: Duration = Duration::from_secs(180);
const ROUND_SECONDS: &str = "45";
/// 20 minutes of processor time over all threads, 8 GB of address space,
/// 256 processes and 100 MB per file.
const LIMITS: &str = "ulimit -t 1200; ulimit -v 8388608; ulimit -p 256; ulimit -f 204800";
const AT_ONCE: usize = 2;
pub const MAX_FILES: usize = 50;
pub const MAX_BYTES: usize = 24 << 20;
const MAX_PROBLEM_BYTES: usize = 64 * 1024;
const MAX_STEPS: usize = 500;
/// The file that keeps what a solve was asked.
const REQUEST: &str = "request.json";

/// Prints what the server needs to know to run mycel's solvers later: the
/// interpreter and the folders it loads code from. No solver is loaded here.
const PROBE: &str = "import json, os, sys\n\
from mycel.core import installed_root, solver_roots\n\
paths = [p for p in sys.path if os.path.isdir(p) and not p.startswith(('/usr/', '/lib/'))]\n\
print(json.dumps({'python': sys.executable, 'prefix': sys.prefix, 'paths': paths, 'home': str(installed_root().parent), 'roots': [str(r) for r in solver_roots()]}))";
/// Prints the solvers there are. That runs their code, so it happens in the sandbox.
const LIST: &str = "import json\nfrom mycel.core import listing\nfound = listing()\nprint()\nprint(json.dumps(found))";
/// How long the solvers may take to load.
const LOAD: Duration = Duration::from_secs(60);
const MAX_WRITTEN_BYTES: usize = 5 << 18;

#[derive(Debug, Deserialize)]
struct Probe {
    python: String,
    prefix: String,
    paths: Vec<String>,
    /// Where `mycel install` keeps its solvers, and every folder of solvers
    /// besides the ones in the package.
    home: String,
    roots: Vec<String>,
    #[serde(default)]
    solvers: Vec<Value>,
}

/// A solve on its way: the steps it has finished, and how to end it.
#[derive(Debug)]
struct Running {
    steps: Arc<Mutex<Vec<Value>>>,
    task: AbortHandle,
}

#[derive(Debug)]
pub struct Solvers {
    /// The Python the operator chose, if they did.
    chosen: Option<String>,
    probe: Mutex<Arc<Probe>>,
    /// Solvers saved here: flows, which are data, and ones with code written in the web app.
    flows: PathBuf,
    /// One change to them at a time.
    changing: tokio::sync::Mutex<()>,
    sandbox: Sandbox,
    /// Where solves that belong to no agent keep their files.
    root: PathBuf,
    slots: Semaphore,
    running: Mutex<HashMap<String, Running>>,
    /// Rung when the operator stops everything.
    stop: Notify,
}

fn held<T>(lock: &Mutex<T>) -> std::sync::MutexGuard<'_, T> {
    lock.lock().unwrap_or_else(PoisonError::into_inner)
}

impl Solvers {
    /// Finds the Python that has mycel. `python` is the operator's choice, and
    /// one that does not work is an error. With none given, `python3` is
    /// tried and its absence only means that there are no solvers.
    pub async fn detect(python: Option<&str>, sandbox: Sandbox, root: PathBuf) -> anyhow::Result<Option<Self>> {
        let flows = std::path::absolute(format!("{}-flows", root.display()))?;
        match (Self::look(python, &flows, &sandbox).await, python) {
            (Ok(probe), _) => Ok(Some(Self { chosen: python.map(String::from), probe: Mutex::new(Arc::new(probe)), flows, changing: Default::default(), sandbox, root, slots: Semaphore::new(AT_ONCE), running: Mutex::default(), stop: Notify::new() })),
            (Err(why), Some(python)) => anyhow::bail!("MYCEL_PYTHON={python} cannot run mycel's solvers: {why}"),
            (Err(_), None) => Ok(None),
        }
    }

    /// Asks Python which solvers there are, the ones in `flows` included.
    async fn look(python: Option<&str>, flows: &Path, sandbox: &Sandbox) -> Result<Probe, String> {
        let roots = std::env::join_paths(std::env::var_os("MYCEL_SOLVERS").iter().flat_map(std::env::split_paths).chain([flows.to_path_buf()])).map_err(|e| e.to_string())?;
        // Started away from the server's directory: Python would load code from it.
        let output = tokio::process::Command::new(python.unwrap_or("python3")).args(["-c", PROBE]).env("MYCEL_SOLVERS", roots).current_dir("/").stdin(Stdio::null()).output().await;
        let mut probe = match output {
            Ok(o) if o.status.success() => serde_json::from_slice::<Probe>(&o.stdout).map_err(|e| e.to_string())?,
            Ok(o) => return Err(String::from_utf8_lossy(&o.stderr).lines().last().unwrap_or("it failed").to_string()),
            Err(e) => return Err(e.to_string()),
        };
        if matches!(sandbox, Sandbox::Unavailable(_)) {
            return Ok(probe); // nothing could run them
        }
        let dir = std::env::temp_dir().join(format!("mycel-list-{}", Uuid::now_v7()));
        tokio::fs::create_dir(&dir).await.map_err(|e| e.to_string())?;
        let listed = match command(&probe, sandbox, &dir, &["-c", LIST].map(String::from)) {
            Ok(mut cmd) => tokio::time::timeout(LOAD, cmd.output()).await,
            Err(e) => return Err(e.to_string()),
        };
        let _ = tokio::fs::remove_dir_all(&dir).await;
        let listed = listed.map_err(|_| "its solvers took too long to load")?.map_err(|e| e.to_string())?;
        // A solver may print while it loads. The list is the last line.
        probe.solvers = match String::from_utf8_lossy(&listed.stdout).lines().last().map(serde_json::from_str) {
            Some(Ok(solvers)) if listed.status.success() => solvers,
            _ => return Err(String::from_utf8_lossy(&listed.stderr).lines().last().unwrap_or("its solvers could not be listed").to_string()),
        };
        for solver in &mut probe.solvers {
            let kept = solver["name"].as_str().map(|name| flows.join(name)).filter(|dir| dir.is_dir());
            solver["written_here"] = kept.as_ref().is_some_and(|dir| dir.join("solver.py").is_file()).into();
            solver["saved_here"] = kept.is_some().into();
        }
        Ok(probe)
    }

    fn probe(&self) -> Arc<Probe> {
        held(&self.probe).clone()
    }

    pub fn list(&self) -> Vec<Value> {
        self.probe().solvers.clone()
    }

    /// Those that can run here: nothing they need is missing.
    fn ready(&self) -> Vec<Value> {
        self.probe().solvers.iter().filter(|s| s["missing"].is_null()).cloned().collect()
    }

    fn known(&self, name: &str) -> bool {
        self.probe().solvers.iter().any(|s| s["missing"].is_null() && s["name"] == name)
    }

    /// Saves a flow under its name, new or in place of an older one. Python
    /// checks it in the sandbox first. `Err` is a message for the caller.
    async fn save_flow(&self, name: &str, definition: &Value) -> Result<(), String> {
        let text = definition.to_string();
        if definition["name"] != name || !crate::runner::plain_name(name) || text.len() > MAX_PROBLEM_BYTES {
            return Err("a flow is a JSON object of at most 64 KB, with the name it is saved under".into());
        }
        let _alone = self.changing.lock().await;
        let failed = |e: std::io::Error| e.to_string();
        tokio::fs::create_dir_all(&self.flows).await.map_err(failed)?;
        let file = format!(".flow-{}.json", Uuid::now_v7());
        tokio::fs::write(self.flows.join(&file), text).await.map_err(failed)?;
        let done = self.python(&self.flows, &["-m", "mycel", "flow", &file, "--to", "."].map(String::from), None).await;
        let _ = tokio::fs::remove_file(self.flows.join(&file)).await;
        done.map_err(|e| e.to_string().trim_start_matches("refused: ").trim_start_matches("the solver stopped: ").to_string())?;
        self.look_again().await
    }

    /// Saves a solver with its code, new or in place of an older one. It is
    /// written and loaded once in the sandbox, in a folder of its own, and
    /// takes its place only if the solvers can still be listed with it.
    async fn save_written(&self, name: &str, definition: &Value) -> Result<(), String> {
        let text = definition.to_string();
        if definition["manifest"]["name"] != name || !crate::runner::plain_name(name) || text.len() > MAX_WRITTEN_BYTES {
            return Err("a solver is a JSON object of at most 1 MB, with the name it is saved under".into());
        }
        let _alone = self.changing.lock().await;
        let failed = |e: std::io::Error| e.to_string();
        tokio::fs::create_dir_all(&self.flows).await.map_err(failed)?;
        if !self.probe().roots.iter().any(|r| Path::new(r) == self.flows) {
            self.look_again().await?; // the first one saved: the sandbox does not show the folder yet
        }
        let draft = self.flows.join(format!(".draft-{}", Uuid::now_v7()));
        tokio::fs::create_dir(&draft).await.map_err(failed)?;
        let done = self.placed(name, text, &draft).await;
        let _ = tokio::fs::remove_dir_all(&draft).await;
        done
    }

    async fn placed(&self, name: &str, text: String, draft: &Path) -> Result<(), String> {
        let failed = |e: std::io::Error| e.to_string();
        tokio::fs::write(draft.join("draft.json"), text).await.map_err(failed)?;
        let beside = self.flows.display().to_string();
        let args = ["-m", "mycel", "write", "draft.json", "--to", "new", "--beside", &beside].map(String::from);
        let done = tokio::time::timeout(LOAD, self.python(draft, &args, None)).await.map_err(|_| "it took too long to load")?;
        done.map_err(|e| e.to_string().trim_start_matches("refused: ").trim_start_matches("the solver stopped: ").to_string())?;
        let (new, old, place) = (draft.join("new").join(name), draft.join("old"), self.flows.join(name));
        // Its code ran in there, so what it left is looked at before it is moved. A link could lead out.
        if !plain_tree(&new).map_err(failed)? {
            return Err("it left something other than plain files".into());
        }
        let had = place.is_dir();
        if had {
            tokio::fs::rename(&place, &old).await.map_err(failed)?;
        }
        let moved = tokio::fs::rename(&new, &place).await.map_err(failed);
        let Err(why) = (match moved {
            Ok(()) => self.look_again().await,
            Err(e) => Err(e),
        }) else {
            return Ok(());
        };
        let _ = tokio::fs::remove_dir_all(&place).await;
        if had {
            tokio::fs::rename(&old, &place).await.map_err(failed)?;
        }
        let _ = self.look_again().await;
        Err(why)
    }

    async fn remove_flow(&self, name: &str) -> Result<(), String> {
        let _alone = self.changing.lock().await;
        // Only what was saved here, never a solver that was installed.
        if !crate::runner::plain_name(name) || !self.flows.join(name).join("solver.yaml").is_file() {
            return Err("no solver with that name was saved here".into());
        }
        tokio::fs::remove_dir_all(self.flows.join(name)).await.map_err(|e| e.to_string())?;
        self.look_again().await
    }

    async fn look_again(&self) -> Result<(), String> {
        let found = Self::look(self.chosen.as_deref(), &self.flows, &self.sandbox).await?;
        *held(&self.probe) = Arc::new(found);
        Ok(())
    }

    /// Ends every solve now, the ones agents started included.
    pub fn stop_all(&self) {
        self.stop.notify_waiters();
    }

    /// Solves `problem` with its files taken from `dir`, and returns the
    /// result. The full run is kept in `dir`, in `solves/<id>`.
    /// `steps` is filled in as the solver finishes each one.
    async fn run(&self, dir: &Path, id: &str, name: &str, problem: &Value, steps: &Mutex<Vec<Value>>) -> Result<Value, ToolError> {
        if !self.known(name) {
            let ready = self.ready();
            let names: Vec<&str> = ready.iter().filter_map(|s| s["name"].as_str()).collect();
            return Err(ToolError::Refused(format!("there is no solver called {name:?}; there are {}", names.join(", "))));
        }
        let text = problem.to_string();
        if !problem.is_object() || text.len() > MAX_PROBLEM_BYTES {
            return Err(ToolError::Refused(format!("a problem is a JSON object of at most {} KB", MAX_PROBLEM_BYTES >> 10)));
        }
        let _slot = tokio::select! {
            slot = self.slots.acquire() => slot.map_err(std::io::Error::other)?,
            () = self.stop.notified() => return Err(ToolError::Refused("stopped by the operator".into())),
        };
        // A fresh random name opened as new: an agent cannot have left a link there.
        let file = format!(".problem-{id}.json");
        let mut handle = tokio::fs::OpenOptions::new().write(true).create_new(true).open(dir.join(&file)).await?;
        tokio::io::AsyncWriteExt::write_all(&mut handle, text.as_bytes()).await?;
        tokio::io::AsyncWriteExt::flush(&mut handle).await?;
        let args = ["-m", "mycel", "solve", name, "--config", &file, "--json", "--progress", "--time-limit", ROUND_SECONDS, "--out", &format!("solves/{id}")].map(String::from);
        let done = self.python(dir, &args, Some(steps)).await;
        let _ = tokio::fs::remove_file(dir.join(&file)).await;
        serde_json::from_slice(&done?).map_err(|e| ToolError::Io(std::io::Error::other(e)))
    }

    /// Solves a problem about files in `agent`'s directory under `root`, and
    /// returns what the agent gets to read of the result.
    pub(crate) async fn for_agent(&self, root: &Path, agent: &str, name: &str, problem: &Value) -> Result<String, ToolError> {
        let dir = root.join(agent);
        tokio::fs::create_dir_all(&dir).await?;
        let id = Uuid::now_v7().to_string();
        let result = self.run(&dir, &id, name, problem, &Mutex::default()).await?;
        Ok(crate::tool::clip(&digest(&result, &id).to_string()))
    }

    /// Runs mycel's Python in the sandbox and returns what it printed. It ends
    /// with 0 for a solution that passed its checks and 2 for any other
    /// verdict; anything else is an error.
    async fn python(&self, dir: &Path, args: &[String], steps: Option<&Mutex<Vec<Value>>>) -> Result<Vec<u8>, ToolError> {
        let mut child = command(&self.probe(), &self.sandbox, dir, args)?.spawn()?;
        let (mut stdout, stderr) = (child.stdout.take().expect("piped"), child.stderr.take().expect("piped"));
        let mut printed = Vec::new();
        let work = async {
            // Steps arrive one JSON line each. The last other line says what went wrong.
            let listen = async {
                let (mut lines, mut last) = (BufReader::new(stderr).lines(), String::new());
                while let Some(line) = lines.next_line().await? {
                    match (steps, serde_json::from_str::<Value>(&line)) {
                        (Some(steps), Ok(step)) if step["step"].is_string() => {
                            let mut steps = held(steps);
                            if steps.len() < MAX_STEPS {
                                steps.push(step);
                            }
                        }
                        _ => last = line,
                    }
                }
                Ok::<_, std::io::Error>(last)
            };
            let (read, last) = tokio::join!(stdout.read_to_end(&mut printed), listen);
            read?;
            Ok::<_, std::io::Error>((child.wait().await?, last?))
        };
        let (status, last) = tokio::select! {
            done = tokio::time::timeout(TIMEOUT, work) => done.map_err(|_| ToolError::Timeout)??,
            () = self.stop.notified() => return Err(ToolError::Refused("stopped by the operator".into())),
        };
        match status.code() {
            Some(0 | 2) => Ok(printed),
            _ => Err(ToolError::Refused(format!("the solver stopped: {}", crate::tool::clip(if last.is_empty() { "no reason given" } else { &last })))),
        }
    }
}

/// Python in the sandbox, with the solvers to read and `dir` to write.
fn command(probe: &Probe, sandbox: &Sandbox, dir: &Path, args: &[String]) -> Result<tokio::process::Command, ToolError> {
    let quoted = |s: &str| format!("'{}'", s.replace('\'', r"'\''"));
    let line = std::iter::once(&probe.python).chain(args).map(|a| quoted(a)).collect::<Vec<_>>().join(" ");
    // One thread for matrix work: the searches below it use their own.
    let paths = probe.paths.join(":");
    let roots = probe.roots.join(":");
    let env = [("PYTHONPATH", paths.as_str()), ("MYCEL_HOME", probe.home.as_str()), ("MYCEL_SOLVERS", roots.as_str()), ("PYTHONDONTWRITEBYTECODE", "1"), ("PYTHONSAFEPATH", "1"), ("OPENBLAS_NUM_THREADS", "1")];
    let mut cmd = match sandbox {
        Sandbox::Bubblewrap => {
            let code: Vec<&str> = std::iter::once(&probe.prefix).chain(&probe.paths).chain(&probe.roots).map(String::as_str).filter(|p| !Path::new("/usr").starts_with(p)).collect();
            bwrap_with(dir, &code, &env, &format!("{LIMITS}\nexec {line}"))
        }
        Sandbox::None => {
            let mut cmd = tokio::process::Command::new("sh");
            cmd.arg("-c").arg(format!("{LIMITS}\nexec {line}")).env_clear().env("PATH", "/usr/bin:/bin").envs(env).current_dir(dir);
            cmd
        }
        Sandbox::Unavailable(why) => return Err(ToolError::Refused(why.clone())),
    };
    cmd.kill_on_drop(true).stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped());
    Ok(cmd)
}

/// Whether a folder holds nothing but folders and plain files.
fn plain_tree(dir: &Path) -> std::io::Result<bool> {
    for entry in std::fs::read_dir(dir)? {
        let entry = entry?;
        let kind = entry.file_type()?;
        if !(kind.is_file() || kind.is_dir() && plain_tree(&entry.path())?) {
            return Ok(false);
        }
    }
    Ok(true)
}

/// What an agent, or the model reading for it, needs from a result: the
/// verdict, the numbers and every check. The solution itself is in the file.
fn digest(result: &Value, id: &str) -> Value {
    let checks: Vec<Value> = result["verification"].as_array().into_iter().flatten().map(|c| json!({ "check": c["name"], "passed": c["passed"], "detail": c["detail"] })).collect();
    let findings: Vec<Value> = result["findings"].as_array().into_iter().flatten().take(12).map(|f| json!(format!("[{}] {}", f["status"].as_str().unwrap_or_default(), f["text"].as_str().unwrap_or_default()))).collect();
    let mut out = json!({ "status": result["status"], "summary": result["summary"], "metrics": result["metrics"], "baseline": result["baseline"], "checks": checks, "findings": findings, "full_result": format!("solves/{id}/result.json") });
    if result["questions"].as_array().is_some_and(|q| !q.is_empty()) {
        out["questions"] = result["questions"].clone();
    }
    out
}

/// The `solve` tool: an agent's own files, solved in its own directory.
#[derive(Debug)]
pub struct Solve {
    pub solvers: Arc<Solvers>,
    pub shell: Arc<Shell>,
}

/// `<solver> | {problem}` as its two parts.
pub fn parse(call: &str) -> Option<(&str, &str)> {
    let (name, problem) = call.split_once('|')?;
    let (name, problem) = (name.trim(), problem.trim());
    let plain = !name.is_empty() && name.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-');
    (plain && problem.starts_with('{')).then_some((name, problem))
}

#[async_trait]
impl Tool for Solve {
    fn capability(&self) -> &'static str {
        SOLVER_RUN
    }
    fn description(&self) -> &'static str {
        "checked solvers for optimization, reconciliation and scheduling"
    }
    fn usage(&self) -> String {
        let each: Vec<String> = self
            .solvers
            .ready()
            .iter()
            .map(|s| {
                let files: Vec<String> = s["datasets"].as_object().into_iter().flatten().map(|(role, d)| {
                    let columns = |kind: &str| d[kind].as_array().into_iter().flatten().filter_map(Value::as_str).collect::<Vec<_>>().join(", ");
                    let may = Some(columns("optional_columns")).filter(|c| !c.is_empty()).map(|c| format!("; if you have them {c}")).unwrap_or_default();
                    let optional = if d["required"] == false { "optional " } else { "" };
                    format!("{optional}{role} ({}{may})", columns("columns"))
                }).collect();
                let limits: Vec<String> = s["constraints"].as_object().into_iter().flatten().map(|(name, about)| {
                    let sign = ["<=", ">=", "=="].into_iter().find(|sign| about.as_str().is_some_and(|a| a.contains(&format!("`{sign}`"))));
                    format!("{name} {}", sign.unwrap_or(">="))
                }).collect();
                let settings: Vec<&str> = s["parameters"].as_object().into_iter().flatten().map(|(name, _)| name.as_str()).collect();
                format!("{} [{} Files: {}. Constraints: {}. Parameters: {}. {}]", s["name"].as_str().unwrap_or_default(), s["summary"].as_str().unwrap_or_default(), files.join(", "), limits.join(", "), settings.join(", "), s["agent_brief"].as_str().unwrap_or_default())
            })
            .collect();
        format!(
            "`solve <solver> | {{\"datasets\": {{\"<role>\": \"<file in your directory>\"}}, \"constraints\": [\"<name> >= <number>\"], \"parameters\": {{\"<name>\": <value>}}}}` on one line, to work a problem out with a tested algorithm that checks its own answer, which is better than doing it by hand or in your own script. The solvers are {}",
            each.join(" ")
        )
    }
    fn providers(&self) -> &'static [&'static str] {
        &["solvers"]
    }
    fn scope(&self, agent: Option<&str>) -> String {
        match agent {
            Some(name) => format!("solver://{name}/*"),
            None => "solver://*".into(),
        }
    }
    fn resource(&self, agent: &str, input: &str) -> String {
        format!("solver://{agent}/{}", parse(input).map_or("", |(name, _)| name))
    }

    async fn call(&self, agent: &str, input: &str) -> Result<String, ToolError> {
        let Some((name, problem)) = parse(input) else {
            return Err(ToolError::Refused("write it as: solve <solver> | {problem as JSON}".into()));
        };
        let problem: Value = serde_json::from_str(problem).map_err(|e| ToolError::Refused(format!("the problem is not valid JSON: {e}")))?;
        // An agent's files are on its own machine if it has one, so it solves there.
        match self.shell.runners.machine(agent) {
            Some(machine) => tokio::select! {
                done = self.shell.runners.solve(machine, agent, name, &problem) => done,
                () = self.solvers.stop.notified() => Err(ToolError::Refused("stopped by the operator".into())),
            },
            None => self.solvers.for_agent(&self.shell.root, agent, name, &problem).await,
        }
    }
}

/* ───────────────────────── Solves of their own ───────────────────────── */

/// A problem from the operator or another agent, with its files.
#[derive(Debug)]
pub struct Request {
    pub solver: String,
    /// As in a problem file. A dataset names one of `files`, or a list of
    /// them for a role that takes a folder.
    pub problem: Value,
    pub files: Vec<(String, Vec<u8>)>,
}

/// Puts the files in place and points the problem at them.
fn unpack(dir: &Path, request: &mut Request) -> Result<(), String> {
    if request.files.len() > MAX_FILES || request.files.iter().map(|(_, c)| c.len()).sum::<usize>() > MAX_BYTES {
        return Err(format!("a problem takes at most {MAX_FILES} files and {} MB", MAX_BYTES >> 20));
    }
    let find = |name: &Value| -> Result<&(String, Vec<u8>), String> {
        let name = name.as_str().unwrap_or_default();
        let file = request.files.iter().find(|(n, _)| n == name).ok_or_else(|| format!("no file called {name:?} was sent"))?;
        if plain_file_name(name) { Ok(file) } else { Err(format!("{name:?} is not a plain file name")) }
    };
    let mut placed = serde_json::Map::new();
    for (role, wanted) in request.problem["datasets"].as_object().ok_or("name the datasets, as a role and its file")? {
        if !role.bytes().all(|b| b.is_ascii_lowercase() || b == b'_') || role.is_empty() {
            return Err(format!("{role:?} is not a dataset role"));
        }
        let (folder, names) = match wanted {
            Value::Array(names) => (dir.join(role), names.clone()),
            one => (dir.to_path_buf(), vec![one.clone()]),
        };
        std::fs::create_dir_all(&folder).map_err(|e| e.to_string())?;
        for name in &names {
            let (name, content) = find(name)?;
            std::fs::write(folder.join(name), content).map_err(|e| e.to_string())?;
        }
        placed.insert(role.clone(), if wanted.is_array() { role.clone().into() } else { wanted.clone() });
    }
    request.problem["datasets"] = placed.into();
    Ok(())
}

/// Starts a solve and returns its id. `Err` is a message for the caller.
pub async fn start(state: &Arc<AppState>, mut request: Request) -> Result<String, String> {
    let solvers = state.solvers.clone().ok_or("this server has no solvers. Install the package in python/ and set MYCEL_PYTHON")?;
    state.ensure_running().map_err(|e| e.to_string())?;
    if !solvers.known(&request.solver) {
        return Err(format!("there is no solver called {:?}", request.solver));
    }
    let id = Uuid::now_v7().to_string();
    let dir = solvers.root.join(&id);
    let placed = {
        let dir = dir.clone();
        tokio::task::spawn_blocking(move || {
            std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
            let done = unpack(&dir, &mut request);
            if done.is_err() {
                let _ = std::fs::remove_dir_all(&dir);
            }
            done.map(|()| request)
        })
        .await
        .map_err(|e| e.to_string())?
    };
    let request = placed?;
    // Kept beside the files, so the same problem can be opened again.
    let kept = json!({ "solver": request.solver, "problem": request.problem }).to_string();
    tokio::fs::write(dir.join(REQUEST), kept).await.map_err(|e| e.to_string())?;
    let record = AuditRecord {
        organization: Some(org().into()),
        action: Some(SOLVER_RUN.into()),
        resource: Some(format!("solver://operator/{}", request.solver)),
        decision: Some(Outcome::Allow),
        purpose: Some(id.clone()),
        ..AuditRecord::new("solver.started")
    };
    let log = state.audit.clone();
    tokio::task::spawn_blocking(move || log.append(record)).await.map_err(|e| e.to_string())?.map_err(|e| e.to_string())?;
    let row = (id.clone(), request.solver.clone(), request.problem["objective"].as_str().unwrap_or_default().to_string(), Utc::now().to_rfc3339());
    state.db.run(move |conn| conn.execute("INSERT INTO solves (id, solver, objective, status, created_at) VALUES (?1, ?2, ?3, 'running', ?4)", row)).await.map_err(|e| e.to_string())?;

    let (state, solve, steps) = (state.clone(), id.clone(), Arc::new(Mutex::default()));
    let shared = solvers.clone();
    // Held until the entry is in, so that a quick solve cannot look for it before that.
    let mut running = held(&shared.running);
    let mine = steps.clone();
    let task = tokio::spawn(async move {
        let (status, result, error) = match solvers.run(&dir, &solve, &request.solver, &request.problem, &mine).await {
            Ok(result) => (result["status"].as_str().unwrap_or("failed").to_string(), Some(result.to_string()), None),
            Err(e) => ("failed".to_string(), None, Some(e.to_string())),
        };
        let row = (status, result, error, Utc::now().to_rfc3339(), solve.clone());
        if let Err(e) = state.db.run(move |conn| conn.execute("UPDATE solves SET status = ?1, result = ?2, error = ?3, finished_at = ?4 WHERE id = ?5 AND status = 'running'", row)).await {
            tracing::error!(%solve, error = %e, "could not save a solve");
        }
        held(&solvers.running).remove(&solve);
    });
    running.insert(id.clone(), Running { steps, task: task.abort_handle() });
    Ok(id)
}

/// Ends one running solve. False when it is not running.
pub async fn cancel(state: &AppState, id: &str) -> anyhow::Result<bool> {
    let Some(solve) = state.solvers.as_ref().and_then(|s| held(&s.running).remove(id)) else { return Ok(false) };
    // Dropping the task drops its process, and the sandbox goes with it.
    solve.task.abort();
    let row = (Utc::now().to_rfc3339(), id.to_string());
    state.db.run(move |conn| conn.execute("UPDATE solves SET status = 'cancelled', finished_at = ?1 WHERE id = ?2 AND status = 'running'", row)).await?;
    Ok(true)
}

/// Where a finished solve keeps its files. `Err` is a message for the caller.
async fn folder(state: &AppState, id: &str) -> Result<(Arc<Solvers>, PathBuf), String> {
    let solve = get(state, id.into()).await.map_err(|e| e.to_string())?.ok_or("no solve has that id")?;
    if solve["status"] == "running" {
        return Err("that solve is still running".into());
    }
    let solvers = state.solvers.clone().ok_or("this server has no solvers")?;
    // The id is one from the database here, so it is a plain name.
    let dir = solvers.root.join(id);
    Ok((solvers, dir))
}

/// Checks a finished solve again (`verify`), or solves its problem again and
/// compares (`replay`). Returns the checks.
pub async fn again(state: &AppState, id: &str, how: &str) -> Result<Value, String> {
    state.ensure_running().map_err(|e| e.to_string())?;
    let (solvers, dir) = folder(state, id).await?;
    let _slot = solvers.slots.acquire().await.map_err(|e| e.to_string())?;
    let args = ["-m", "mycel", how, &format!("solves/{id}"), "--json"].map(String::from);
    let printed = solvers.python(&dir, &args, None).await.map_err(|e| e.to_string())?;
    serde_json::from_slice(&printed).map_err(|e| e.to_string())
}

/// The saved run as a .tar.gz: the problem, copies of its files and the
/// result. `mycel verify` and `mycel replay` take the folder inside it.
pub async fn bundle(state: &AppState, id: &str) -> Result<Vec<u8>, String> {
    const PACK: &str = "import sys, tarfile\nwith tarfile.open(fileobj=sys.stdout.buffer, mode='w|gz') as t: t.add(sys.argv[1], sys.argv[2])";
    let (solvers, dir) = folder(state, id).await?;
    let args = ["-c", PACK, &format!("solves/{id}"), &format!("solve-{id}")].map(String::from);
    solvers.python(&dir, &args, None).await.map_err(|_| "that solve left no result to save".into())
}

/// A problem with its files, as `POST /api/solves` takes them.
fn packed(dir: &Path, solver: &Value, problem: &Value) -> std::io::Result<Value> {
    let top = dir.canonicalize()?;
    let mut files = Vec::new();
    let mut read = |path: PathBuf| -> std::io::Result<String> {
        // A solver could have left a link here to a file that is not its own.
        let path = path.canonicalize()?;
        if !path.starts_with(&top) {
            return Err(std::io::Error::other("a file is outside its folder"));
        }
        let name = path.file_name().unwrap_or_default().to_string_lossy().into_owned();
        files.push(json!({ "name": name, "content": base64::engine::general_purpose::STANDARD.encode(std::fs::read(path)?) }));
        Ok(name)
    };
    let mut problem = problem.clone();
    for (role, place) in problem["datasets"].as_object_mut().into_iter().flatten() {
        let path = dir.join(place.as_str().unwrap_or(role));
        *place = if path.is_dir() {
            let mut inside: Vec<PathBuf> = std::fs::read_dir(path)?.map(|e| e.map(|e| e.path())).collect::<Result<_, _>>()?;
            inside.sort();
            inside.into_iter().map(&mut read).collect::<Result<Vec<_>, _>>()?.into()
        } else {
            read(path)?.into()
        };
    }
    Ok(json!({ "solver": solver, "problem": problem, "files": files }))
}

/// What a finished solve was given, to change and run again.
pub async fn request(state: &AppState, id: &str) -> Result<Value, String> {
    let (_, dir) = folder(state, id).await?;
    tokio::task::spawn_blocking(move || {
        let kept: Value = serde_json::from_slice(&std::fs::read(dir.join(REQUEST))?)?;
        packed(&dir, &kept["solver"], &kept["problem"])
    })
    .await
    .map_err(|e| e.to_string())?
    .map_err(|_| "its files are no longer there".into())
}

/// The example a solver comes with.
pub async fn example(state: &AppState, name: &str) -> Result<Value, String> {
    let found = state.solvers.as_ref().and_then(|s| s.list().into_iter().find(|s| s["name"] == name)).ok_or("there is no solver with that name")?;
    let dir = PathBuf::from(found["example"]["folder"].as_str().ok_or("that solver has no example")?);
    tokio::task::spawn_blocking(move || packed(&dir, &found["name"], &found["example"]["problem"])).await.map_err(|e| e.to_string())?.map_err(|e| e.to_string())
}

/// A change to the solvers that are saved on this server.
#[derive(Debug, Clone, Copy)]
pub enum Change<'a> {
    /// A solver made of other solvers.
    Flow(&'a Value),
    /// One with code of its own.
    Written(&'a Value),
    Removed,
}

/// Makes the change and writes it down.
pub async fn change(state: &AppState, name: &str, change: Change<'_>) -> Result<(), String> {
    let solvers = state.solvers.as_ref().ok_or("this server has no solvers. Install the package in python/ and set MYCEL_PYTHON")?;
    let what = match change {
        Change::Flow(definition) => solvers.save_flow(name, definition).await.map(|()| "solver.flow_saved")?,
        Change::Written(definition) => solvers.save_written(name, definition).await.map(|()| "solver.code_saved")?,
        Change::Removed => solvers.remove_flow(name).await.map(|()| "solver.removed")?,
    };
    let record = AuditRecord { organization: Some(org().into()), resource: Some(format!("solver://operator/{name}")), decision: Some(Outcome::Allow), ..AuditRecord::new(what) };
    let log = state.audit.clone();
    tokio::task::spawn_blocking(move || log.append(record)).await.map_err(|e| e.to_string())?.map_err(|e| e.to_string())?;
    Ok(())
}

/// The manifest and files of a solver written here, as `Change::Written` takes them.
pub async fn source(state: &AppState, name: &str) -> Result<Value, String> {
    let solvers = state.solvers.as_ref().ok_or("this server has no solvers")?;
    let dir = solvers.flows.join(name);
    if !crate::runner::plain_name(name) || !dir.join("solver.py").is_file() {
        return Err("no solver with that name was written here".into());
    }
    let read = move || -> std::io::Result<Value> {
        let manifest: Value = serde_json::from_slice(&std::fs::read(dir.join("solver.yaml"))?)?;
        let mut files = serde_json::Map::new();
        for (folder, before) in [(dir.clone(), ""), (dir.join("example"), "example/")] {
            for entry in std::fs::read_dir(folder)? {
                let entry = entry?;
                let file = entry.file_name().to_string_lossy().into_owned();
                if entry.file_type()?.is_file() && (before, file.as_str()) != ("", "solver.yaml") {
                    files.insert(format!("{before}{file}"), std::fs::read_to_string(entry.path())?.into());
                }
            }
        }
        Ok(json!({ "manifest": manifest, "files": files }))
    };
    tokio::task::spawn_blocking(read).await.map_err(|e| e.to_string())?.map_err(|e| e.to_string())
}

/// Removes a finished solve and its files.
pub async fn delete(state: &AppState, id: &str) -> Result<(), String> {
    let (_, dir) = folder(state, id).await?;
    match tokio::fs::remove_dir_all(&dir).await {
        Err(e) if e.kind() != std::io::ErrorKind::NotFound => return Err(e.to_string()),
        _ => {}
    }
    let row = id.to_string();
    state.db.run(move |conn| conn.execute("DELETE FROM solves WHERE id = ?1", [row])).await.map(|_| ()).map_err(|e| e.to_string())
}

fn row(r: &rusqlite::Row<'_>) -> rusqlite::Result<Value> {
    Ok(json!({ "id": r.get::<_, String>(0)?, "solver": r.get::<_, String>(1)?, "objective": r.get::<_, String>(2)?, "status": r.get::<_, String>(3)?, "error": r.get::<_, Option<String>>(4)?, "created_at": r.get::<_, String>(5)?, "finished_at": r.get::<_, Option<String>>(6)? }))
}
const COLUMNS: &str = "id, solver, objective, status, error, created_at, finished_at";

/// The latest hundred, without their results.
pub async fn recent(state: &AppState) -> anyhow::Result<Vec<Value>> {
    state.db.run(|conn| conn.prepare(&format!("SELECT {COLUMNS} FROM solves ORDER BY created_at DESC LIMIT 100"))?.query_map([], row)?.collect()).await
}

/// One, with its whole result once it has one, and its steps until then.
pub async fn get(state: &AppState, id: String) -> anyhow::Result<Option<Value>> {
    let steps = state.solvers.as_ref().and_then(|s| held(&s.running).get(&id).map(|r| held(&r.steps).clone())).unwrap_or_default();
    let found = state
        .db
        .run(move |conn| conn.query_row(&format!("SELECT {COLUMNS}, result FROM solves WHERE id = ?1"), [&id], |r| Ok((row(r)?, r.get::<_, Option<String>>(7)?))).optional())
        .await?;
    found
        .map(|(mut solve, result)| {
            solve["steps"] = steps.into();
            solve["result"] = result.map_or(Ok(Value::Null), |r| serde_json::from_str(&r))?;
            Ok(solve)
        })
        .transpose()
}

/// The same for an agent that asked over MCP: shortened, because a full
/// result can be far longer than what a model can read.
pub async fn get_short(state: &AppState, id: String) -> anyhow::Result<Option<Value>> {
    Ok(get(state, id.clone()).await?.map(|mut solve| {
        if !solve["result"].is_null() {
            solve["result"] = digest(&solve["result"], &id);
        }
        solve
    }))
}

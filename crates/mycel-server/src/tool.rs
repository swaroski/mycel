//! Tools an agent can be granted. A tool is one capability plus the resource
//! each call touches; the caller checks both (grant chain, then policy)
//! before `call` runs. A terminal, a web reader and (where Chromium is
//! installed) a browser live here; the mailbox tools are in `mail`.

use std::net::{IpAddr, SocketAddr};
use std::path::PathBuf;
use std::sync::Arc;
use std::time::Duration;

use async_trait::async_trait;
use serde_json::{Value, json};

pub const SHELL_EXEC: &str = "tool.shell_exec";
pub const WEB_FETCH: &str = "web.fetch";
pub const WEB_DOWNLOAD: &str = "web.download";
pub const BROWSER_READ: &str = "browser.read";
pub const BROWSER_ACT: &str = "browser.act";
pub const BROWSER_SECRET: &str = "browser.fill_secret";
pub const MAIL_READ: &str = "mail.read";
pub const MAIL_SEND: &str = "mail.send";
pub const INTEGRATION_CALL: &str = "integration.call";

const MAX_OUTPUT_CHARS: usize = 4000;
const MAX_PAGE_BYTES: usize = 512 * 1024;

#[derive(Debug, thiserror::Error)]
pub enum ToolError {
    #[error("tool timed out")]
    Timeout,
    #[error("tool I/O error: {0}")]
    Io(#[from] std::io::Error),
    #[error("{0}")]
    Refused(String),
    #[error("request failed: {0}")]
    Http(#[from] reqwest::Error),
    /// It was sent, and nothing that came back says whether it was done.
    #[error("{0}")]
    Lost(String),
}

impl ToolError {
    /// The failure code `mycel_healing::classify` routes on.
    pub fn code(&self) -> &'static str {
        match self {
            ToolError::Timeout => "timeout",
            ToolError::Http(e) if e.is_timeout() => "timeout",
            ToolError::Http(e) if e.is_connect() => "connection_reset",
            _ => "tool_error",
        }
    }

    /// Whether the call may have been carried out all the same.
    pub fn lost(&self) -> bool {
        match self {
            ToolError::Timeout | ToolError::Lost(_) => true,
            // Without a connection nothing was sent.
            ToolError::Http(e) => !e.is_connect() && !e.is_builder(),
            _ => false,
        }
    }
}

#[async_trait]
pub trait Tool: Send + Sync {
    /// The capability policy decides on.
    fn capability(&self) -> &'static str;
    fn description(&self) -> &'static str;
    /// How an agent asks for this tool, as one clause of the model's instructions.
    fn usage(&self) -> String;
    /// Registry names of the interchangeable backends for this tool.
    fn providers(&self) -> &'static [&'static str];
    /// The resources a grant covers for this tool: one agent's own, or with
    /// `None` the whole fleet's (the coordinator's root grant).
    fn scope(&self, agent: Option<&str>) -> String;
    /// The resource one call touches.
    fn resource(&self, agent: &str, input: &str) -> String;
    async fn call(&self, agent: &str, input: &str) -> Result<String, ToolError>;
    /// Lets go of whatever this tool keeps running for `agent` between calls.
    async fn release(&self, _agent: &str) {}
}

/// What the model asked for: `fetch <url>` reads a web page, `browse <url>`
/// opens it in the agent's browser, `inbox` reads the agent's mail,
/// `mail to | subject | body` sends one, `click`, `type field | text` and
/// `press enter` act on the open page, `use service.tool | {arguments}`
/// calls a connected service, anything else is a shell command.
pub fn parse_call(plan: &str) -> (&'static str, &str) {
    let plan = plan.trim();
    // `type` is also a shell builtin, so it needs the bar to count as typing.
    let typed = plan.strip_prefix("type ").and_then(|rest| rest.split_once('|'));
    if typed.is_some_and(|(_, text)| text.trim_start().starts_with("secret:")) {
        return (BROWSER_SECRET, plan);
    }
    if plan == "press enter" || plan.starts_with("click ") || plan.strip_prefix("type ").is_some_and(|rest| rest.contains('|')) {
        return (BROWSER_ACT, plan);
    }
    if plan == "inbox" {
        return (MAIL_READ, "");
    }
    // `use service.tool | {arguments}` calls a connected service.
    if let Some(call) = plan.strip_prefix("use ").filter(|call| crate::integrations::parse(call).is_some()) {
        return (INTEGRATION_CALL, call.trim());
    }
    // `solve <solver> | {problem}` runs a checked solver.
    if let Some(call) = plan.strip_prefix("solve ").filter(|call| crate::solvers::parse(call).is_some()) {
        return (crate::solvers::SOLVER_RUN, call.trim());
    }
    // `tell <watch id> | {event}` passes news to a watched plan.
    if let Some(call) = plan.strip_prefix("tell ").filter(|call| crate::watch::parse(call).is_some()) {
        return (crate::watch::WATCH_TELL, call.trim());
    }
    // `case <problem id> | {cause}` adds to a business problem.
    if let Some(call) = plan.strip_prefix("case ").filter(|call| crate::problems::parse(call).is_some()) {
        return (crate::problems::PROBLEM_NOTE, call.trim());
    }
    if let Some(message) = plan.strip_prefix("mail ").filter(|m| m.contains('@') && m.contains('|')) {
        return (MAIL_SEND, message.trim());
    }
    // `download <url> | <file name>` saves a file; the name may be left out.
    if let Some(wanted) = plan.strip_prefix("download ").map(str::trim) {
        let url = download_parts(wanted).0;
        if url.starts_with("http") && !url.contains(char::is_whitespace) {
            return (WEB_DOWNLOAD, wanted);
        }
    }
    for (word, capability) in [("fetch ", WEB_FETCH), ("browse ", BROWSER_READ)] {
        // Models sometimes wrap the address in angle brackets.
        let url = plan.strip_prefix(word).map(|url| url.trim().trim_start_matches('<').trim_end_matches('>'));
        if let Some(url) = url.filter(|url| url.starts_with("http") && !url.contains(char::is_whitespace)) {
            return (capability, url);
        }
    }
    (SHELL_EXEC, plan)
}

/// `<url> | <file name>` as its two parts.
pub fn download_parts(input: &str) -> (&str, Option<&str>) {
    match input.rsplit_once('|') {
        Some((url, name)) => (url.trim().trim_start_matches('<').trim_end_matches('>'), Some(name.trim())),
        None => (input.trim().trim_start_matches('<').trim_end_matches('>'), None),
    }
}

/// Whether a tool reaches outside the agent's sandbox (the web, mail): it
/// can bring untrusted text in and carry data out.
pub fn is_web(capability: &str) -> bool {
    ![SHELL_EXEC, crate::solvers::SOLVER_RUN, crate::watch::WATCH_TELL, crate::problems::PROBLEM_NOTE].contains(&capability)
}

pub(crate) fn clip(text: &str) -> String {
    text.chars().take(MAX_OUTPUT_CHARS).collect()
}

/* ───────────────────────── Terminal ───────────────────────── */

/// How shell commands are kept away from the host.
#[derive(Debug, Clone)]
pub enum Sandbox {
    /// bubblewrap: no network, no host environment, a read-only system and
    /// the agent's own directory as the only writable path.
    Bubblewrap,
    /// `MYCEL_SANDBOX=none`: commands run as the server user, so each one
    /// waits for a person's approval. Chosen on purpose, never a fallback.
    None,
    /// No isolation is available, so the shell tool refuses every call.
    Unavailable(String),
}

/// Per-command ceilings: 20 seconds of CPU, 4 GB of address space and 256
/// processes (counted inside the sandbox only), then the size in 512-byte
/// blocks of any one file written.
const LIMITS: &str = "ulimit -t 20; ulimit -v 4194304; ulimit -p 256; ulimit -f";
/// 100 MB per file.
const FILE_BLOCKS: u64 = 204_800;
/// What one agent's directory may hold.
pub const QUOTA_BYTES: u64 = 500 << 20;

/// Bytes under `dir`, without following links.
fn dir_bytes(dir: &std::path::Path) -> u64 {
    let Ok(entries) = std::fs::read_dir(dir) else { return 0 };
    entries
        .flatten()
        .map(|entry| match entry.metadata() {
            Ok(meta) if meta.is_dir() => dir_bytes(&entry.path()),
            Ok(meta) => meta.len(),
            Err(_) => 0,
        })
        .sum()
}

fn bwrap(dir: &std::path::Path, file_blocks: u64, command: &str) -> tokio::process::Command {
    bwrap_with(dir, &[], &[], &format!("{LIMITS} {file_blocks}\n{command}"))
}

/// The sandbox itself: `script` runs in `dir`, can also read the folders in
/// `code`, and sees only the variables in `env`.
pub(crate) fn bwrap_with(dir: &std::path::Path, code: &[&str], env: &[(&str, &str)], script: &str) -> tokio::process::Command {
    let mut cmd = tokio::process::Command::new("bwrap");
    // The host's name is replaced too: it says whose machine this is.
    cmd.args(["--unshare-all", "--hostname", "agent", "--die-with-parent", "--new-session", "--clearenv"])
        .args(["--setenv", "PATH", "/usr/bin:/bin", "--setenv", "HOME", "/workspace"])
        .args(["--ro-bind", "/usr", "/usr"]);
    for dir in ["/bin", "/lib", "/lib64", "/sbin", "/etc/alternatives"] {
        cmd.args(["--ro-bind-try", dir, dir]);
    }
    for (name, value) in env {
        cmd.args(["--setenv", name, value]);
    }
    cmd.args(["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp"]);
    for folder in code {
        cmd.args(["--ro-bind", folder, folder]);
    }
    cmd.arg("--bind").arg(dir).args(["/workspace", "--chdir", "/workspace", "sh", "-c"]).arg(script);
    cmd
}

impl Sandbox {
    pub async fn detect() -> Self {
        if std::env::var("MYCEL_SANDBOX").as_deref() == Ok("none") {
            return Sandbox::None;
        }
        let probe = bwrap(&std::env::temp_dir(), FILE_BLOCKS, "true")
            .stdout(std::process::Stdio::null())
            .stderr(std::process::Stdio::null())
            .status()
            .await;
        match probe {
            Ok(status) if status.success() => Sandbox::Bubblewrap,
            _ => Sandbox::Unavailable(
                "bubblewrap (bwrap) is needed to isolate agent commands and did not run on this machine. \
                 Install it, or set MYCEL_SANDBOX=none to run commands without isolation."
                    .into(),
            ),
        }
    }
}

/// A terminal per agent: each agent's commands run in its own directory,
/// which is kept between objectives. Its size is measured before a command
/// and twice a second while one runs.
#[derive(Debug)]
pub struct Shell {
    pub root: PathBuf,
    pub sandbox: Sandbox,
    /// The most an agent's directory may hold. Over it, commands still run
    /// (so files can be deleted) but cannot write.
    pub quota_bytes: u64,
    /// Agents whose terminal is on a machine of their own.
    pub runners: crate::runner::Runners,
}

#[async_trait]
impl Tool for Shell {
    fn capability(&self) -> &'static str {
        SHELL_EXEC
    }
    fn description(&self) -> &'static str {
        "a terminal in the agent's own sandboxed directory"
    }
    fn usage(&self) -> String {
        "a shell command, or a script of several lines in a ```sh fence, which runs in your own sandboxed directory (files you write stay there, there is no network)".into()
    }
    fn providers(&self) -> &'static [&'static str] {
        &["executor-primary", "executor-backup"]
    }
    fn scope(&self, agent: Option<&str>) -> String {
        match agent {
            Some(name) => format!("sandbox://{name}/*"),
            None => "sandbox://*".into(),
        }
    }
    fn resource(&self, agent: &str, _input: &str) -> String {
        format!("sandbox://{agent}/exec")
    }

    async fn call(&self, agent: &str, command: &str) -> Result<String, ToolError> {
        if let Some(machine) = self.runners.machine(agent) {
            return self.runners.exec(machine, agent, command).await;
        }
        let dir = self.root.join(agent);
        tokio::fs::create_dir_all(&dir).await?;
        let measured = dir.clone();
        let used = tokio::task::spawn_blocking(move || dir_bytes(&measured)).await.map_err(std::io::Error::other)?;
        let full = used > self.quota_bytes;
        let mut cmd = match &self.sandbox {
            Sandbox::Bubblewrap => bwrap(&dir, if full { 0 } else { FILE_BLOCKS }, command),
            Sandbox::None => {
                let mut cmd = tokio::process::Command::new("sh");
                cmd.arg("-c").arg(command).current_dir(&dir);
                cmd
            }
            Sandbox::Unavailable(why) => return Err(ToolError::Refused(why.clone())),
        };
        let child = cmd
            .kill_on_drop(true)
            .stdin(std::process::Stdio::null())
            .stdout(std::process::Stdio::piped())
            .stderr(std::process::Stdio::piped())
            .spawn()?;
        let running = tokio::time::timeout(Duration::from_secs(10), child.wait_with_output());
        tokio::pin!(running);
        let output = loop {
            tokio::select! {
                done = &mut running => break done.map_err(|_| ToolError::Timeout)??,
                () = tokio::time::sleep(Duration::from_millis(500)), if !full => {
                    let measured = dir.clone();
                    let used = tokio::task::spawn_blocking(move || dir_bytes(&measured)).await.map_err(std::io::Error::other)?;
                    if used > self.quota_bytes {
                        // Leaving here drops the command, which kills it and everything it started.
                        let limit = self.quota_bytes >> 20;
                        return Ok(format!("[stopped: this command took your directory past its {limit} MB limit. Delete files before you write more]"));
                    }
                }
            }
        };

        let mut combined = String::from_utf8_lossy(&output.stdout).into_owned();
        if !output.stderr.is_empty() {
            combined.push_str("\n[stderr]\n");
            combined.push_str(&String::from_utf8_lossy(&output.stderr));
        }
        // The verifier reads this, so a failed command must say so.
        if !output.status.success() {
            combined.push_str(&format!("\n[{}]", output.status));
        }
        if full {
            let limit = self.quota_bytes >> 20;
            combined.push_str(&format!("\n[your directory holds more than its {limit} MB limit: nothing can be written until you delete files]"));
        }
        Ok(clip(&combined))
    }
}

/// One file in an agent's directory.
#[derive(Debug, Clone, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
pub struct FileEntry {
    /// Where it is, from the top of the agent's directory.
    pub path: String,
    pub bytes: u64,
    /// Seconds since 1970.
    pub modified: u64,
}

/// The most one file handed to an agent may hold.
pub const MAX_ATTACHMENT_BYTES: usize = 1 << 20;
/// The most one file an agent downloads may hold.
pub const MAX_DOWNLOAD_FILE_BYTES: usize = 20 << 20;
/// The folders files are put into, and the most one file there may hold.
pub const ATTACHMENTS: &str = "attachments";
pub const DOWNLOADS: &str = "downloads";
fn folder_limit(folder: &str) -> Option<usize> {
    match folder {
        ATTACHMENTS => Some(MAX_ATTACHMENT_BYTES),
        DOWNLOADS => Some(MAX_DOWNLOAD_FILE_BYTES),
        _ => None,
    }
}
/// The most one file read back out of an agent's directory may hold.
const MAX_DOWNLOAD_BYTES: u64 = 20 << 20;
const MAX_LISTED_FILES: usize = 1000;
/// The browser's profile lives in the agent's directory and is not its work.
const PROFILE_DIR: &str = ".browser";

/// One plain file name: no directory in it, and not hidden.
pub fn plain_file_name(name: &str) -> bool {
    (1..=100).contains(&name.len()) && !name.starts_with('.') && !name.contains(['/', '\\']) && !name.chars().any(char::is_control)
}

/// Every file under `dir`, by path. Links are left out: the agent made
/// them, and they can point anywhere.
fn list_files(dir: &std::path::Path) -> Vec<FileEntry> {
    let mut found = Vec::new();
    let mut pending = vec![dir.to_path_buf()];
    while let Some(folder) = pending.pop() {
        for entry in std::fs::read_dir(&folder).into_iter().flatten().flatten() {
            let (Ok(kind), path) = (entry.file_type(), entry.path()) else { continue };
            let Some(relative) = path.strip_prefix(dir).ok().and_then(|p| p.to_str()) else { continue };
            if kind.is_dir() && relative != PROFILE_DIR {
                pending.push(path);
            } else if kind.is_file() && found.len() < MAX_LISTED_FILES {
                let Ok(meta) = entry.metadata() else { continue };
                let modified = meta.modified().ok().and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok()).map_or(0, |d| d.as_secs());
                found.push(FileEntry { path: relative.to_string(), bytes: meta.len(), modified });
            }
        }
    }
    found.sort_by(|a, b| a.path.cmp(&b.path));
    found
}

/// The file at `path` under `dir`. The agent wrote that directory, links
/// included, so the file is only read if it really is inside it.
fn read_file(dir: &std::path::Path, path: &str) -> Result<Vec<u8>, ToolError> {
    let missing = || ToolError::Refused("no such file".into());
    let root = dir.canonicalize().map_err(|_| missing())?;
    let real = root.join(path).canonicalize().map_err(|_| missing())?;
    let meta = std::fs::metadata(&real)?;
    if !real.starts_with(&root) || real.starts_with(root.join(PROFILE_DIR)) || !meta.is_file() {
        return Err(missing());
    }
    if meta.len() > MAX_DOWNLOAD_BYTES {
        return Err(ToolError::Refused(format!("that file is larger than {} MB", MAX_DOWNLOAD_BYTES >> 20)));
    }
    Ok(std::fs::read(&real)?)
}

/// Writes `<folder>/<name>` under `dir`, for one of the two folders files
/// are put into. A link the agent left in the way is never written
/// through: that would be a write outside its directory.
fn put_file(dir: &std::path::Path, folder: &str, name: &str, content: &[u8], quota_bytes: u64) -> Result<(), ToolError> {
    use std::io::Write;
    let Some(limit) = folder_limit(folder) else {
        return Err(ToolError::Refused(format!("files are not put into {folder:?}")));
    };
    if !plain_file_name(name) || content.len() > limit {
        return Err(ToolError::Refused(format!("{name:?} is not a plain file name, or the file is over {} MB", limit >> 20)));
    }
    let folder = dir.join(folder);
    std::fs::create_dir_all(&folder)?;
    if !std::fs::symlink_metadata(dir)?.is_dir() || !std::fs::symlink_metadata(&folder)?.is_dir() {
        return Err(ToolError::Refused("the folder for that file is not a folder".into()));
    }
    if dir_bytes(dir) + content.len() as u64 > quota_bytes {
        return Err(ToolError::Refused(format!("the agent's directory would pass its {} MB limit", quota_bytes >> 20)));
    }
    let target = folder.join(name);
    // Removing takes away a link itself, and a new file is never opened through one.
    match std::fs::remove_file(&target) {
        Err(e) if e.kind() != std::io::ErrorKind::NotFound => return Err(e.into()),
        _ => {}
    }
    std::fs::OpenOptions::new().write(true).create_new(true).open(&target)?.write_all(content)?;
    Ok(())
}

impl Shell {
    async fn local<T: Send + 'static>(&self, agent: &str, work: impl FnOnce(std::path::PathBuf) -> Result<T, ToolError> + Send + 'static) -> Result<T, ToolError> {
        let dir = self.root.join(agent);
        tokio::task::spawn_blocking(move || work(dir)).await.map_err(std::io::Error::other)?
    }

    /// Puts a file from the operator into `agent`'s directory, under
    /// `attachments/`, on whichever machine that directory is.
    pub async fn put(&self, agent: &str, name: &str, content: Vec<u8>) -> Result<(), ToolError> {
        self.save(agent, ATTACHMENTS, name, content).await
    }

    /// Puts a file into `folder` (attachments or downloads) of `agent`'s
    /// directory, on whichever machine that directory is.
    pub async fn save(&self, agent: &str, folder: &'static str, name: &str, content: Vec<u8>) -> Result<(), ToolError> {
        if let Some(machine) = self.runners.machine(agent) {
            return self.runners.put(machine, agent, folder, name, &content).await;
        }
        let (name, quota) = (name.to_string(), self.quota_bytes);
        self.local(agent, move |dir| put_file(&dir, folder, &name, &content, quota)).await
    }

    /// What `agent`'s directory holds.
    pub async fn files(&self, agent: &str) -> Result<Vec<FileEntry>, ToolError> {
        if let Some(machine) = self.runners.machine(agent) {
            return self.runners.files(machine, agent).await;
        }
        self.local(agent, |dir| Ok(list_files(&dir))).await
    }

    /// One file out of `agent`'s directory.
    pub async fn file(&self, agent: &str, path: &str) -> Result<Vec<u8>, ToolError> {
        if let Some(machine) = self.runners.machine(agent) {
            return self.runners.file(machine, agent, path).await;
        }
        let path = path.to_string();
        self.local(agent, move |dir| read_file(&dir, &path)).await
    }
}

/* ───────────────────────── Web reader ───────────────────────── */

/// Addresses a fetch may reach. Loopback, private, link-local and other
/// non-public ranges are refused so a page request cannot be pointed at the
/// host or its network.
fn is_public(ip: IpAddr) -> bool {
    match ip {
        IpAddr::V4(v4) => {
            let [a, b, ..] = v4.octets();
            !(v4.is_private()
                || v4.is_loopback()
                || v4.is_link_local()
                || v4.is_broadcast()
                || v4.is_unspecified()
                || v4.is_documentation()
                || v4.is_multicast()
                || a == 0
                || (a == 100 && (64..128).contains(&b)))
        }
        IpAddr::V6(v6) => match v6.to_ipv4_mapped() {
            Some(v4) => is_public(IpAddr::V4(v4)),
            None => {
                !(v6.is_loopback()
                    || v6.is_unspecified()
                    || v6.is_multicast()
                    || v6.is_unique_local()
                    || v6.is_unicast_link_local())
            }
        },
    }
}

/// Resolves names to public addresses only. This is where the address check
/// has to live: it runs for every hop of a redirect and on the addresses
/// actually connected to, so a name cannot pass a check and then resolve
/// somewhere else.
#[derive(Debug)]
struct PublicOnly;

impl reqwest::dns::Resolve for PublicOnly {
    fn resolve(&self, name: reqwest::dns::Name) -> reqwest::dns::Resolving {
        Box::pin(async move {
            let found: Vec<SocketAddr> = tokio::net::lookup_host((name.as_str(), 0))
                .await?
                .filter(|addr| is_public(addr.ip()))
                .collect();
            if found.is_empty() {
                return Err(format!("{} has no public address", name.as_str()).into());
            }
            Ok(Box::new(found.into_iter()) as reqwest::dns::Addrs)
        })
    }
}

/// A literal address in the URL never reaches the resolver, so it is
/// checked here, for the first request and for every redirect.
pub(crate) fn check_url(url: &reqwest::Url) -> Result<(), String> {
    if url.scheme() != "https" {
        return Err(format!("only https pages can be fetched, not {}", url.scheme()));
    }
    let host = url.host_str().unwrap_or_default();
    match host.trim_matches(['[', ']']).parse::<IpAddr>() {
        Ok(ip) if !is_public(ip) => Err(format!("{host} is not a public address")),
        _ => Ok(()),
    }
}

/// `&name;` and `&#number;` as the characters they stand for. One that is
/// not known is left as written.
fn decode_entities(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    let mut rest = text;
    while let Some(at) = rest.find('&') {
        out.push_str(&rest[..at]);
        rest = &rest[at..];
        let known = rest[1..].find(';').filter(|end| *end <= 10).and_then(|end| {
            let name = &rest[1..=end];
            let character = match name {
                "nbsp" => Some(' '),
                "lt" => Some('<'),
                "gt" => Some('>'),
                "quot" => Some('"'),
                "amp" => Some('&'),
                "apos" => Some('\''),
                "mdash" => Some('\u{2014}'),
                "ndash" => Some('\u{2013}'),
                "hellip" => Some('\u{2026}'),
                "lsquo" => Some('\u{2018}'),
                "rsquo" => Some('\u{2019}'),
                "ldquo" => Some('\u{201c}'),
                "rdquo" => Some('\u{201d}'),
                "copy" => Some('\u{a9}'),
                _ => {
                    let number = name.strip_prefix('#')?;
                    let code = match number.strip_prefix(['x', 'X']) {
                        Some(hex) => u32::from_str_radix(hex, 16).ok()?,
                        None => number.parse().ok()?,
                    };
                    // A control character from a page is never passed on.
                    char::from_u32(code).filter(|c| !c.is_control())
                }
            };
            character.map(|c| (c, end + 2))
        });
        match known {
            Some((character, length)) => {
                out.push(character);
                rest = &rest[length..];
            }
            None => {
                out.push('&');
                rest = &rest[1..];
            }
        }
    }
    out.push_str(rest);
    out
}

/// Drops tags and the contents of script and style, so the text of a page
/// fits the output limit. It lays nothing out: a page that has to be
/// rendered, signed in to or clicked is for the browser tool.
pub(crate) fn html_to_text(html: &str) -> String {
    // ASCII lowercasing keeps byte offsets identical to `html`.
    let lower = html.to_ascii_lowercase();
    let mut out = String::new();
    let mut i = 0;
    while let Some(open) = html[i..].find('<').map(|o| i + o) {
        out.push_str(&html[i..open]);
        out.push(' ');
        let block_end = ["script", "style"]
            .iter()
            .find(|tag| lower[open + 1..].starts_with(**tag))
            .and_then(|tag| lower[open..].find(&format!("</{tag}")).map(|c| open + c));
        let from = block_end.unwrap_or(open);
        i = html[from..].find('>').map_or(html.len(), |g| from + g + 1);
    }
    out.push_str(&html[i..]);
    decode_entities(&out).split_whitespace().collect::<Vec<_>>().join(" ")
}

/// Reads one public https page and returns its text.
#[derive(Debug)]
pub struct WebFetch {
    client: reqwest::Client,
}

/// A client that only reaches public addresses, on every hop.
fn public_client(seconds: u64) -> anyhow::Result<reqwest::Client> {
    Ok(reqwest::Client::builder()
            .user_agent("mycel-agent")
            .timeout(Duration::from_secs(seconds))
            .dns_resolver(Arc::new(PublicOnly))
            .redirect(reqwest::redirect::Policy::custom(|attempt| {
                if attempt.previous().len() >= 5 {
                    return attempt.error("too many redirects");
                }
                match check_url(attempt.url()) {
                    Ok(()) => attempt.follow(),
                    Err(why) => attempt.error(why),
                }
            }))
            .build()?)
}

impl WebFetch {
    pub fn new() -> anyhow::Result<Self> {
        Ok(Self { client: public_client(15)? })
    }
}

/// Saves one public https file into the agent's directory, under
/// `downloads/`. It is how an agent gets a repository or a data file: its
/// terminal has no network.
#[derive(Debug)]
pub struct Download {
    client: reqwest::Client,
    shell: Arc<Shell>,
}

impl Download {
    pub fn new(shell: Arc<Shell>) -> anyhow::Result<Self> {
        Ok(Self { client: public_client(60)?, shell })
    }
}

#[async_trait]
impl Tool for Download {
    fn capability(&self) -> &'static str {
        WEB_DOWNLOAD
    }
    fn description(&self) -> &'static str {
        "saves a public https file into the agent's own directory"
    }
    fn usage(&self) -> String {
        format!("the word download followed by `https address | file name`, to save one public file of up to {} MB into your directory under downloads/ (for a repository, download its archive and unpack it with tar)", MAX_DOWNLOAD_FILE_BYTES >> 20)
    }
    fn providers(&self) -> &'static [&'static str] {
        &["web-downloader"]
    }
    fn scope(&self, _agent: Option<&str>) -> String {
        "https://*".into()
    }
    fn resource(&self, _agent: &str, input: &str) -> String {
        download_parts(input).0.to_string()
    }

    async fn call(&self, agent: &str, input: &str) -> Result<String, ToolError> {
        let (address, name) = download_parts(input);
        let url = reqwest::Url::parse(address).map_err(|e| ToolError::Refused(format!("not a URL: {e}")))?;
        check_url(&url).map_err(ToolError::Refused)?;
        // Without a name, the last part of the address is used when it can be one.
        let last = url.path_segments().and_then(|mut parts| parts.next_back()).unwrap_or_default().to_string();
        let name = name.map(String::from).unwrap_or(if plain_file_name(&last) { last } else { "download".into() });
        if !plain_file_name(&name) {
            return Err(ToolError::Refused(format!("{name:?} is not a plain file name")));
        }
        let mut response = self.client.get(url).send().await?.error_for_status()?;
        let mut body = Vec::new();
        while let Some(chunk) = response.chunk().await? {
            body.extend_from_slice(&chunk);
            if body.len() > MAX_DOWNLOAD_FILE_BYTES {
                return Err(ToolError::Refused(format!("that file is larger than {} MB", MAX_DOWNLOAD_FILE_BYTES >> 20)));
            }
        }
        let bytes = body.len();
        self.shell.save(agent, DOWNLOADS, &name, body).await?;
        Ok(format!("saved {DOWNLOADS}/{name} ({bytes} bytes)"))
    }
}

#[async_trait]
impl Tool for WebFetch {
    fn capability(&self) -> &'static str {
        WEB_FETCH
    }
    fn description(&self) -> &'static str {
        "reads a public https page and returns its text"
    }
    fn usage(&self) -> String {
        "the word fetch followed by an https address, to read one public web page as plain text".into()
    }
    fn providers(&self) -> &'static [&'static str] {
        &["web-reader"]
    }
    fn scope(&self, _agent: Option<&str>) -> String {
        "https://*".into()
    }
    fn resource(&self, _agent: &str, url: &str) -> String {
        url.to_string()
    }

    async fn call(&self, _agent: &str, url: &str) -> Result<String, ToolError> {
        let url = reqwest::Url::parse(url).map_err(|e| ToolError::Refused(format!("not a URL: {e}")))?;
        check_url(&url).map_err(ToolError::Refused)?;
        let mut response = self.client.get(url).send().await?.error_for_status()?;
        let is_html = response
            .headers()
            .get(reqwest::header::CONTENT_TYPE)
            .and_then(|v| v.to_str().ok())
            .is_some_and(|v| v.contains("html"));
        let mut body = Vec::new();
        while let Some(chunk) = response.chunk().await? {
            body.extend_from_slice(&chunk);
            if body.len() >= MAX_PAGE_BYTES {
                break;
            }
        }
        let text = String::from_utf8_lossy(&body);
        Ok(clip(&if is_html { html_to_text(&text) } else { text.into_owned() }))
    }
}

/* ───────────────────────── Browser ───────────────────────── */

/// Where a browser may connect to.
#[derive(Debug, Clone, Copy)]
pub(crate) enum Reach {
    /// Public addresses on port 443.
    Public,
    /// One address on this machine: the practice insurer, or a test's page.
    Only(SocketAddr),
}

/// The one way out of a browser, a SOCKS5 proxy of its own. Everything goes
/// through it (the page, redirects, scripts, whatever those scripts
/// request), so nothing a page does can reach this machine or its network.
#[derive(Debug)]
struct Wire {
    addr: SocketAddr,
    gate: Arc<Gate>,
    listener: tokio::task::JoinHandle<()>,
}

#[derive(Debug)]
struct Gate {
    reach: Reach,
    shut: std::sync::atomic::AtomicBool,
    /// Counts the times every connection was cut.
    cut: tokio::sync::watch::Sender<u64>,
    /// Sites that dropped a request without an answer, by host and port. Nothing more goes to them until the next
    /// step, or the browser would send a form a second time by itself.
    silent: tokio::sync::watch::Sender<std::collections::BTreeSet<String>>,
}

impl Drop for Wire {
    fn drop(&mut self) {
        self.listener.abort();
    }
}

impl Wire {
    async fn open(reach: Reach) -> std::io::Result<Self> {
        let listener = tokio::net::TcpListener::bind(("127.0.0.1", 0)).await?;
        let addr = listener.local_addr()?;
        let gate = Arc::new(Gate { reach, shut: false.into(), cut: tokio::sync::watch::Sender::new(0), silent: Default::default() });
        let doorman = gate.clone();
        let listener = tokio::spawn(async move {
            while let Ok((client, _)) = listener.accept().await {
                let gate = doorman.clone();
                tokio::spawn(async move {
                    let mut cut = gate.cut.subscribe();
                    // Subscribed first, so a cut cannot fall between the two.
                    if !gate.shut.load(std::sync::atomic::Ordering::SeqCst) {
                        tokio::select! {
                            _ = tunnel(client, &gate) => {}
                            _ = cut.changed() => {}
                        }
                    }
                });
            }
        });
        Ok(Self { addr, gate, listener })
    }

    /// Cuts every connection, so that what is sent next goes over a new one.
    /// Chromium sends a form a second time by itself when the connection
    /// drops before an answer, but only on a connection it had used before.
    /// A page can use the new one before the form does, and then `silent`
    /// stops the second sending.
    async fn renew(&self) {
        use std::sync::atomic::Ordering::SeqCst;
        self.gate.shut.store(true, SeqCst);
        self.gate.cut.send_modify(|n| *n += 1);
        // Time for the browser to notice, while nothing it does opens another.
        tokio::time::sleep(Duration::from_millis(150)).await;
        self.forgive();
        self.gate.shut.store(false, SeqCst);
    }

    /// Lets the next step reach a site that gave no answer to the last one.
    fn forgive(&self) {
        self.gate.silent.send_modify(|sites| sites.clear());
    }
}

/// One SOCKS5 connection, to a name or an address that `reach` allows.
async fn tunnel(mut client: tokio::net::TcpStream, gate: &Gate) -> std::io::Result<()> {
    use tokio::io::{AsyncReadExt, AsyncWriteExt};
    let refused = |client: tokio::net::TcpStream| async move {
        let mut client = client;
        client.write_all(&[5, 2, 0, 1, 0, 0, 0, 0, 0, 0]).await
    };
    if client.read_u8().await? != 5 {
        return Ok(());
    }
    let mut methods = vec![0; client.read_u8().await?.into()];
    client.read_exact(&mut methods).await?;
    client.write_all(&[5, 0]).await?;
    let mut head = [0; 4];
    client.read_exact(&mut head).await?;
    let host = match head {
        [5, 1, _, 1] => IpAddr::from(client.read_u32().await?.to_be_bytes()).to_string(),
        [5, 1, _, 4] => IpAddr::from(client.read_u128().await?.to_be_bytes()).to_string(),
        [5, 1, _, 3] => {
            let mut name = vec![0; client.read_u8().await?.into()];
            client.read_exact(&mut name).await?;
            String::from_utf8_lossy(&name).into_owned()
        }
        _ => return refused(client).await,
    };
    let port = client.read_u16().await?;
    let mut found = tokio::net::lookup_host((host.as_str(), port)).await.into_iter().flatten();
    let allowed = |addr: &SocketAddr| match gate.reach {
        Reach::Public => port == 443 && is_public(addr.ip()),
        Reach::Only(one) => *addr == one,
    };
    let Some(addr) = found.find(allowed) else { return refused(client).await };
    let site = format!("{host}:{port}");
    let mut silent = gate.silent.subscribe();
    if silent.borrow_and_update().contains(&site) {
        return refused(client).await;
    }
    let mut upstream = tokio::net::TcpStream::connect(addr).await?;
    client.write_all(&[5, 0, 0, 1, 0, 0, 0, 0, 0, 0]).await?;
    let ((mut from_client, mut to_client), (mut from_site, mut to_site)) = (client.split(), upstream.split());
    let (mut asked, mut told) = (vec![0; 16 * 1024], vec![0; 16 * 1024]);
    // What the site has said since the browser last sent something, and whether that waits for an answer.
    let (mut answer, mut waiting, mut open) = (0, false, true);
    loop {
        tokio::select! {
            // First in line, before anything the browser sends.
            biased;
            // Another connection to this site went dead: this one must not carry the request again.
            _ = async { silent.wait_for(|sites| sites.contains(&site)).await.map(drop) } => return Ok(()),
            n = from_client.read(&mut asked), if open => match n {
                Ok(n @ 1..) => {
                    (answer, waiting) = (0, true);
                    if to_site.write_all(&asked[..n]).await.is_err() {
                        break;
                    }
                }
                _ => {
                    open = false;
                    let _ = to_site.shutdown().await;
                }
            },
            n = from_site.read(&mut told) => match n {
                Ok(n @ 1..) => {
                    answer += n;
                    to_client.write_all(&told[..n]).await?;
                }
                _ => break,
            },
        }
    }
    // Saying goodbye takes TLS up to 40 bytes, and no answer is that short. This is noted before the browser
    // can see that the connection is gone.
    if waiting && answer <= 40 {
        gate.silent.send_modify(|sites| {
            sites.insert(site);
        });
    }
    Ok(())
}

/// Finds a link or button by its visible text and clicks it. Returns `true`,
/// or the labels that were there to choose from.
const CLICK: &str = r#"(want) => {
  const norm = (s) => (s || '').replace(/\s+/g, ' ').trim().toLowerCase();
  const all = [...document.querySelectorAll('a, button, [role=button], [role=link], input[type=submit], input[type=button], summary, label')];
  const name = (e) => norm(e.innerText || e.value || e.getAttribute('aria-label'));
  const hit = all.find((e) => name(e) === norm(want)) || all.find((e) => name(e).includes(norm(want)));
  if (!hit) return all.map(name).filter(Boolean).slice(0, 30).join(' | ');
  hit.click();
  return true;
}"#;

/// Finds a text field by its label, placeholder or name, and puts the
/// cursor in it with any existing text selected.
const FOCUS: &str = r#"(want) => {
  const norm = (s) => (s || '').replace(/\s+/g, ' ').trim().toLowerCase();
  const fields = [...document.querySelectorAll('input:not([type=hidden]):not([type=submit]):not([type=button]), textarea, [contenteditable=true]')];
  const names = (e) => [e.getAttribute('aria-label'), e.placeholder, e.name, e.id, e.labels && e.labels[0] && e.labels[0].innerText].map(norm).filter(Boolean);
  const hit = fields.find((e) => names(e).includes(norm(want))) || fields.find((e) => names(e).some((n) => n.includes(norm(want))));
  if (!hit) return fields.map((e) => names(e)[0]).filter(Boolean).slice(0, 30).join(' | ');
  hit.focus();
  if (hit.select) hit.select();
  return true;
}"#;

/// What an agent is shown of a page: its address, title, form fields with
/// what they hold (so typing can be seen to have worked) and text.
const READ: &str = r#"(() => {
  const norm = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const fields = [...document.querySelectorAll('input:not([type=hidden]):not([type=submit]):not([type=button]), textarea, select')].slice(0, 40).map((e) => {
    const name = norm(e.getAttribute('aria-label') || (e.labels && e.labels[0] && e.labels[0].innerText) || e.placeholder || e.name || e.id);
    const value = e.type === 'password' ? (e.value ? '(filled in, hidden)' : '') : e.type === 'checkbox' || e.type === 'radio' ? (e.checked ? 'checked' : 'not checked') : e.value;
    return name ? name + ' = ' + (value || '(empty)') : null;
  }).filter(Boolean);
  return location.href + '\n' + document.title + '\n\n' + (fields.length ? 'Fields on this page:\n' + fields.join('\n') + '\n\n' : '') + (document.body ? document.body.innerText : '');
})()"#;

/// One running browser, driven over the DevTools protocol on a pipe.
#[derive(Debug)]
pub(crate) struct Session {
    // Dropping the session kills the browser.
    _child: tokio::process::Child,
    wire: Wire,
    to: tokio::process::ChildStdin,
    from: tokio::io::BufReader<tokio::process::ChildStdout>,
    /// Bytes of a message that has not fully arrived yet.
    pending: Vec<u8>,
    last_id: u64,
    /// The DevTools session of the one page this browser has open.
    page: String,
}

/// Chromium locks its profile with a link to `<machine>-<process>`. After a restart the last browser may take a
/// moment to end, and in a new container its lock looks like another computer's, which would keep the agent out for good.
async fn unlock(profile: &std::path::Path) -> Result<(), ToolError> {
    let lock = profile.join("SingletonLock");
    for _ in 0..50 {
        let Ok(owner) = tokio::fs::read_link(&lock).await else { return Ok(()) };
        // Where processes cannot be looked up, Chromium has to sort it out.
        if !std::path::Path::new("/proc/self/cmdline").exists() {
            return Ok(());
        }
        let owner = owner.to_string_lossy();
        let process = owner.rsplit('-').next().unwrap_or_default();
        let command = tokio::fs::read(format!("/proc/{process}/cmdline")).await.unwrap_or_default();
        if !String::from_utf8_lossy(&command).contains(&*profile.to_string_lossy()) {
            let _ = tokio::fs::remove_file(&lock).await;
            return Ok(());
        }
        tokio::time::sleep(Duration::from_millis(200)).await;
    }
    Err(ToolError::Refused("another browser is still using this profile".into()))
}

impl Session {
    async fn open(binary: &std::path::Path, profile: &std::path::Path, reach: Reach) -> Result<Self, ToolError> {
        tokio::fs::create_dir_all(profile).await?;
        unlock(profile).await?;
        let wire = Wire::open(reach).await?;
        // Chromium speaks DevTools on descriptors 3 and 4. The shell wires
        // them to this process's ends of stdin and stdout.
        let mut cmd = tokio::process::Command::new("sh");
        cmd.args(["-c", r#"exec "$0" "$@" 3<&0 4>&1 1>&2"#])
            .arg(binary)
            .args(["--headless", "--disable-gpu", "--no-first-run", "--disable-quic", "--dns-prefetch-disable"])
            .arg("--remote-debugging-pipe")
            .arg(format!("--user-data-dir={}", profile.display()))
            // Everything goes through the proxy, loopback included.
            .arg(format!("--proxy-server=socks5://{}", wire.addr))
            .args(["--proxy-bypass-list=<-loopback>", "--force-webrtc-ip-handling-policy=disable_non_proxied_udp"])
            // HTTP/2 has more ways to send a request again by itself.
            .arg("--disable-http2");
        let mut child = cmd
            .kill_on_drop(true)
            .stdin(std::process::Stdio::piped())
            .stdout(std::process::Stdio::piped())
            .stderr(std::process::Stdio::null())
            .spawn()?;
        let pipes = child.stdin.take().zip(child.stdout.take());
        let (to, from) = pipes.ok_or_else(|| ToolError::Refused("the browser did not start".into()))?;
        let mut session = Self {
            _child: child,
            wire,
            to,
            from: tokio::io::BufReader::new(from),
            pending: Vec::new(),
            last_id: 0,
            page: String::new(),
        };
        let target = session.send("Target.createTarget", json!({ "url": "about:blank" })).await?;
        let attached = session
            .send("Target.attachToTarget", json!({ "targetId": target["targetId"], "flatten": true }))
            .await?;
        session.page = attached["sessionId"].as_str().unwrap_or_default().to_string();
        Ok(session)
    }

    /// Sends one command and waits for its answer. Messages are JSON, each
    /// ended by a zero byte.
    async fn send(&mut self, method: &str, params: Value) -> Result<Value, ToolError> {
        use tokio::io::{AsyncBufReadExt, AsyncWriteExt};
        self.last_id += 1;
        let id = self.last_id;
        // The first command also waits for the browser to start, which is slow on a busy machine.
        let patience = if id == 1 { 60 } else { 15 };
        let mut message = json!({ "id": id, "method": method, "params": params });
        if !self.page.is_empty() {
            message["sessionId"] = self.page.clone().into();
        }
        let mut bytes = message.to_string().into_bytes();
        bytes.push(0);
        self.to.write_all(&bytes).await?;
        self.to.flush().await?;
        let answer = async {
            loop {
                // A timeout can interrupt this read; what has arrived stays in `pending`.
                if self.from.read_until(0, &mut self.pending).await? == 0 {
                    return Err(std::io::Error::from(std::io::ErrorKind::UnexpectedEof));
                }
                let whole = self.pending.strip_suffix(&[0]).unwrap_or(&self.pending);
                let message: Value = serde_json::from_slice(whole).unwrap_or_default();
                self.pending.clear();
                // Events, and answers to commands that timed out, are skipped.
                if message["id"] == id {
                    return Ok(message);
                }
            }
        };
        let message = tokio::time::timeout(Duration::from_secs(patience), answer).await.map_err(|_| ToolError::Timeout)??;
        match message["error"]["message"].as_str() {
            Some(why) => Err(ToolError::Refused(format!("the browser refused {method}: {why}"))),
            None => Ok(message["result"].clone()),
        }
    }

    /// Makes sure that what the next step sends is sent once.
    pub(crate) async fn send_once(&self) {
        self.wire.renew().await;
    }

    /// Runs `script` in the page and returns its value.
    pub(crate) async fn eval(&mut self, script: &str) -> Result<Value, ToolError> {
        let params = json!({ "expression": script, "returnByValue": true, "awaitPromise": true });
        let result = self.send("Runtime.evaluate", params).await?;
        if !result["exceptionDetails"].is_null() {
            return Err(ToolError::Refused("the page could not be read just now".into()));
        }
        Ok(result["result"]["value"].clone())
    }

    /// Waits for the page to finish loading.
    pub(crate) async fn settle(&mut self) {
        tokio::time::sleep(Duration::from_millis(300)).await;
        for _ in 0..40 {
            // Mid-navigation there is no page to ask, which counts as not ready.
            if self.eval("document.readyState").await.ok() == Some("complete".into()) {
                break;
            }
            tokio::time::sleep(Duration::from_millis(250)).await;
        }
    }

    /// Waits for the page to finish loading, then returns its address, title and text.
    async fn read(&mut self) -> Result<String, ToolError> {
        self.settle().await;
        let page = self.eval(READ).await?;
        Ok(clip(page.as_str().unwrap_or_default()))
    }

    pub(crate) async fn goto(&mut self, url: &str) -> Result<String, ToolError> {
        self.wire.forgive();
        let result = self.send("Page.navigate", json!({ "url": url })).await?;
        if let Some(why) = result["errorText"].as_str().filter(|why| !why.is_empty()) {
            return Err(ToolError::Refused(format!("the browser could not load {url}: {why}")));
        }
        self.read().await
    }

    /// Types a secret into `field`, only while the open page is on `site`.
    pub(crate) async fn fill(&mut self, field: &str, value: &str, site: &str) -> Result<String, ToolError> {
        let at = self.eval("location.hostname").await?;
        let at = at.as_str().unwrap_or_default();
        if !(at == site || at.ends_with(&format!(".{site}"))) {
            return Err(ToolError::Refused(format!("that secret is only filled in on {site}, and the open page is on {at:?}")));
        }
        let found = self.eval(&format!("({FOCUS})({})", Value::from(field.trim()))).await?;
        if found != true {
            return Err(ToolError::Refused(format!("no text field on this page is labelled {:?}", field.trim())));
        }
        self.send("Input.insertText", json!({ "text": value })).await?;
        self.read().await
    }

    /// `click <text>`, `type <field> | <text>` or `press enter`, on the open page.
    async fn act(&mut self, action: &str) -> Result<String, ToolError> {
        // A JSON string is also a JavaScript string, so page scripts get their argument this way.
        let call = |script: &str, arg: &str| format!("({script})({})", Value::from(arg.trim()));
        let missing = |what: &str, wanted: &str, there: Value| {
            let there = there.as_str().filter(|t| !t.is_empty()).unwrap_or("none");
            ToolError::Refused(format!("no {what} on this page is labelled {:?}. The page has: {there}", wanted.trim()))
        };
        if action == "press enter" || action.starts_with("click ") {
            self.send_once().await;
        }
        if action == "press enter" {
            let key = json!({ "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13 });
            let mut down = key.clone();
            down["type"] = "keyDown".into();
            down["text"] = "\r".into();
            self.send("Input.dispatchKeyEvent", down).await?;
            let mut up = key;
            up["type"] = "keyUp".into();
            self.send("Input.dispatchKeyEvent", up).await?;
        } else if let Some(target) = action.strip_prefix("click ") {
            let found = self.eval(&call(CLICK, target)).await?;
            if found != true {
                return Err(missing("link or button", target, found));
            }
        } else if let Some((field, text)) = action.strip_prefix("type ").and_then(|rest| rest.split_once('|')) {
            let found = self.eval(&call(FOCUS, field)).await?;
            if found != true {
                return Err(missing("text field", field, found));
            }
            self.send("Input.insertText", json!({ "text": text.trim() })).await?;
        } else {
            return Err(ToolError::Refused("a browser step is: click <text>, type <field> | <text>, or press enter".into()));
        }
        self.read().await
    }
}

/// Passwords and keys an agent can fill into a page without seeing them.
/// Each belongs to one site and is filled in nowhere else, so a page that
/// talks the agent into typing a password cannot collect it.
#[derive(Clone, Default)]
pub struct Secrets(Arc<std::collections::BTreeMap<String, (String, String)>>);

impl std::fmt::Debug for Secrets {
    // Names only.
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_list().entries(self.0.keys()).finish()
    }
}

impl Secrets {
    /// One per `MYCEL_SECRET_<NAME>=<site>:<value>` in the environment.
    /// They are never written to the database.
    pub fn from_env() -> anyhow::Result<Self> {
        Self::parse(std::env::vars().filter_map(|(key, value)| Some((key.strip_prefix("MYCEL_SECRET_")?.to_string(), value))))
    }

    pub fn parse(named: impl IntoIterator<Item = (String, String)>) -> anyhow::Result<Self> {
        let mut all = std::collections::BTreeMap::new();
        for (name, setting) in named {
            let name = name.to_ascii_lowercase();
            let plain = |s: &str, also: &str| !s.is_empty() && s.chars().all(|c| c.is_ascii_alphanumeric() || also.contains(c));
            let site = setting.split_once(':').filter(|(site, value)| plain(site, ".-") && site.contains('.') && !value.is_empty());
            let (Some((site, value)), true) = (site, plain(&name, "_-")) else {
                anyhow::bail!("MYCEL_SECRET_{} must be <site>:<value>, for example github.com:the-password", name.to_ascii_uppercase());
            };
            all.insert(name, (site.to_ascii_lowercase(), value.to_string()));
        }
        Ok(Self(Arc::new(all)))
    }

    pub fn is_empty(&self) -> bool {
        self.0.is_empty()
    }

    /// The value of `name`, for filling in on `host` and nowhere else.
    pub(crate) fn for_site(&self, name: &str, host: &str) -> Option<&str> {
        self.0.get(&name.to_ascii_lowercase()).filter(|(site, _)| host == site || host.ends_with(&format!(".{site}"))).map(|(_, value)| value.as_str())
    }

    /// Takes every secret's value out of text on its way to the model, the
    /// event log and the screen.
    pub(crate) fn scrub(&self, text: &str) -> String {
        self.0.iter().fold(text.to_string(), |text, (name, (_, value))| text.replace(value, &format!("[hidden: the value of secret {name}]")))
    }
}

/// One thing an agent's browser is asked to do.
#[derive(Clone, serde::Serialize, serde::Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Step {
    /// Open this address.
    Open(String),
    /// `click <text>`, `type <field> | <text>` or `press enter`.
    Act(String),
    /// Type `value`, the stored secret `name`, into `field`, only while the
    /// open page is on `site`.
    Fill { name: String, field: String, value: String, site: String },
}

impl std::fmt::Debug for Step {
    // A secret's value stays out of logs.
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Step::Open(url) => write!(f, "Open({url})"),
            Step::Act(action) => write!(f, "Act({action})"),
            Step::Fill { field, site, .. } => write!(f, "Fill({field} on {site})"),
        }
    }
}

/// A browser per agent. Each agent has its own profile (cookies, storage),
/// kept between objectives, and one page that stays open from step to step
/// while it works.
#[derive(Debug)]
pub struct Browser {
    binary: PathBuf,
    root: PathBuf,
    /// The running browser of each agent that has one. An agent makes one
    /// call at a time, so a session is taken out for the length of a call.
    sessions: std::sync::Mutex<std::collections::HashMap<String, Session>>,
    secrets: Secrets,
    /// Agents whose browser is on a machine of their own.
    runners: crate::runner::Runners,
}

impl Browser {
    /// `None` when no Chromium is installed. `MYCEL_BROWSER` names the
    /// binary; otherwise the PATH and Playwright's download folder are searched.
    pub async fn detect(root: PathBuf) -> Option<Self> {
        let named = std::env::var_os("MYCEL_BROWSER").map(PathBuf::from);
        let on_path = || {
            let path = std::env::var_os("PATH")?;
            let names = ["chrome-headless-shell", "chromium", "google-chrome"];
            std::env::split_paths(&path).flat_map(|dir| names.map(|n| dir.join(n))).find(|p| p.is_file())
        };
        let playwright = || {
            let cache = PathBuf::from(std::env::var_os("HOME")?).join(".cache/ms-playwright");
            let mut shells: Vec<PathBuf> = std::fs::read_dir(cache)
                .ok()?
                .flatten()
                .map(|e| e.path().join("chrome-headless-shell-linux64/chrome-headless-shell"))
                .filter(|p| p.is_file())
                .collect();
            shells.sort();
            shells.pop()
        };
        let binary = named.or_else(on_path).or_else(playwright)?;
        Some(Self { binary, root, sessions: Default::default(), secrets: Secrets::default(), runners: Default::default() })
    }

    /// The same browser, knowing which secrets to keep out of what it
    /// returns and which agents browse from a machine of their own.
    pub fn with(mut self, secrets: Secrets, runners: crate::runner::Runners) -> Self {
        (self.secrets, self.runners) = (secrets, runners);
        self
    }

    fn sessions(&self) -> std::sync::MutexGuard<'_, std::collections::HashMap<String, Session>> {
        // The map is only ever inserted into and removed from, so it is sound after a panic.
        self.sessions.lock().unwrap_or_else(|e| e.into_inner())
    }

    /// The page kept under `name`, or a new browser for it. `reach` is
    /// where that one may connect to.
    pub(crate) async fn page(&self, name: &str, reach: Reach) -> Result<Session, ToolError> {
        let running = self.sessions().remove(name);
        match running {
            Some(session) => Ok(session),
            None => Session::open(&self.binary, &self.root.join(name).join(PROFILE_DIR), reach).await,
        }
    }

    pub(crate) fn keep(&self, name: &str, session: Session) {
        self.sessions().insert(name.to_string(), session);
    }

    /// Runs a script in the page kept under `name`, for tests of a page that
    /// changes by itself.
    #[doc(hidden)]
    pub async fn disturb(&self, name: &str, script: &str) -> Result<(), ToolError> {
        let mut page = self.page(name, Reach::Public).await?;
        page.eval(script).await?;
        self.keep(name, page);
        Ok(())
    }

    /// Closes the browser kept under `name`.
    pub(crate) fn close(&self, name: &str) {
        self.sessions().remove(name);
    }

    /// One step in `agent`'s browser, on its own machine if it has one.
    pub async fn step(&self, agent: &str, step: Step) -> Result<String, ToolError> {
        let output = match self.runners.machine(agent) {
            Some(machine) => self.runners.browser(machine, agent, &step).await,
            None => self.local(agent, step).await,
        };
        output.map(|text| self.secrets.scrub(&text))
    }

    /// One step in the browser this process runs for `agent`.
    pub async fn local(&self, agent: &str, step: Step) -> Result<String, ToolError> {
        if let Step::Open(url) = &step {
            let parsed = reqwest::Url::parse(url).map_err(|e| ToolError::Refused(format!("not a URL: {e}")))?;
            check_url(&parsed).map_err(ToolError::Refused)?;
        }
        let running = self.sessions().remove(agent);
        let mut session = match (running, &step) {
            (Some(session), _) => session,
            (None, Step::Open(_)) => Session::open(&self.binary, &self.root.join(agent).join(PROFILE_DIR), Reach::Public).await?,
            (None, _) => return Err(ToolError::Refused("no page is open: use browse with an address first".into())),
        };
        let outcome = match &step {
            Step::Open(url) => session.goto(url).await,
            Step::Act(action) => session.act(action).await,
            Step::Fill { field, value, site, .. } => session.fill(field, value, site).await,
        };
        // A browser that stopped answering is dropped, and the next call starts a new one.
        if !matches!(outcome, Err(ToolError::Io(_) | ToolError::Timeout)) {
            self.sessions().insert(agent.to_string(), session);
        }
        outcome
    }
}

#[async_trait]
impl Tool for Browser {
    fn capability(&self) -> &'static str {
        BROWSER_READ
    }
    fn description(&self) -> &'static str {
        "opens a public https page in the agent's own browser and reads it"
    }
    fn usage(&self) -> String {
        "the word browse followed by an https address, to open a page in your own browser and read it after its scripts have run (slower than fetch; use it when fetch returns an empty or script-only page, or when you need to click or type)".into()
    }
    fn providers(&self) -> &'static [&'static str] {
        &["browser"]
    }
    fn scope(&self, _agent: Option<&str>) -> String {
        "https://*".into()
    }
    fn resource(&self, _agent: &str, url: &str) -> String {
        url.to_string()
    }

    async fn call(&self, agent: &str, url: &str) -> Result<String, ToolError> {
        self.step(agent, Step::Open(url.to_string())).await
    }

    async fn release(&self, agent: &str) {
        self.sessions().remove(agent);
    }
}

/// Clicks and typing in the page an agent has open.
#[derive(Debug)]
pub struct BrowserAct(pub Arc<Browser>);

#[async_trait]
impl Tool for BrowserAct {
    fn capability(&self) -> &'static str {
        BROWSER_ACT
    }
    fn description(&self) -> &'static str {
        "clicks and types in the page the agent's browser has open"
    }
    fn usage(&self) -> String {
        "on the page browse opened: the word click followed by the visible text of a link or button; the word type followed by `field label | text`; or `press enter` (each of these three can wait for a person's approval)".into()
    }
    fn providers(&self) -> &'static [&'static str] {
        &["browser-hands"]
    }
    fn scope(&self, agent: Option<&str>) -> String {
        match agent {
            Some(name) => format!("browser://{name}/*"),
            None => "browser://*".into(),
        }
    }
    fn resource(&self, agent: &str, _action: &str) -> String {
        format!("browser://{agent}/page")
    }

    async fn call(&self, agent: &str, action: &str) -> Result<String, ToolError> {
        self.0.step(agent, Step::Act(action.to_string())).await
    }
}

/// Fills a stored secret into the page an agent has open.
#[derive(Debug)]
pub struct BrowserSecret(pub Arc<Browser>);

#[async_trait]
impl Tool for BrowserSecret {
    fn capability(&self) -> &'static str {
        BROWSER_SECRET
    }
    fn description(&self) -> &'static str {
        "fills a stored password or key into a page on the site it belongs to"
    }
    fn usage(&self) -> String {
        let names = self.0.secrets.0.iter().map(|(name, (site, _))| format!("{name} (for {site})")).collect::<Vec<_>>().join(", ");
        format!("to fill in a password or key you cannot see: the word type followed by `field label | secret:NAME`, where NAME is one of: {names}. Where its value appears afterwards you are shown `[hidden: the value of secret NAME]` in its place, which means the real value is there")
    }
    fn providers(&self) -> &'static [&'static str] {
        &["browser-secrets"]
    }
    fn scope(&self, _agent: Option<&str>) -> String {
        "secret://*".into()
    }
    fn resource(&self, _agent: &str, action: &str) -> String {
        // Names are stored in lower case, and an agent may write either.
        format!("secret://{}", action.rsplit_once("secret:").map_or(String::new(), |(_, name)| name.trim().to_ascii_lowercase()))
    }

    async fn call(&self, agent: &str, action: &str) -> Result<String, ToolError> {
        let parts = action.strip_prefix("type ").and_then(|rest| rest.split_once('|'));
        let named = parts.and_then(|(field, text)| Some((field.trim(), text.trim().strip_prefix("secret:")?.trim())));
        let Some((field, name)) = named else {
            return Err(ToolError::Refused("a secret is filled in with: type <field> | secret:<name>".into()));
        };
        let name = name.to_ascii_lowercase();
        let Some((site, value)) = self.0.secrets.0.get(&name) else {
            return Err(ToolError::Refused(format!("no secret is named {name:?}")));
        };
        let fill = Step::Fill { name: name.clone(), field: field.to_string(), value: value.clone(), site: site.clone() };
        self.0.step(agent, fill).await
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn files_go_in_and_out_of_an_agent_directory_and_never_through_its_links() {
        let tmp = std::env::temp_dir().join(format!("mycel-files-{}", uuid::Uuid::now_v7()));
        let (dir, outside) = (tmp.join("worker-1"), tmp.join("outside"));
        std::fs::create_dir_all(dir.join(PROFILE_DIR)).unwrap();
        std::fs::create_dir_all(&outside).unwrap();
        std::fs::write(outside.join("secret"), "host").unwrap();
        std::fs::write(dir.join(PROFILE_DIR).join("Cookies"), "c").unwrap();

        put_file(&dir, ATTACHMENTS, "data.csv", b"a,b", 1 << 20).unwrap();
        assert_eq!(read_file(&dir, "attachments/data.csv").unwrap(), b"a,b");
        for bad in ["../x", ".env", "a/b", ""] {
            assert!(put_file(&dir, ATTACHMENTS, bad, b"x", 1 << 20).is_err(), "{bad}");
        }
        assert!(put_file(&dir, ATTACHMENTS, "big", b"0123456789", 5).unwrap_err().to_string().contains("limit"));

        // The agent leaves links behind: one file, one out of its directory.
        std::os::unix::fs::symlink(outside.join("secret"), dir.join("attachments/planted")).unwrap();
        std::os::unix::fs::symlink(&outside, dir.join("way-out")).unwrap();
        let listed: Vec<String> = list_files(&dir).into_iter().map(|f| f.path).collect();
        assert_eq!(listed, ["attachments/data.csv"], "no links, and not the browser profile");
        for path in ["attachments/planted", "way-out/secret", "../outside/secret", "/etc/hostname", ".browser/Cookies", "attachments", "nope"] {
            assert!(read_file(&dir, path).is_err(), "{path}");
        }
        // A file put where a link is replaces the link and leaves its target alone.
        put_file(&dir, ATTACHMENTS, "planted", b"mine", 1 << 20).unwrap();
        assert_eq!(std::fs::read_to_string(outside.join("secret")).unwrap(), "host");
        assert_eq!(read_file(&dir, "attachments/planted").unwrap(), b"mine");
        // A link where the folder should be is never written through.
        std::fs::remove_dir_all(dir.join("attachments")).unwrap();
        std::os::unix::fs::symlink(&outside, dir.join("attachments")).unwrap();
        assert!(put_file(&dir, ATTACHMENTS, "x", b"x", 1 << 20).is_err());
        assert!(put_file(&dir, "elsewhere", "x", b"x", 1 << 20).is_err());
        assert!(!outside.join("x").exists());
        std::fs::remove_dir_all(&tmp).unwrap();
    }

    #[test]
    fn a_plan_is_a_shell_command_unless_it_asks_to_fetch_a_url() {
        assert_eq!(parse_call(" ls -la "), (SHELL_EXEC, "ls -la"));
        assert_eq!(parse_call("fetch https://example.com/a?b=1"), (WEB_FETCH, "https://example.com/a?b=1"));
        assert_eq!(parse_call("fetch <https://example.com/>"), (WEB_FETCH, "https://example.com/"));
        assert_eq!(parse_call("browse https://example.com/app"), (BROWSER_READ, "https://example.com/app"));
        assert!(is_web(WEB_FETCH) && is_web(BROWSER_READ) && !is_web(SHELL_EXEC));
        assert_eq!(parse_call("inbox"), (MAIL_READ, ""));
        assert_eq!(parse_call("mail dana@example.com | Hi | See you at 3"), (MAIL_SEND, "dana@example.com | Hi | See you at 3"));
        // The shell's own `mail` and anything that only mentions an inbox stay shell commands.
        assert_eq!(parse_call("mail --version").0, SHELL_EXEC);
        assert_eq!(parse_call("ls inbox").0, SHELL_EXEC);
        for act in ["click Sign in", "type Email | dana@example.com", "press enter"] {
            assert_eq!(parse_call(act), (BROWSER_ACT, act));
        }
        assert_eq!(parse_call("type python3").0, SHELL_EXEC);
        assert_eq!(parse_call("type Password | secret:github"), (BROWSER_SECRET, "type Password | secret:github"));
        // Not a URL, or more than a URL: left to the shell, which has no network.
        assert_eq!(parse_call("fetch the logs"), (SHELL_EXEC, "fetch the logs"));
        assert_eq!(parse_call("download https://example.com/a.tar.gz | repo.tar.gz"), (WEB_DOWNLOAD, "https://example.com/a.tar.gz | repo.tar.gz"));
        assert_eq!(download_parts("<https://example.com/a.tar.gz> | repo.tar.gz"), ("https://example.com/a.tar.gz", Some("repo.tar.gz")));
        assert_eq!(download_parts("https://example.com/a.csv"), ("https://example.com/a.csv", None));
        assert_eq!(parse_call("download the report"), (SHELL_EXEC, "download the report"));
        assert_eq!(parse_call("use github.create_issue | {\"title\": \"x\"}"), (INTEGRATION_CALL, "github.create_issue | {\"title\": \"x\"}"));
        assert_eq!(parse_call("use the force"), (SHELL_EXEC, "use the force"));
        assert_eq!(parse_call("fetch https://a.example && rm -rf x").0, SHELL_EXEC);
    }

    #[test]
    fn only_public_https_addresses_can_be_fetched() {
        for ip in ["127.0.0.1", "10.0.0.5", "192.168.1.1", "169.254.169.254", "100.64.0.1", "0.0.0.0", "::1", "fc00::1", "fe80::1", "::ffff:127.0.0.1"] {
            assert!(!is_public(ip.parse().unwrap()), "{ip} must be refused");
        }
        assert!(is_public("93.184.215.14".parse().unwrap()));
        assert!(is_public("2606:2800:21f:cb07:6820:80da:af6b:8b2c".parse().unwrap()));

        let check = |u: &str| check_url(&reqwest::Url::parse(u).unwrap());
        assert!(check("https://example.com/").is_ok());
        assert!(check("http://example.com/").is_err());
        assert!(check("https://127.0.0.1/").is_err());
        assert!(check("https://[::1]/").is_err());
        assert!(check("file:///etc/passwd").is_err());
    }

    #[test]
    fn page_text_drops_markup_and_scripts() {
        let html = "<html><head><style>p{color:red}</style><SCRIPT>var a = '<b>';</SCRIPT></head><body><h1>Title</h1><p>One &amp; two&nbsp;é</p></body>";
        assert_eq!(html_to_text(html), "Title One & two é");
        // Entities by name and by number. One that is unknown, unfinished or a control character stays as written.
        assert_eq!(html_to_text("<p>It&#39;s &#x201C;fine&#x201d;&nbsp;&mdash; 5 &lt; 6 &amp;amp; R&D &bogus; &#7; &#xZZ; &</p>"), "It's \u{201c}fine\u{201d} \u{2014} 5 < 6 &amp; R&D &bogus; &#7; &#xZZ; &");
    }

    /// Needs the internet, so it only runs when asked for:
    /// `cargo test -p mycel-server -- --ignored`.
    #[tokio::test]
    #[ignore]
    async fn a_public_page_is_read_as_text() {
        let text = WebFetch::new().unwrap().call("worker-1", "https://example.com/").await.unwrap();
        assert!(text.contains("Example Domain") && !text.contains('<'), "{text}");
        // The same page saved as a file lands in the agent's downloads folder, and nowhere else.
        let root = std::env::temp_dir().join(format!("mycel-test-{}", uuid::Uuid::now_v7()));
        let shell = Arc::new(Shell { root: root.clone(), sandbox: Sandbox::detect().await, quota_bytes: QUOTA_BYTES, runners: Default::default() });
        let download = Download::new(shell).unwrap();
        let said = download.call("worker-1", "https://example.com/ | page.html").await.unwrap();
        assert!(said.starts_with("saved downloads/page.html"), "{said}");
        assert!(std::fs::read_to_string(root.join("worker-1/downloads/page.html")).unwrap().contains("Example Domain"));
        assert!(download.call("worker-1", "https://example.com/ | ../page.html").await.is_err());
        assert!(download.call("worker-1", "http://127.0.0.1/ | x").await.is_err());
        let _ = std::fs::remove_dir_all(root);
    }

    /// Needs the internet and an installed Chromium, so it only runs when asked for.
    #[tokio::test]
    #[ignore]
    async fn the_browser_reads_a_public_page_and_keeps_a_profile_per_agent() {
        let root = std::env::temp_dir().join(format!("mycel-test-{}", uuid::Uuid::now_v7()));
        let browser = Browser::detect(root.clone()).await.expect("no Chromium found");
        let browser = Arc::new(browser);
        let text = browser.call("worker-1", "https://example.com/").await.unwrap();
        assert!(text.starts_with("https://example.com/\nExample Domain\n\n") && text.contains("documentation examples") && !text.contains('<'), "{text}");
        assert!(root.join("worker-1/.browser").is_dir() && !root.join("worker-2").exists());
        // The page stays open: a click follows its link, through the same proxy.
        let hands = BrowserAct(browser.clone());
        let next = hands.call("worker-1", "click learn more").await.unwrap();
        assert!(next.starts_with("https://www.iana.org/"), "{next}");
        // Another agent has no page open, and this machine stays out of reach.
        assert!(matches!(hands.call("worker-2", "click learn more").await, Err(ToolError::Refused(_))));
        assert!(browser.call("worker-1", "https://127.0.0.1/").await.is_err());
        browser.release("worker-1").await;
        assert!(matches!(hands.call("worker-1", "press enter").await, Err(ToolError::Refused(_))));
        std::fs::remove_dir_all(&root).unwrap();
    }

    #[tokio::test]
    async fn the_browser_clicks_types_and_submits_a_form() {
        use axum::response::Html;
        use axum::routing::get;
        let root = std::env::temp_dir().join(format!("mycel-test-{}", uuid::Uuid::now_v7()));
        let Some(browser) = Browser::detect(root.clone()).await else {
            eprintln!("skipped: no Chromium on this machine");
            return;
        };
        let site = axum::Router::new()
            .route("/", get(|| async { Html(r#"<h1>Welcome</h1><a href="/form">Sign  in</a>"#) }))
            .route("/form", get(|| async { Html(r#"<form action="/done"><label>Email <input name="email" value="old"></label><input placeholder="Search terms" name="q"><input type="password" aria-label="Password" name="pw"><button>Go</button></form>"#) }))
            .route("/done", get(|axum::extract::RawQuery(query): axum::extract::RawQuery| async move { Html(format!("<p>got {}</p>", query.unwrap_or_default())) }));
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let address = listener.local_addr().unwrap();
        let base = format!("http://{address}");
        tokio::spawn(async move { axum::serve(listener, site).await.unwrap() });

        let mut page = Session::open(&browser.binary, &root.join("profile"), Reach::Only(address)).await.unwrap();
        assert_eq!(page.goto(&base).await.unwrap(), format!("{base}/\n\n\nWelcome\nSign in"));
        assert!(page.act("click sign in").await.unwrap().starts_with(&format!("{base}/form")));
        // Typing replaces what the field held.
        let typed = page.act("type email | dana@example.com").await.unwrap();
        assert!(typed.contains("Fields on this page:\nEmail = dana@example.com\nSearch terms = (empty)\nPassword = (empty)"), "{typed}");
        page.act("type Search terms | two words").await.unwrap();
        // A secret goes in on its own site and nowhere else.
        assert!(page.fill("Password", "hunter2", "example.com").await.unwrap_err().to_string().contains("only filled in on example.com"));
        assert!(page.fill("Password", "hunter2", "127.0.0.1").await.unwrap().contains("Password = (filled in, hidden)"));
        let done = page.act("press enter").await.unwrap();
        assert!(done.contains("got email=dana%40example.com&q=two+words&pw=hunter2"), "{done}");
        // A label that is not there is an error that says what is.
        page.goto(&base).await.unwrap();
        let wrong = page.act("click buy now").await.unwrap_err().to_string();
        assert!(wrong.contains("The page has: sign in"), "{wrong}");
        assert!(page.act("scroll down").await.is_err());
        std::fs::remove_dir_all(&root).unwrap();
    }

    #[tokio::test]
    async fn a_form_is_sent_once_even_if_the_page_keeps_its_connections_busy() {
        use std::sync::atomic::{AtomicUsize, Ordering::SeqCst};
        use tokio::io::{AsyncReadExt, AsyncWriteExt};
        let root = std::env::temp_dir().join(format!("mycel-test-{}", uuid::Uuid::now_v7()));
        let Some(browser) = Browser::detect(root.clone()).await else {
            eprintln!("skipped: no Chromium on this machine");
            return;
        };
        // Its own requests give the form a connection that was used before, and the site drops that one without an answer.
        const PAGE: &str = "<form method=post action=/take><input name=a value=b><button>Send</button></form><script>setInterval(() => { for (let i = 0; i < 3; i++) fetch('/ping').catch(() => 0) }, 15)</script>";
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let address = listener.local_addr().unwrap();
        let taken = Arc::new(AtomicUsize::new(0));
        let count = taken.clone();
        tokio::spawn(async move {
            while let Ok((mut conn, _)) = listener.accept().await {
                let count = count.clone();
                tokio::spawn(async move {
                    let mut seen = vec![0; 8192];
                    while let Ok(n @ 1..) = conn.read(&mut seen).await {
                        if seen[..n].starts_with(b"POST") {
                            count.fetch_add(1, SeqCst);
                            return;
                        }
                        let body = if seen[..n].starts_with(b"GET / ") { PAGE } else { "" };
                        let _ = conn.write_all(format!("HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: {}\r\n\r\n{body}", body.len()).as_bytes()).await;
                    }
                });
            }
        });
        let page = Session::open(&browser.binary, &root.join("profile"), Reach::Only(address)).await.unwrap();
        // What a browser in a container that is gone leaves behind.
        drop(page);
        let lock = root.join("profile/SingletonLock");
        let _ = std::fs::remove_file(&lock);
        std::os::unix::fs::symlink("gone-1", &lock).unwrap();
        let mut page = Session::open(&browser.binary, &root.join("profile"), Reach::Only(address)).await.unwrap();
        for sent in 1..=5 {
            assert!(page.goto(&format!("http://{address}/")).await.is_ok());
            let _ = page.act("click send").await;
            tokio::time::sleep(Duration::from_millis(500)).await;
            assert_eq!(taken.load(SeqCst), sent);
        }
        std::fs::remove_dir_all(&root).unwrap();
    }

    #[test]
    fn a_secret_belongs_to_one_site_and_never_shows_in_text() {
        let secrets = Secrets::parse([("GITHUB".to_string(), "github.com:hunter2:x".to_string())]).unwrap();
        assert_eq!(secrets.0["github"], ("github.com".to_string(), "hunter2:x".to_string()));
        assert_eq!(secrets.scrub("you typed hunter2:x here"), "you typed [hidden: the value of secret github] here");
        assert!(!format!("{secrets:?}").contains("hunter2"));
        let fill = Step::Fill { name: "github".into(), field: "Password".into(), value: "hunter2:x".into(), site: "github.com".into() };
        assert!(!format!("{fill:?}").contains("hunter2"));
        for bad in ["hunter2", "github.com:", "not a site:x", "localhost:x"] {
            assert!(Secrets::parse([("a".to_string(), bad.to_string())]).is_err(), "{bad}");
        }
    }

    #[tokio::test]
    async fn the_browser_proxy_only_tunnels_to_public_https() {
        use tokio::io::{AsyncReadExt, AsyncWriteExt};
        let ask = async |wire: &Wire, host: &str, port: u16| {
            let mut conn = tokio::net::TcpStream::connect(wire.addr).await.unwrap();
            let mut request = vec![5, 1, 0, 5, 1, 0, 3, host.len() as u8];
            request.extend(host.bytes().chain(port.to_be_bytes()));
            conn.write_all(&request).await.unwrap();
            let mut reply = [0u8; 12];
            conn.read_exact(&mut reply).await.unwrap();
            (reply[3] == 0, conn)
        };
        // This machine, a private network, the cloud metadata address and a
        // port other than 443 are all refused.
        let wire = Wire::open(Reach::Public).await.unwrap();
        for (host, port) in [("127.0.0.1", 443), ("localhost", 443), ("10.0.0.1", 443), ("169.254.169.254", 443), ("::1", 443), ("1.1.1.1", 22)] {
            assert!(!ask(&wire, host, port).await.0, "{host}:{port}");
        }
        // The practice insurer's browser reaches that one address and nothing else.
        let site = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let other = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let wire = Wire::open(Reach::Only(site.local_addr().unwrap())).await.unwrap();
        assert!(!ask(&wire, "127.0.0.1", other.local_addr().unwrap().port()).await.0);
        let (open, mut conn) = ask(&wire, "127.0.0.1", site.local_addr().unwrap().port()).await;
        assert!(open);
        // Renewing cuts what is open, and the next connection works again.
        wire.renew().await;
        let mut rest = Vec::new();
        assert!(conn.read_to_end(&mut rest).await.is_err() || rest.is_empty());
        assert!(ask(&wire, "127.0.0.1", site.local_addr().unwrap().port()).await.0);
    }

    #[tokio::test]
    async fn a_name_that_resolves_to_this_machine_is_refused() {
        let fetch = WebFetch::new().unwrap();
        assert!(matches!(fetch.call("worker-1", "https://127.0.0.1/").await, Err(ToolError::Refused(_))));
        assert!(fetch.call("worker-1", "https://localhost/").await.is_err());
    }
}

//! Tools an agent can be granted. A tool is one capability plus the resource
//! each call touches; the caller checks both (grant chain, then policy)
//! before `call` runs. A terminal, a web reader and (where Chromium is
//! installed) a browser live here; the mailbox tools are in `mail`.

use std::net::{IpAddr, SocketAddr};
use std::path::PathBuf;
use std::sync::Arc;
use std::time::Duration;

use async_trait::async_trait;

pub const SHELL_EXEC: &str = "tool.shell_exec";
pub const WEB_FETCH: &str = "web.fetch";
pub const BROWSER_READ: &str = "browser.read";
pub const MAIL_READ: &str = "mail.read";
pub const MAIL_SEND: &str = "mail.send";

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
}

#[async_trait]
pub trait Tool: Send + Sync {
    /// The capability policy decides on.
    fn capability(&self) -> &'static str;
    fn description(&self) -> &'static str;
    /// How an agent asks for this tool, as one clause of the model's instructions.
    fn usage(&self) -> &'static str;
    /// Registry names of the interchangeable backends for this tool.
    fn providers(&self) -> &'static [&'static str];
    /// The resources a grant covers for this tool: one agent's own, or with
    /// `None` the whole fleet's (the coordinator's root grant).
    fn scope(&self, agent: Option<&str>) -> String;
    /// The resource one call touches.
    fn resource(&self, agent: &str, input: &str) -> String;
    async fn call(&self, agent: &str, input: &str) -> Result<String, ToolError>;
}

/// What the model asked for: `fetch <url>` reads a web page, `browse <url>`
/// opens it in the agent's browser, `inbox` reads the agent's mail,
/// `mail to | subject | body` sends one, anything else is a shell command.
pub fn parse_call(plan: &str) -> (&'static str, &str) {
    let plan = plan.trim();
    if plan == "inbox" {
        return (MAIL_READ, "");
    }
    if let Some(message) = plan.strip_prefix("mail ").filter(|m| m.contains('@') && m.contains('|')) {
        return (MAIL_SEND, message.trim());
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

/// Whether a tool reaches outside the agent's sandbox (the web, mail): it
/// can bring untrusted text in and carry data out.
pub fn is_web(capability: &str) -> bool {
    capability != SHELL_EXEC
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

/// Per-command ceilings: 20 seconds of CPU, 100 MB per file written and
/// 4 GB of address space.
const LIMITS: &str = "ulimit -t 20; ulimit -f 204800; ulimit -v 4194304";

fn bwrap(dir: &std::path::Path, command: &str) -> tokio::process::Command {
    let mut cmd = tokio::process::Command::new("bwrap");
    cmd.args(["--unshare-all", "--die-with-parent", "--new-session", "--clearenv"])
        .args(["--setenv", "PATH", "/usr/bin:/bin", "--setenv", "HOME", "/workspace"])
        .args(["--ro-bind", "/usr", "/usr"]);
    for dir in ["/bin", "/lib", "/lib64", "/sbin", "/etc/alternatives"] {
        cmd.args(["--ro-bind-try", dir, dir]);
    }
    cmd.args(["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--bind"])
        .arg(dir)
        .args(["/workspace", "--chdir", "/workspace", "sh", "-c"])
        .arg(format!("{LIMITS}\n{command}"));
    cmd
}

impl Sandbox {
    pub async fn detect() -> Self {
        if std::env::var("MYCEL_SANDBOX").as_deref() == Ok("none") {
            return Sandbox::None;
        }
        let probe = bwrap(&std::env::temp_dir(), "true")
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
/// which is kept between objectives.
// MINIMAL: limits are per command (10 seconds, plus `LIMITS`). Nothing caps
// an agent directory's total size or its process count; that needs cgroups
// or a quota, before agents run untrusted workloads.
#[derive(Debug)]
pub struct Shell {
    pub root: PathBuf,
    pub sandbox: Sandbox,
}

#[async_trait]
impl Tool for Shell {
    fn capability(&self) -> &'static str {
        SHELL_EXEC
    }
    fn description(&self) -> &'static str {
        "a terminal in the agent's own sandboxed directory"
    }
    fn usage(&self) -> &'static str {
        "a single shell command, which runs in your own sandboxed directory (files you write stay there, there is no network)"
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
        let dir = self.root.join(agent);
        tokio::fs::create_dir_all(&dir).await?;
        let mut cmd = match &self.sandbox {
            Sandbox::Bubblewrap => bwrap(&dir, command),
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
        let output = tokio::time::timeout(Duration::from_secs(10), child.wait_with_output())
            .await
            .map_err(|_| ToolError::Timeout)??;

        let mut combined = String::from_utf8_lossy(&output.stdout).into_owned();
        if !output.stderr.is_empty() {
            combined.push_str("\n[stderr]\n");
            combined.push_str(&String::from_utf8_lossy(&output.stderr));
        }
        // The verifier reads this, so a failed command must say so.
        if !output.status.success() {
            combined.push_str(&format!("\n[{}]", output.status));
        }
        Ok(clip(&combined))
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
fn check_url(url: &reqwest::Url) -> Result<(), String> {
    if url.scheme() != "https" {
        return Err(format!("only https pages can be fetched, not {}", url.scheme()));
    }
    let host = url.host_str().unwrap_or_default();
    match host.trim_matches(['[', ']']).parse::<IpAddr>() {
        Ok(ip) if !is_public(ip) => Err(format!("{host} is not a public address")),
        _ => Ok(()),
    }
}

/// Drops tags and the contents of script and style, so the text of a page
/// fits the output limit.
// MINIMAL: no layout and only five entities. Swap in a headless browser when
// agents need rendered pages, sign-in or clicks.
fn html_to_text(html: &str) -> String {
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
    let text = out.split_whitespace().collect::<Vec<_>>().join(" ");
    text.replace("&nbsp;", " ")
        .replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&quot;", "\"")
        .replace("&amp;", "&")
}

/// Reads one public https page and returns its text.
#[derive(Debug)]
pub struct WebFetch {
    client: reqwest::Client,
}

impl WebFetch {
    pub fn new() -> anyhow::Result<Self> {
        let client = reqwest::Client::builder()
            .user_agent("mycel-agent")
            .timeout(Duration::from_secs(15))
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
            .build()?;
        Ok(Self { client })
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
    fn usage(&self) -> &'static str {
        "the word fetch followed by an https address, to read one public web page as plain text"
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

/// A forward proxy that only connects to public addresses on port 443. The
/// browser sends everything through it (the page, redirects, scripts,
/// whatever those scripts request), so nothing a page does can reach this
/// machine or its network.
async fn public_only_proxy() -> std::io::Result<SocketAddr> {
    let listener = tokio::net::TcpListener::bind(("127.0.0.1", 0)).await?;
    let addr = listener.local_addr()?;
    tokio::spawn(async move {
        while let Ok((client, _)) = listener.accept().await {
            tokio::spawn(async move {
                let _ = tunnel(client).await;
            });
        }
    });
    Ok(addr)
}

async fn tunnel(mut client: tokio::net::TcpStream) -> std::io::Result<()> {
    use tokio::io::{AsyncReadExt, AsyncWriteExt};
    // The request head: `CONNECT host:443 HTTP/1.1` and headers.
    let mut head = Vec::new();
    let mut byte = [0u8; 1];
    while !head.ends_with(b"\r\n\r\n") {
        if head.len() > 8192 || client.read(&mut byte).await? == 0 {
            return Ok(());
        }
        head.push(byte[0]);
    }
    let head = String::from_utf8_lossy(&head);
    let mut words = head.split_whitespace();
    let target = match (words.next(), words.next()) {
        (Some("CONNECT"), Some(target)) if target.ends_with(":443") => target.to_string(),
        _ => return client.write_all(b"HTTP/1.1 403 Forbidden\r\n\r\n").await,
    };
    let public = tokio::net::lookup_host(&target)
        .await
        .ok()
        .and_then(|mut found| found.find(|addr| is_public(addr.ip())));
    let Some(addr) = public else {
        return client.write_all(b"HTTP/1.1 403 Forbidden\r\n\r\n").await;
    };
    let mut upstream = tokio::net::TcpStream::connect(addr).await?;
    client.write_all(b"HTTP/1.1 200 Connection established\r\n\r\n").await?;
    tokio::io::copy_bidirectional(&mut client, &mut upstream).await?;
    Ok(())
}

/// A browser per agent: each agent has its own profile (cookies, storage),
/// kept between objectives. Pages are opened headless and read after their
/// scripts have run.
// MINIMAL: reads only. Clicking, typing and signing in need a session driven
// over the DevTools protocol; the per-agent profile is already in place for it.
#[derive(Debug)]
pub struct Browser {
    binary: PathBuf,
    root: PathBuf,
    proxy: SocketAddr,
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
        let proxy = public_only_proxy().await.ok()?;
        Some(Self { binary, root, proxy })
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
    fn usage(&self) -> &'static str {
        "the word browse followed by an https address, to open a page in your own browser and read it after its scripts have run (slower than fetch; use it when fetch returns an empty or script-only page)"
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
        let parsed = reqwest::Url::parse(url).map_err(|e| ToolError::Refused(format!("not a URL: {e}")))?;
        check_url(&parsed).map_err(ToolError::Refused)?;
        let profile = self.root.join(agent).join(".browser");
        tokio::fs::create_dir_all(&profile).await?;
        let child = tokio::process::Command::new(&self.binary)
            .args(["--headless", "--disable-gpu", "--no-first-run", "--disable-quic", "--dns-prefetch-disable"])
            .arg(format!("--user-data-dir={}", profile.display()))
            // Everything goes through the public-only proxy, loopback included.
            .arg(format!("--proxy-server=http://{}", self.proxy))
            .args(["--proxy-bypass-list=<-loopback>", "--force-webrtc-ip-handling-policy=disable_non_proxied_udp"])
            .args(["--virtual-time-budget=5000", "--dump-dom"])
            .arg(parsed.as_str())
            .kill_on_drop(true)
            .stdin(std::process::Stdio::null())
            .stdout(std::process::Stdio::piped())
            .stderr(std::process::Stdio::null())
            .spawn()?;
        let output = tokio::time::timeout(Duration::from_secs(30), child.wait_with_output())
            .await
            .map_err(|_| ToolError::Timeout)??;
        let text = html_to_text(&String::from_utf8_lossy(&output.stdout));
        if text.is_empty() {
            return Err(ToolError::Refused(format!("the browser could not load {url}")));
        }
        Ok(clip(&text))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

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
        // Not a URL, or more than a URL: left to the shell, which has no network.
        assert_eq!(parse_call("fetch the logs"), (SHELL_EXEC, "fetch the logs"));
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
    }

    /// Needs the internet, so it only runs when asked for:
    /// `cargo test -p mycel-server -- --ignored`.
    #[tokio::test]
    #[ignore]
    async fn a_public_page_is_read_as_text() {
        let text = WebFetch::new().unwrap().call("worker-1", "https://example.com/").await.unwrap();
        assert!(text.contains("Example Domain") && !text.contains('<'), "{text}");
    }

    /// Needs the internet and an installed Chromium, so it only runs when asked for.
    #[tokio::test]
    #[ignore]
    async fn the_browser_reads_a_public_page_and_keeps_a_profile_per_agent() {
        let root = std::env::temp_dir().join(format!("mycel-test-{}", uuid::Uuid::now_v7()));
        let browser = Browser::detect(root.clone()).await.expect("no Chromium found");
        let text = browser.call("worker-1", "https://example.com/").await.unwrap();
        assert!(text.contains("Example Domain") && !text.contains('<'), "{text}");
        assert!(root.join("worker-1/.browser").is_dir() && !root.join("worker-2").exists());
        std::fs::remove_dir_all(&root).unwrap();
    }

    #[tokio::test]
    async fn the_browser_proxy_only_tunnels_to_public_https() {
        use tokio::io::{AsyncReadExt, AsyncWriteExt};
        let proxy = public_only_proxy().await.unwrap();
        let ask = async |request: &str| {
            let mut conn = tokio::net::TcpStream::connect(proxy).await.unwrap();
            conn.write_all(request.as_bytes()).await.unwrap();
            let mut reply = [0u8; 12];
            conn.read_exact(&mut reply).await.unwrap();
            String::from_utf8_lossy(&reply).into_owned()
        };
        // This machine, a private network, the cloud metadata address, a
        // port other than 443 and plain http are all refused.
        for target in ["127.0.0.1:443", "localhost:443", "10.0.0.1:443", "169.254.169.254:443", "[::1]:443", "example.com:22"] {
            assert_eq!(ask(&format!("CONNECT {target} HTTP/1.1\r\n\r\n")).await, "HTTP/1.1 403", "{target}");
        }
        assert_eq!(ask("GET http://example.com/ HTTP/1.1\r\n\r\n").await, "HTTP/1.1 403");
    }

    #[tokio::test]
    async fn a_name_that_resolves_to_this_machine_is_refused() {
        let fetch = WebFetch::new().unwrap();
        assert!(matches!(fetch.call("worker-1", "https://127.0.0.1/").await, Err(ToolError::Refused(_))));
        assert!(fetch.call("worker-1", "https://localhost/").await.is_err());
    }
}

//! The solvers in `python/` as the server runs them: by an agent, over
//! REST and over MCP, always in the sandbox. They need a Python with mycel
//! installed, named in `MYCEL_TEST_PYTHON`, so they run with
//! `MYCEL_TEST_PYTHON=... cargo test -p mycel-server --test solvers -- --ignored`.

use std::sync::Arc;
use std::time::Duration;

use base64::Engine as _;
use mycel_server::provider::{Call, ModelProvider, Next};
use mycel_server::solvers::{Request, Solve};
use mycel_server::state::AppState;
use mycel_server::tool::Tool;
use mycel_server::{Settings, SolverPython, build_with, open_db, orchestrate, routes, solvers};
use serde_json::{Value, json};

/// Makes one call and reports its output.
struct OneCall(&'static str);

#[async_trait::async_trait]
impl ModelProvider for OneCall {
    async fn complete(&self, _system: &str, user: &str) -> anyhow::Result<String> {
        Ok(user.to_string())
    }
    fn name(&self) -> &str {
        "one-call"
    }
    async fn decompose(&self, objective: &str) -> anyhow::Result<Vec<String>> {
        Ok(vec![objective.to_string()])
    }
    async fn next(&self, _task: &str, calls: &[Call], tools: &str, _notes: &str) -> anyhow::Result<Next> {
        assert!(tools.contains("solve <solver>") && tools.contains("document-audit"), "an agent is told how to solve: {tools}");
        Ok(calls.last().map_or(Next::Call(self.0.to_string()), |(_, output)| Next::Done(output.clone())))
    }
    async fn verify(&self, _task: &str, _calls: &[Call], _result: &str) -> anyhow::Result<bool> {
        Ok(true)
    }
}

async fn server(call: &'static str) -> Arc<AppState> {
    let python = std::env::var("MYCEL_TEST_PYTHON").expect("set MYCEL_TEST_PYTHON to a Python with mycel installed");
    build_with(open_db(":memory:").unwrap(), Arc::new(OneCall(call)), Settings { solvers: SolverPython::Use(python), ..Default::default() }).await.unwrap()
}

const INVOICES: &str = "invoice_id,vendor,date,total\nA-1001,Acme Ltd,2025-01-01,100.10\nA-1002,Acme Ltd,2025-01-02,200.20\n";
const PAYMENTS: &str = "payment_id,date,payee,amount,reference\nP1,2025-01-20,ACME LTD,300.30,\nP2,2025-03-20,Acme Ltd,55.00,\n";

async fn finished(state: &AppState, id: &str) -> Value {
    for _ in 0..600 {
        let solve = solvers::get(state, id.into()).await.unwrap().unwrap();
        if solve["status"] != "running" {
            return solve;
        }
        tokio::time::sleep(Duration::from_millis(100)).await;
    }
    panic!("solve {id} did not finish");
}

#[tokio::test]
#[ignore = "needs MYCEL_TEST_PYTHON"]
async fn an_agent_solves_its_own_files_under_its_grant() {
    let state = server("solve document-audit | {\"datasets\": {\"invoices\": \"attachments/invoices.csv\", \"payments\": \"attachments/payments.csv\"}}").await;
    let files = [("invoices.csv", INVOICES), ("payments.csv", PAYMENTS)];
    let request = orchestrate::ObjectiveRequest {
        objective: "reconcile the invoices".into(),
        attachments: files.map(|(name, text)| orchestrate::Attachment { name: name.into(), content: text.into() }).to_vec(),
        ..Default::default()
    };
    let id = orchestrate::submit_in(&state, None, request).await.unwrap();
    let mut events: Vec<(String, Value)> = Vec::new();
    for _ in 0..600 {
        let ws = id.clone();
        events = state
            .db
            .run(move |conn| conn.prepare("SELECT kind, payload FROM events WHERE workspace_id = ?1 ORDER BY seq")?.query_map([&ws], |r| Ok((r.get(0)?, r.get::<_, String>(1)?)))?.collect::<Result<Vec<_>, _>>())
            .await
            .unwrap()
            .into_iter()
            .map(|(kind, payload)| (kind, serde_json::from_str(&payload).unwrap()))
            .collect();
        if events.iter().any(|(k, _)| k == "objective.completed" || k == "objective.failed") {
            break;
        }
        tokio::time::sleep(Duration::from_millis(100)).await;
    }
    let of = |kind: &str| events.iter().find(|(k, _)| k == kind).map(|(_, p)| p.clone()).unwrap_or_else(|| panic!("no {kind} in {events:?}"));
    let decision = of("policy.decision");
    assert_eq!((decision["action"].as_str(), decision["outcome"].as_str()), (Some("solver.run"), Some("ALLOW")), "{decision}");
    assert_eq!(decision["resource"], "solver://worker-1/document-audit");
    let ran = of("tool.executed");
    assert_eq!(ran["ok"], true, "{ran}");
    let output: Value = serde_json::from_str(ran["output"].as_str().unwrap()).unwrap();
    assert_eq!(output["status"], "solved");
    assert!(output["findings"].to_string().contains("P2"), "the payment that belongs to no invoice is found: {output}");
    // The whole run is in the agent's own directory, for it to read on.
    assert!(state.shell.files("worker-1").await.unwrap().iter().any(|f| f.path == output["full_result"].as_str().unwrap()));
}

#[tokio::test]
#[ignore = "needs MYCEL_TEST_PYTHON"]
async fn a_solver_sees_nothing_but_the_agents_own_directory() {
    let state = server("").await;
    let tool = Solve { solvers: state.solvers.clone().unwrap(), shell: state.shell.clone() };
    let secret = std::env::temp_dir().join(format!("mycel-secret-{}.csv", std::process::id()));
    std::fs::write(&secret, INVOICES).unwrap();
    let ask = |path: String| format!("document-audit | {}", json!({ "datasets": { "invoices": path, "payments": path } }));
    let outside = tool.call("worker-1", &ask(secret.display().to_string())).await.unwrap();
    std::fs::remove_file(&secret).unwrap();
    assert!(outside.contains("needs_input") && outside.contains("does not exist"), "{outside}");
    // A link to a file of the host leads nowhere either.
    std::os::unix::fs::symlink("/etc/hostname", state.shell.root.join("worker-1/link.csv")).unwrap();
    assert!(tool.call("worker-1", &ask("link.csv".into())).await.unwrap().contains("does not exist"));
    // Neither the name nor the problem can carry a command.
    for call in ["document-audit; id | {}", "../x | {}", "nothing | {\"datasets\": {}}", "document-audit | {not json}"] {
        assert!(tool.call("worker-1", call).await.is_err(), "{call}");
    }
    assert!(!state.shell.files("worker-1").await.unwrap().iter().any(|f| f.path.starts_with(".problem")), "the problem file is removed");
}

#[tokio::test]
#[ignore = "needs MYCEL_TEST_PYTHON"]
async fn a_person_solves_over_rest_and_another_agent_over_mcp() {
    let state = server("").await;
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let base = format!("http://{}", listener.local_addr().unwrap());
    let app = routes::router(state.clone());
    tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
    let http = reqwest::Client::new();

    let known: Value = http.get(format!("{base}/api/solvers")).send().await.unwrap().json().await.unwrap();
    assert_eq!((known["installed"].as_bool(), known["solvers"].as_array().unwrap().len()), (Some(true), 12));

    let encode = |text: &str| base64::engine::general_purpose::STANDARD.encode(text);
    let post = |body: Value| http.post(format!("{base}/api/solves")).json(&body).send();
    let paper = "Acme Ltd\nInvoice Number: A-1001\nTotal: 90.10\n";
    let sent = post(json!({
        "solver": "document-audit",
        "problem": { "objective": "check March", "datasets": { "invoices": "i.csv", "payments": "p.csv", "documents": ["one.txt"] } },
        "files": [{ "name": "i.csv", "content": encode(INVOICES) }, { "name": "p.csv", "content": encode(PAYMENTS) }, { "name": "one.txt", "content": encode(paper) }]
    }))
    .await
    .unwrap();
    assert_eq!(sent.status(), 202);
    let id = sent.json::<Value>().await.unwrap()["id"].as_str().unwrap().to_string();
    let solve = finished(&state, &id).await;
    assert_eq!(solve["status"], "solved", "{solve}");
    let kinds: Vec<&str> = solve["result"]["solution"]["findings"].as_array().unwrap().iter().map(|f| f["type"].as_str().unwrap()).collect();
    assert!(kinds.contains(&"entered_wrong") && kinds.len() == 2, "{kinds:?}");
    let listed: Value = http.get(format!("{base}/api/solves")).send().await.unwrap().json().await.unwrap();
    assert_eq!((listed[0]["id"].as_str(), listed[0]["objective"].as_str()), (Some(id.as_str()), Some("check March")));
    assert_eq!(http.get(format!("{base}/api/solves/none")).send().await.unwrap().status(), 404);

    // Refused before anything runs: a solver there is none of, a file not sent, a path for a name.
    let one = |name: &str| json!([{ "name": name, "content": encode(INVOICES) }]);
    for (solver, wanted, files) in [("nothing", "i.csv", one("i.csv")), ("document-audit", "x.csv", one("i.csv")), ("document-audit", "../i.csv", one("../i.csv"))] {
        let refused = post(json!({ "solver": solver, "problem": { "datasets": { "invoices": wanted } }, "files": files })).await.unwrap();
        assert_eq!(refused.status(), 400, "{solver} {wanted}");
    }

    let rpc = async |name: &str, arguments: Value| -> Value {
        let message = json!({ "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": { "name": name, "arguments": arguments } });
        let reply: Value = http.post(format!("{base}/mcp")).json(&message).send().await.unwrap().json().await.unwrap();
        assert_eq!(reply["result"]["isError"], false, "{reply}");
        serde_json::from_str(reply["result"]["content"][0]["text"].as_str().unwrap()).unwrap()
    };
    assert_eq!(rpc("mycel_list_solvers", json!({})).await.as_array().unwrap().len(), 12);
    let asked = rpc("mycel_solve", json!({ "solver": "document-audit", "files": { "i.csv": INVOICES, "p.csv": PAYMENTS }, "datasets": { "invoices": "i.csv", "payments": "p.csv" }, "constraints": ["colour >= 3"] })).await;
    let id = asked["id"].as_str().unwrap().to_string();
    finished(&state, &id).await;
    // An unknown constraint comes back as a question, not as an answer that ignores it.
    let answer = rpc("mycel_solve_result", json!({ "id": id })).await;
    assert!(answer["status"] == "needs_input" && answer["result"]["questions"][0].as_str().unwrap().contains("colour"), "{answer}");

    // Every accepted solve is in the audit log, and nothing starts while Mycel is stopped.
    let started = state.audit.read_all().unwrap().iter().filter(|e| serde_json::to_string(e).unwrap().contains("solver.started")).count();
    assert_eq!(started, 2);
    state.stopped.store(true, std::sync::atomic::Ordering::SeqCst);
    assert!(solvers::start(&state, Request { solver: "document-audit".into(), problem: json!({ "datasets": {} }), files: vec![] }).await.is_err());
}

#[tokio::test]
#[ignore = "needs MYCEL_TEST_PYTHON"]
async fn a_solve_can_be_followed_reopened_checked_saved_cancelled_and_removed() {
    let state = server("").await;
    let start = async |mut asked: Value| {
        let files = asked["files"].as_array().unwrap().iter().map(|f| (f["name"].as_str().unwrap().to_string(), base64::engine::general_purpose::STANDARD.decode(f["content"].as_str().unwrap()).unwrap())).collect();
        solvers::start(&state, Request { solver: asked["solver"].as_str().unwrap().into(), problem: asked["problem"].take(), files }).await.unwrap()
    };
    // A solver's own example, with a folder of documents in it, runs as it comes.
    let example = solvers::example(&state, "document-audit").await.unwrap();
    assert_eq!(example["problem"]["datasets"]["documents"].as_array().unwrap().len(), 2);
    let id = start(example.clone()).await;
    assert_eq!(finished(&state, &id).await["status"], "solved");
    // What it was given can be opened again, exactly.
    let again = solvers::request(&state, &id).await.unwrap();
    assert_eq!((&again["problem"]["datasets"], &again["files"]), (&example["problem"]["datasets"], &example["files"]));
    for how in ["verify", "replay"] {
        let checks = solvers::again(&state, &id, how).await.unwrap();
        assert!(checks.as_array().unwrap().len() >= 2 && checks.as_array().unwrap().iter().all(|c| c["passed"] == true), "{how}: {checks}");
    }
    let saved = solvers::bundle(&state, &id).await.unwrap();
    assert!(saved.starts_with(&[0x1f, 0x8b]) && saved.len() > 1000);
    // A link a solver left in place of a file is not followed out of its folder.
    let place = find_request(&id).with_file_name("invoices.csv");
    std::fs::remove_file(&place).unwrap();
    std::os::unix::fs::symlink("/etc/hostname", &place).unwrap();
    assert!(solvers::request(&state, &id).await.is_err());
    solvers::delete(&state, &id).await.unwrap();
    assert!(!place.parent().unwrap().exists() && solvers::get(&state, id).await.unwrap().is_none());

    // A long one: its steps show while it runs, and it can be ended.
    let long = solvers::example(&state, "workforce-scheduler").await.unwrap();
    let id = start(long.clone()).await;
    let mut steps = vec![];
    for _ in 0..200 {
        steps = solvers::get(&state, id.clone()).await.unwrap().unwrap()["steps"].as_array().unwrap().clone();
        if steps.len() >= 3 {
            break;
        }
        tokio::time::sleep(Duration::from_millis(50)).await;
    }
    assert_eq!(steps.iter().take(3).map(|s| s["step"].as_str().unwrap()).collect::<Vec<_>>(), ["understand", "inspect", "baseline"]);
    assert!(solvers::delete(&state, &id).await.is_err(), "not while it runs");
    assert!(solvers::cancel(&state, &id).await.unwrap() && !solvers::cancel(&state, &id).await.unwrap());
    assert_eq!(finished(&state, &id).await["status"], "cancelled");
    // The stop switch ends the rest.
    let id = start(long).await;
    tokio::time::sleep(Duration::from_millis(1500)).await;
    let began = std::time::Instant::now();
    routes_stop(&state).await;
    let ended = finished(&state, &id).await;
    assert!(ended["status"] == "failed" && ended["error"].as_str().unwrap().contains("stopped by the operator") && began.elapsed() < Duration::from_secs(3), "{ended}");
}

/// The request file of a solve, wherever this server's folder for them is.
fn find_request(id: &str) -> std::path::PathBuf {
    std::fs::read_dir(std::env::temp_dir()).unwrap().flatten().map(|e| e.path().join(id).join("request.json")).find(|p| p.exists()).unwrap()
}

async fn routes_stop(state: &Arc<AppState>) {
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let base = format!("http://{}", listener.local_addr().unwrap());
    let app = routes::router(state.clone());
    tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
    assert!(reqwest::Client::new().put(format!("{base}/api/system/stopped")).json(&json!({ "stopped": true })).send().await.unwrap().status().is_success());
}

#[tokio::test]
async fn a_python_without_the_solvers_is_an_error_when_it_was_chosen() {
    let settings = Settings { solvers: SolverPython::Use("/bin/false".into()), ..Default::default() };
    let refused = build_with(open_db(":memory:").unwrap(), Arc::new(OneCall("")), settings).await.err().unwrap().to_string();
    assert!(refused.contains("MYCEL_PYTHON=/bin/false"), "{refused}");
}

#[tokio::test]
#[ignore = "needs MYCEL_TEST_PYTHON"]
async fn an_agent_with_its_own_machine_solves_there() {
    use mycel_core::{AgentId, ResourcePattern};
    use mycel_server::authz::{Authority, Gate, WARRANT};
    use mycel_server::runner::{self, Runners};
    use mycel_server::solvers::Solvers;
    use mycel_server::tool::{QUOTA_BYTES, Sandbox, Shell};

    const TOKEN: &str = "0123456789abcdef0123456789abcdef";
    let python = std::env::var("MYCEL_TEST_PYTHON").unwrap();
    let tmp = std::env::temp_dir().join(format!("mycel-test-{}", uuid::Uuid::now_v7()));
    let sandbox = Sandbox::detect().await;
    let shell = |root: &str, runners| Arc::new(Shell { root: tmp.join(root), sandbox: sandbox.clone(), quota_bytes: QUOTA_BYTES, runners });
    let solvers = async |root: &str| Solvers::detect(Some(&python), sandbox.clone(), tmp.join(root)).await.unwrap().unwrap();

    let caps = runner::capabilities();
    let agent = |name: &str| AgentId::parse(&format!("spiffe://mycel.workspace/agents/{name}")).unwrap();
    let res = |v: &[&str]| v.iter().map(|s| ResourcePattern::parse(s).unwrap()).collect::<Vec<_>>();
    let authority = Authority::new("mycel.workspace", &caps, mycel_grant::KeyPair::generate()).unwrap();
    let root = authority.root(agent("coordinator-1"), caps.clone(), res(&["sandbox://*", "solver://*"]), "ws-1").unwrap();
    let full = authority.delegate(&root, agent("worker-1"), caps.clone(), res(&["sandbox://worker-1/*", "solver://worker-1/*"])).unwrap();
    let terminal = authority.delegate(&root, agent("worker-1"), caps.clone(), res(&["sandbox://worker-1/*"])).unwrap();

    let gate = || Gate::new("mycel.workspace", &authority.public_key(), &caps, 30).unwrap();
    let serve = async |app| {
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let base = format!("http://{}", listener.local_addr().unwrap());
        tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
        base
    };
    let there = Arc::into_inner(shell("machine", Runners::default())).unwrap();
    let machine = serve(runner::router(there, None, Some(solvers("machine").await), TOKEN.into(), gate())).await;
    let here = shell("server", Runners::parse(&format!("worker-1={machine}"), TOKEN).unwrap());
    let tool = Solve { solvers: Arc::new(solvers("server").await), shell: here.clone() };

    for (name, text) in [("invoices.csv", INVOICES), ("payments.csv", PAYMENTS)] {
        WARRANT.scope(full.clone(), here.put("worker-1", name, text.into())).await.unwrap();
    }
    let call = "document-audit | {\"datasets\": {\"invoices\": \"attachments/invoices.csv\", \"payments\": \"attachments/payments.csv\"}}";
    let output: Value = serde_json::from_str(&WARRANT.scope(full.clone(), tool.call("worker-1", call)).await.unwrap()).unwrap();
    assert_eq!(output["status"], "solved", "{output}");
    // The run is on that machine, and nothing of it is on the server.
    let kept = output["full_result"].as_str().unwrap();
    assert!(tmp.join("machine/worker-1").join(kept).is_file() && !tmp.join("server/worker-1").exists());

    // A grant for the terminal does not cover the solvers, and no grant covers nothing.
    assert!(WARRANT.scope(terminal, tool.call("worker-1", call)).await.unwrap_err().to_string().contains("403"));
    assert!(tool.call("worker-1", call).await.unwrap_err().to_string().contains("carries the agent's grant"));
    // A machine without solvers says so.
    let bare = Arc::into_inner(shell("bare", Runners::default())).unwrap();
    let bare = serve(runner::router(bare, None, None, TOKEN.into(), gate())).await;
    let tool = Solve { solvers: tool.solvers.clone(), shell: shell("server", Runners::parse(&format!("worker-1={bare}"), TOKEN).unwrap()) };
    assert!(WARRANT.scope(full, tool.call("worker-1", call)).await.unwrap_err().to_string().contains("no solvers"));
    std::fs::remove_dir_all(&tmp).unwrap();
}

#[tokio::test]
#[ignore = "needs MYCEL_TEST_PYTHON"]
async fn a_solver_can_be_written_solved_changed_and_removed() {
    let state = server("").await;
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let base = format!("http://{}", listener.local_addr().unwrap());
    let app = routes::router(state.clone());
    tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
    let http = reqwest::Client::new();
    let save = async |name: &str, body: &Value| {
        let answer = http.put(format!("{base}/api/solvers/{name}")).json(body).send().await.unwrap();
        (answer.status().as_u16(), answer.text().await.unwrap())
    };
    let get = async |path: &str| http.get(format!("{base}/api/solvers/{path}")).send().await.unwrap().json::<Value>().await.unwrap();
    let listed = |state: &AppState| state.solvers.as_ref().unwrap().list().into_iter().find(|s| s["name"] == "my-solver");
    // The solver the editor in the web app starts with.
    let template: Value = serde_json::from_str(include_str!("../../../web/src/app/solver.template.json")).unwrap();
    assert_eq!(save("my-solver", &template).await, (204, String::new()));
    assert!(listed(&state).unwrap()["missing"].is_null());
    let source = get("my-solver/source").await;
    assert_eq!(source["files"], template["files"]);

    let example = get("my-solver/example").await;
    let answer: Value = http.post(format!("{base}/api/solves")).json(&example).send().await.unwrap().json().await.unwrap();
    let done = finished(&state, answer["id"].as_str().unwrap()).await;
    assert_eq!((done["status"].as_str(), done["result"]["metrics"]["value"].as_f64()), (Some("solved"), Some(155.0)), "{done}");

    // Its code runs in the sandbox while it is loaded and listed: it sees neither the home folder nor the network, and changes nothing outside.
    let mark = std::env::temp_dir().join(format!("mycel-mark-{}", uuid::Uuid::now_v7()));
    let mut nosy = source.clone();
    let code = nosy["files"]["solver.py"].as_str().unwrap();
    let home = std::env::var("HOME").unwrap();
    let probing = format!("import os, socket\nopen({:?}, 'w').write('x')\nassert not os.path.exists({:?})\ntry:\n    socket.create_connection(('1.1.1.1', 53), 1)\nexcept OSError:\n    pass\nelse:\n    raise RuntimeError('there is a network')\n{code}", mark.display().to_string(), format!("{home}/.bashrc"));
    nosy["files"]["solver.py"] = probing.into();
    assert_eq!(save("my-solver", &nosy).await, (204, String::new()));
    assert!(!mark.exists());

    // What does not load, ends the listing, never ends, or takes another name leaves the saved one as it was.
    for (code, why) in [("def (", "line 1"), ("raise RuntimeError('no luck')\nclass Picker: pass", "no luck"), ("import os\nos._exit(0)\nclass Picker: pass", "")] {
        let mut broken = source.clone();
        broken["files"]["solver.py"] = code.into();
        let (status, said) = save("my-solver", &broken).await;
        assert!(status == 400 && said.contains(why), "{status} {said}");
    }
    let mut taken = source.clone();
    taken["manifest"]["name"] = "site-planner".into();
    assert!(save("site-planner", &taken).await.1.contains("another solver"));
    assert_eq!((save("other", &source).await.0, save("..%2Fx", &source).await.0), (400, 400));
    assert_eq!(get("my-solver/source").await["files"], nosy["files"]);
    assert!(state.solvers.as_ref().unwrap().list().len() == 13 && listed(&state).unwrap()["missing"].is_null());

    let remove = async |name: &str| http.delete(format!("{base}/api/solvers/{name}")).send().await.unwrap().status().as_u16();
    assert_eq!((remove("site-planner").await, remove("my-solver").await, remove("my-solver").await), (400, 204, 400));
    assert!(listed(&state).is_none() && state.solvers.as_ref().unwrap().list().len() == 12);
}

#[tokio::test]
#[ignore = "needs MYCEL_TEST_PYTHON"]
async fn a_flow_can_be_saved_solved_changed_and_removed() {
    let state = server("").await;
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let base = format!("http://{}", listener.local_addr().unwrap());
    let app = routes::router(state.clone());
    tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
    let http = reqwest::Client::new();
    let save = async |name: &str, body: &Value| {
        let answer = http.put(format!("{base}/api/flows/{name}")).json(body).send().await.unwrap();
        (answer.status().as_u16(), answer.text().await.unwrap())
    };
    let flow = |summary: &str| {
        json!({ "name": "tidy-audit", "summary": summary, "steps": [
            { "name": "tidy", "solver": "data-quality", "datasets": { "table": "payments" } },
            { "name": "audit", "solver": "document-audit", "datasets": { "invoices": "invoices", "payments": "tidy.cleaned" } }
        ] })
    };
    assert_eq!(save("tidy-audit", &flow("Cleans payments, then audits them.")).await, (204, String::new()));
    let listed = |state: &AppState| state.solvers.as_ref().unwrap().list().into_iter().find(|s| s["name"] == "tidy-audit");
    let found = listed(&state).unwrap();
    assert_eq!((found["saved_here"].as_bool(), found["missing"].is_null()), (Some(true), true), "{found}");
    assert_eq!(found["datasets"].as_object().unwrap().keys().collect::<Vec<_>>(), ["invoices", "payments"]);

    let files = [("i.csv", INVOICES), ("p.csv", PAYMENTS)].map(|(name, text)| (name.to_string(), text.as_bytes().to_vec())).to_vec();
    let problem = json!({ "objective": "March", "datasets": { "invoices": "i.csv", "payments": "p.csv" } });
    let id = solvers::start(&state, Request { solver: "tidy-audit".into(), problem, files }).await.unwrap();
    let done = finished(&state, &id).await;
    assert_eq!(done["status"], "solved", "{done}");
    let steps = done["result"]["solution"]["steps"].as_array().unwrap();
    assert_eq!(steps.iter().map(|s| s["name"].as_str().unwrap()).collect::<Vec<_>>(), ["tidy", "audit"]);
    let checks: Value = http.post(format!("{base}/api/solves/{id}/verify")).send().await.unwrap().json().await.unwrap();
    assert!(checks.as_array().unwrap().iter().all(|c| c["passed"] == true || c["required"] == false), "{checks}");

    // Saved again under its name it changes. A flow that could not run, and one with a name that is taken or that leaves the folder, change nothing.
    assert_eq!(save("tidy-audit", &flow("Second version.")).await.0, 204);
    let mut broken = flow("Third version.");
    broken["steps"][1]["datasets"]["payments"] = "tidy.nothing".into();
    let (status, why) = save("tidy-audit", &broken).await;
    assert!(status == 400 && why.contains("no step before it makes") && !why.contains("the solver stopped"), "{why}");
    let mut taken = flow("x");
    taken["name"] = "site-planner".into();
    assert!(save("site-planner", &taken).await.1.contains("another solver"));
    assert_eq!((save("other-name", &flow("x")).await.0, save("..%2Fx", &flow("x")).await.0), (400, 400));
    assert_eq!(listed(&state).unwrap()["summary"], "Second version.");

    let remove = async |name: &str| http.delete(format!("{base}/api/flows/{name}")).send().await.unwrap().status().as_u16();
    assert_eq!((remove("site-planner").await, remove("tidy-audit").await, remove("tidy-audit").await), (400, 204, 400));
    assert!(listed(&state).is_none() && state.solvers.as_ref().unwrap().list().len() == 12);
}

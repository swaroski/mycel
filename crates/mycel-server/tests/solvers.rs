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
async fn the_agents_own_calls_can_be_reviewed_and_limits_moved() {
    let state = server("cat nothing.txt").await;
    assert!(solvers::review_agents(&state).await.unwrap_err().contains("no agent has used a tool"));
    let ws = orchestrate::submit(&state, "read a \"file\", please".into(), false, false, false).await.unwrap();
    for _ in 0..300 {
        let id = ws.clone();
        if state.db.run(move |c| c.query_row("SELECT COUNT(*) FROM events WHERE workspace_id = ?1 AND kind IN ('objective.completed', 'objective.failed')", [id], |r| r.get::<_, i64>(0))).await.unwrap() > 0 {
            break;
        }
        tokio::time::sleep(Duration::from_millis(100)).await;
    }
    let id = solvers::review_agents(&state).await.unwrap();
    let review = finished(&state, &id).await;
    assert_eq!(review["status"], "solved", "{review}");
    let found = &review["result"]["solution"]["problems"][0];
    assert_eq!((found["problem"].as_str(), found["tool"].as_str()), (Some("ended_on_an_error"), Some("tool.shell_exec")), "{review}");

    // A plan with a limit: a tenth more and a tenth less, each solved and checked.
    let mut asked = solvers::example(&state, "distribution-planner").await.unwrap();
    asked["problem"]["constraints"] = json!(["warehouses <= 4"]);
    let files = asked["files"].as_array().unwrap().iter().map(|f| (f["name"].as_str().unwrap().to_string(), base64::engine::general_purpose::STANDARD.decode(f["content"].as_str().unwrap()).unwrap())).collect();
    let plan = solvers::start(&state, Request { solver: "distribution-planner".into(), problem: asked["problem"].take(), files }).await.unwrap();
    assert_eq!(finished(&state, &plan).await["status"], "solved");
    let moved = solvers::sensitivity(&state, &plan).await.unwrap();
    let tried: Vec<f64> = moved["trials"].as_array().unwrap().iter().map(|t| t["tried"].as_f64().unwrap()).collect();
    assert_eq!((moved["status"].as_str(), tried), (Some("solved"), vec![3.0, 5.0]), "{moved}");

    // The same plan with other facts, and a change that makes no sense.
    let facts = solvers::what_if(&state, &plan, None).await.unwrap();
    assert_eq!(facts["limits"][0]["name"], "warehouses", "{facts}");
    let scenarios = |change: &str| solvers::Scenarios::from([("one".to_string(), vec![change.to_string()])]);
    let tight = solvers::what_if(&state, &plan, Some(&scenarios("warehouses = 1"))).await.unwrap();
    assert!(tight["scenarios"][0]["holds"] != true && tight["scenarios"][0]["name"] == "one", "{tight}");
    assert!(solvers::what_if(&state, &plan, Some(&scenarios("--seed 4"))).await.unwrap_err().contains("is not a change"));

    let lessons = solvers::lessons(&state).await.unwrap();
    let named: Vec<&str> = lessons.as_array().unwrap().iter().map(|l| l["solver"].as_str().unwrap()).collect();
    assert_eq!(named, ["agent-review", "distribution-planner"], "{lessons}");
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
    assert_eq!((known["installed"].as_bool(), known["solvers"].as_array().unwrap().len()), (Some(true), included()));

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

    // The report is a file to save, so nothing in it can run as a page of this server.
    let report = http.get(format!("{base}/api/solves/{id}/report")).send().await.unwrap();
    assert!(report.status() == 200 && report.headers()["content-disposition"].to_str().unwrap().starts_with("attachment"));
    let page = report.text().await.unwrap();
    assert!(page.contains("check March") && page.contains("A-1001") && !page.contains("<script"), "{page}");
    assert_eq!(http.get(format!("{base}/api/solves/none/report")).send().await.unwrap().status(), 409);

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
    assert_eq!(rpc("mycel_list_solvers", json!({})).await.as_array().unwrap().len(), included());
    let asked = rpc("mycel_solve", json!({ "solver": "document-audit", "files": { "i.csv": INVOICES, "p.csv": PAYMENTS }, "datasets": { "invoices": "i.csv", "payments": "p.csv" }, "constraints": ["colour >= 3"] })).await;
    let id = asked["id"].as_str().unwrap().to_string();
    finished(&state, &id).await;
    // An unknown constraint comes back as a question, not as an answer that ignores it.
    let answer = rpc("mycel_solve_result", json!({ "id": id })).await;
    assert!(answer["status"] == "needs_input" && answer["result"]["questions"][0].as_str().unwrap().contains("colour"), "{answer}");
    // Another agent's own review is checked against the same files, and one that finds nothing right fails.
    let asked = rpc("mycel_solve", json!({ "solver": "document-audit", "files": { "i.csv": INVOICES, "p.csv": PAYMENTS }, "datasets": { "invoices": "i.csv", "payments": "p.csv" }, "answer": "| type | subject |\n|---|---|\n| unpaid invoice | NOBODY-1 |" })).await;
    let id = asked["id"].as_str().unwrap().to_string();
    finished(&state, &id).await;
    let answer = rpc("mycel_solve_result", json!({ "id": id })).await;
    assert!(answer["status"] == "unverified" && answer["result"].to_string().contains("NOBODY-1 is not in your files"), "{answer}");

    // Every accepted solve is in the audit log, and nothing starts while Mycel is stopped.
    let started = state.audit.read_all().unwrap().iter().filter(|e| serde_json::to_string(e).unwrap().contains("solver.started")).count();
    assert_eq!(started, 3);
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

/// It starts programs of its own, writes copies of the code and sets limits, all of which the sandbox could forbid.
#[tokio::test]
#[ignore = "needs MYCEL_TEST_PYTHON"]
async fn code_is_repaired_inside_the_sandbox() {
    let state = server("").await;
    let example = solvers::example(&state, "code-repair").await.unwrap();
    let files = example["files"].as_array().unwrap().iter().map(|f| {
        (f["name"].as_str().unwrap().to_string(), base64::Engine::decode(&base64::engine::general_purpose::STANDARD, f["content"].as_str().unwrap()).unwrap())
    }).collect();
    let id = solvers::start(&state, Request { solver: "code-repair".into(), problem: example["problem"].clone(), files }).await.unwrap();
    let done = finished(&state, &id).await;
    assert_eq!(done["status"], "solved", "{done}");
    assert!(done["result"]["solution"]["diff"].as_str().unwrap().contains("amount >= 100"), "{done}");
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
    assert!(state.solvers.as_ref().unwrap().list().len() == included() + 1 && listed(&state).unwrap()["missing"].is_null());

    let remove = async |name: &str| http.delete(format!("{base}/api/solvers/{name}")).send().await.unwrap().status().as_u16();
    assert_eq!((remove("site-planner").await, remove("my-solver").await, remove("my-solver").await), (400, 204, 400));
    assert!(listed(&state).is_none() && state.solvers.as_ref().unwrap().list().len() == included());
}

/// Lean reads its library from its own folder, and starts within the limits on memory.
#[tokio::test]
#[ignore = "needs MYCEL_TEST_PYTHON"]
async fn lean_proves_a_statement_in_the_sandbox() {
    let state = server("").await;
    let known = state.solvers.as_ref().unwrap().list();
    if known.iter().any(|s| s["name"] == "theorem-prover" && s["missing"].is_string()) {
        return; // Lean is not installed here
    }
    let files = vec![("s.lean".to_string(), b"theorem less (a b : Nat) (h : a < b) : a + 1 \xe2\x89\xa4 b := sorry\n".to_vec())];
    let id = solvers::start(&state, Request { solver: "theorem-prover".into(), problem: json!({ "datasets": { "statements": "s.lean" } }), files }).await.unwrap();
    let done = finished(&state, &id).await;
    assert_eq!((&done["status"], &done["result"]["solution"]["theorems"][0]["proved"]), (&json!("solved"), &json!(true)), "{done}");
}

#[tokio::test]
#[ignore = "needs MYCEL_TEST_PYTHON"]
async fn a_problem_in_plain_words_finds_its_solver() {
    // This stand-in for a model repeats the question, which names no solver, so the words decide.
    let state = server("").await;
    let app = routes::router(state.clone());
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let base = format!("http://{}", listener.local_addr().unwrap());
    tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
    let ask = async |text: &str| reqwest::Client::new().post(format!("{base}/api/solves/draft")).json(&json!({ "text": text })).send().await.unwrap();
    let found: Value = ask("--json Which clinics should we open so that people travel least?").await.json().await.unwrap();
    assert_eq!((&found["solvers"][0], &found["by_model"]), (&"site-planner".into(), &false.into()), "{found}");
    let none: Value = ask("write a poem").await.json().await.unwrap();
    assert_eq!(none["solvers"], json!([]));
    assert_eq!((ask(" ").await.status().as_u16(), ask(&"a".repeat(2001)).await.status().as_u16()), (400, 400));

    assert_eq!(state.solvers.as_ref().unwrap().list().len(), included());
}

/// How many solvers come with mycel.
fn included() -> usize {
    std::fs::read_dir("../../python/src/mycel/solvers").unwrap().flatten().filter(|d| d.path().join("solver.yaml").is_file()).count()
}

/// Writes the solver of the template with a mistake in it, a checker, and then the repair.
struct Author(Value);

#[async_trait::async_trait]
impl ModelProvider for Author {
    async fn complete(&self, system: &str, user: &str) -> anyhow::Result<String> {
        let files = self.0["files"].as_object().unwrap();
        let file = |name: &str| format!("=== {name}\n{}\n", files[name].as_str().unwrap());
        Ok(match system.split_whitespace().take(3).collect::<Vec<_>>().join(" ").as_str() {
            "You turn a" if user.contains("clinics in Oz") => json!({ "existing": "site-planner" }).to_string(),
            "You turn a" => json!({ "existing": "made-up", "question": "What to pack?", "missing": [{ "question": "How much may it weigh?", "assumption": "10 kg" }] }).to_string(),
            "You write a" => {
                assert!(user.contains("Answer: 12 kg"), "{user}");
                let mut manifest = self.0["manifest"].clone();
                manifest["name"] = "bag-packer".into();
                manifest["permissions"] = json!({ "network": true });
                let broken = file("solver.py").replace("picked = [r[\"name\"] for r in rows]", "picked = [r[\"nome\"] for r in rows]");
                assert_ne!(broken, file("solver.py"));
                format!("=== manifest.json\n{manifest}\n{broken}{}{}", file("example/problem.yaml"), file("example/items.csv"))
            }
            "You write check.py" => {
                // Whoever writes the checker is never shown the solver.
                assert!(!user.contains("def propose"), "{user}");
                file("check.py")
            }
            _ => {
                assert!(user.contains("KeyError") && user.contains("nome"), "{user}");
                file("solver.py") + "=== check.py\ndef check(problem, solution):\n    return []\n"
            }
        })
    }
    fn name(&self) -> &str {
        "author"
    }
    async fn next(&self, _task: &str, _calls: &[Call], _tools: &str, _notes: &str) -> anyhow::Result<Next> {
        Ok(Next::Done(String::new()))
    }
    async fn verify(&self, _task: &str, _calls: &[Call], _result: &str) -> anyhow::Result<bool> {
        Ok(true)
    }
}

#[tokio::test]
#[ignore = "needs MYCEL_TEST_PYTHON"]
async fn a_new_solver_is_asked_about_written_repaired_and_not_saved() {
    let template: Value = serde_json::from_str(include_str!("../solver.example.json")).unwrap();
    let file = std::env::temp_dir().join(format!("mycel-discover-{}.db", uuid::Uuid::now_v7())).display().to_string();
    let python = std::env::var("MYCEL_TEST_PYTHON").unwrap();
    let state = build_with(open_db(&file).unwrap(), Arc::new(Author(template.clone())), Settings { solvers: SolverPython::Use(python), ..Default::default() }).await.unwrap();
    let app = routes::router(state.clone());
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let base = format!("http://{}", listener.local_addr().unwrap());
    tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
    let http = reqwest::Client::new();
    let ask = async |body: Value| {
        let sent = http.post(format!("{base}/api/discover")).json(&body).send().await.unwrap();
        if sent.status() != 202 {
            return json!({ "code": sent.status().as_u16() });
        }
        let id = sent.json::<Value>().await.unwrap()["id"].as_str().unwrap().to_string();
        for _ in 0..600 {
            let run: Value = http.get(format!("{base}/api/solves/{id}")).send().await.unwrap().json().await.unwrap();
            if run["status"] != "running" {
                return run;
            }
            tokio::time::sleep(std::time::Duration::from_millis(100)).await;
        }
        panic!("it never ended");
    };
    assert_eq!(ask(json!({ "text": " " })).await["code"], 400);
    let known = ask(json!({ "text": "clinics in Oz" })).await;
    assert_eq!((&known["status"], &known["result"]["existing"]), (&json!("exists"), &json!("site-planner")), "{known}");
    let first = ask(json!({ "text": "what to pack" })).await;
    assert_eq!((&first["status"], &first["result"]["missing"][0]["assumption"]), (&json!("needs_input"), &json!("10 kg")), "{first}");
    let made = ask(json!({ "text": "what to pack", "answers": [{ "question": "How much may it weigh?", "answer": "12 kg" }] })).await;
    let written = &made["result"]["written"];
    assert_eq!(made["status"], "proven", "{made}");
    assert!(written["manifest"]["name"] == "bag-packer" && written["manifest"]["permissions"]["network"] != true, "{written}");
    // The repair may not touch the checker, and nothing was added to this server.
    assert!(written["files"]["check.py"].as_str().unwrap().contains("Check("), "{written}");
    assert_eq!(state.solvers.as_ref().unwrap().list().len(), included());
    let _ = std::fs::remove_dir_all(format!("{file}-solves"));
}

/// Invents two ways to choose sites: one that opens everything, and one that keeps to the budget.
struct Inventor(std::sync::atomic::AtomicUsize);

#[async_trait::async_trait]
impl ModelProvider for Inventor {
    async fn complete(&self, system: &str, user: &str) -> anyhow::Result<String> {
        assert!(system.starts_with("You invent") && !user.contains("reference"), "{user}");
        let code = |pick: &str| {
            format!("=== model.py\n\"\"\"Opens the cheapest sites first.\"\"\"\n\n\ndef answer(tables, limits, parameters, seconds):\n    left, opened = limits['budget'], []\n    for r in sorted(tables['sites'], key=lambda r: float(r['cost'])):\n        if {pick}:\n            opened.append({{'site': r['site']}})\n            left -= float(r['cost'])\n    return opened\n")
        };
        Ok(match self.0.fetch_add(1, std::sync::atomic::Ordering::Relaxed) {
            0 => "I would rather talk about it.".into(),
            1 => code("True"),
            2 => {
                assert!(user.contains("0 of 5 problems passed") && user.contains("breaks limits ("), "{user}");
                code("float(r['cost']) <= left")
            }
            _ => anyhow::bail!("the cost limit is reached"),
        })
    }
    fn name(&self) -> &str {
        "inventor"
    }
    async fn next(&self, _task: &str, _calls: &[Call], _tools: &str, _notes: &str) -> anyhow::Result<Next> {
        Ok(Next::Done(String::new()))
    }
    async fn verify(&self, _task: &str, _calls: &[Call], _result: &str) -> anyhow::Result<bool> {
        Ok(true)
    }
}

#[tokio::test]
#[ignore = "needs MYCEL_TEST_PYTHON"]
async fn a_model_enters_a_challenge_with_the_best_method_it_found() {
    let file = std::env::temp_dir().join(format!("mycel-challenge-{}.db", uuid::Uuid::now_v7())).display().to_string();
    let python = std::env::var("MYCEL_TEST_PYTHON").unwrap();
    let state = build_with(open_db(&file).unwrap(), Arc::new(Inventor(Default::default())), Settings { solvers: SolverPython::Use(python), ..Default::default() }).await.unwrap();
    let app = routes::router(state.clone());
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let base = format!("http://{}", listener.local_addr().unwrap());
    tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
    let http = reqwest::Client::new();
    let post = async |path: &str, body: Value| {
        let sent = http.post(format!("{base}{path}")).json(&body).send().await.unwrap();
        let (status, text) = (sent.status().as_u16(), sent.text().await.unwrap());
        (status, serde_json::from_str::<Value>(&text).unwrap_or(Value::String(text)))
    };

    let mut files = vec![("places.csv".to_string(), b"place,people,x,y\n".to_vec()), ("sites.csv".to_string(), b"site,x,y,cost\n".to_vec())];
    for i in 0..12 {
        files[0].1.extend(format!("P{i},{},{},{}\n", 100 + 37 * i, i * 7 % 12, i * 5 % 11).bytes());
        files[1].1.extend(format!("S{i},{},{},{}\n", i * 5 % 12, i * 7 % 11, 40 + i * 13 % 30).bytes());
    }
    let problem = json!({ "datasets": { "places": "places.csv", "sites": "sites.csv" }, "constraints": ["budget <= 150"] });
    let solve = solvers::start(&state, Request { solver: "site-planner".into(), problem, files }).await.unwrap();
    assert_eq!(finished(&state, &solve).await["status"], "solved");

    let ask = |goal: &str| json!({ "solve": solve, "title": "--clinics", "goal": goal, "better": "lower" });
    let (status, why) = post("/api/challenges", ask("beauty")).await;
    assert!(status != 200 && why.to_string().contains("no number called beauty"), "{why}");
    let mut named = ask("average_distance");
    named["anonymous"] = json!(true);
    let (status, made) = post("/api/challenges", named).await;
    assert_eq!(status, 200, "{made}");
    let id = made["id"].as_str().unwrap();
    for (bad, solver) in [("../../etc", "site-planner"), (id, "nobody")] {
        assert_ne!(post(&format!("/api/challenges/{}/enter", bad.replace('/', "%2F")), json!({ "solver": solver })).await.0, 200);
    }

    let public = http.get(format!("{base}/api/challenges/{id}/public")).send().await.unwrap();
    assert!(public.status() == 200 && public.bytes().await.unwrap().starts_with(&[0x1f, 0x8b]), "the public problem is a .tar.gz");
    let (status, run) = post(&format!("/api/challenges/{id}/evolve"), json!({})).await;
    assert_eq!(status, 202, "{run}");
    let run = finished(&state, run["id"].as_str().unwrap()).await;
    let result = &run["result"];
    assert_eq!((&result["entry"]["passed"], &result["entry"]["repeatable"]), (&json!(5), &json!(true)), "{run}");
    assert!(result["ended"].as_str().unwrap().contains("cost limit") && result["checks"][0]["name"] == "hidden_problems", "{result}");
    assert!(result["written"]["files"]["model.py"].as_str().unwrap().contains("<= left"), "the better version is kept");

    let all: Value = http.get(format!("{base}/api/challenges")).send().await.unwrap().json().await.unwrap();
    assert!(all[0]["title"] == "--clinics" && all[0]["reference"].is_null() && all[0]["entries"][0]["solver"].as_str().unwrap().starts_with("site-planner-method-"), "{all}");
    assert_eq!(http.delete(format!("{base}/api/challenges/{id}")).send().await.unwrap().status(), 200);
    let _ = std::fs::remove_dir_all(format!("{file}-solves"));
}

/// Reports the tools and the notes it was given.
struct Repeats;

#[async_trait::async_trait]
impl ModelProvider for Repeats {
    async fn complete(&self, _system: &str, user: &str) -> anyhow::Result<String> {
        Ok(user.to_string())
    }
    fn name(&self) -> &str {
        "repeats"
    }
    async fn next(&self, _task: &str, _calls: &[Call], tools: &str, notes: &str) -> anyhow::Result<Next> {
        Ok(Next::Done(format!("tools: {tools}\nnotes: {notes}")))
    }
    async fn verify(&self, _task: &str, _calls: &[Call], _result: &str) -> anyhow::Result<bool> {
        Ok(true)
    }
}

#[tokio::test]
#[ignore = "needs MYCEL_TEST_PYTHON"]
async fn an_installed_agent_gives_its_brief_and_only_narrows_the_tools() {
    let dir = std::env::temp_dir().join(format!("mycel-packages-{}", uuid::Uuid::now_v7()));
    let file = dir.join("mycel.db").display().to_string();
    for (name, text) in [
        ("keeper", "kind: agent\nbrief: Count the crates twice.\ntools: [solver.run, tool.nonsense]"),
        ("dreamer", "kind: agent\nbrief: Dream.\ntools: [tool.nonsense]"),
        ("tides", "kind: tool\nservice: mcp\nurl: https://tides.example.com/mcp"),
        ("broken", "kind: agent"),
    ] {
        let at = std::path::PathBuf::from(format!("{file}-solves-flows/{name}"));
        std::fs::create_dir_all(&at).unwrap();
        std::fs::write(at.join("package.yaml"), format!("name: {name}\nversion: 1.0.0\nmycel: \">=0.1.0\"\nsummary: For a test.\n{text}\n")).unwrap();
    }
    let python = std::env::var("MYCEL_TEST_PYTHON").unwrap();
    let state = build_with(open_db(&file).unwrap(), Arc::new(Repeats), Settings { solvers: SolverPython::Use(python), ..Default::default() }).await.unwrap();
    let app = routes::router(state.clone());
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let base = format!("http://{}", listener.local_addr().unwrap());
    tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
    let http = reqwest::Client::new();

    let found: Value = http.get(format!("{base}/api/packages")).send().await.unwrap().json().await.unwrap();
    let kinds: Vec<_> = found.as_array().unwrap().iter().map(|p| (p["name"].as_str().unwrap(), p["kind"].as_str().unwrap(), p["missing"].is_null())).collect();
    assert_eq!(kinds, [("broken", "", false), ("dreamer", "agent", true), ("keeper", "agent", true), ("tides", "tool", true)]);

    let ask = async |more: Value| {
        let mut body = json!({ "objective": "count the stock", "one_agent": true });
        body.as_object_mut().unwrap().extend(more.as_object().unwrap().clone());
        http.post(format!("{base}/api/objectives")).json(&body).send().await.unwrap()
    };
    // One there is none of, a tool, one that cannot be read, one whose tools are not here, and one whose tools the person left out.
    for refused in [json!({ "agent": "nobody" }), json!({ "agent": "tides" }), json!({ "agent": "broken" }), json!({ "agent": "dreamer" }), json!({ "agent": "keeper", "tools": ["tool.shell_exec"] })] {
        assert_eq!(ask(refused.clone()).await.status(), 400, "{refused}");
    }
    let id = ask(json!({ "agent": "keeper" })).await.json::<Value>().await.unwrap()["id"].as_str().unwrap().to_string();
    let result = async {
        loop {
            let ws = id.clone();
            let said: Option<String> = state.db.run(move |c| Ok(c.query_row("SELECT payload FROM events WHERE workspace_id = ?1 AND kind = 'agent.task_verified'", [ws], |r| r.get(0)).ok())).await.unwrap();
            match said {
                Some(said) => break said,
                None => tokio::time::sleep(Duration::from_millis(50)).await,
            }
        }
    };
    let said = tokio::time::timeout(Duration::from_secs(20), result).await.unwrap();
    assert!(said.contains("Count the crates twice.") && said.contains("those come first"), "{said}");
    assert!(said.contains("solve <solver>") && !said.contains("terminal"), "only the solvers are offered: {said}");
    drop(state);
    std::fs::remove_dir_all(&dir).unwrap();
}

#[tokio::test]
#[ignore = "needs MYCEL_TEST_PYTHON"]
async fn a_solver_gets_no_more_than_it_declares() {
    let state = server("").await;
    let app = routes::router(state.clone());
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let base = format!("http://{}", listener.local_addr().unwrap());
    tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
    let http = reqwest::Client::new();
    let template: Value = serde_json::from_str(include_str!("../../../web/src/app/solver.template.json")).unwrap();
    for (name, resources, does, why) in [
        ("greedy", json!({ "memory_mb": 200 }), "x = bytearray(b'a' * 500_000_000); time.sleep(20)", "more than the 200 MB"),
        ("slow", json!({ "seconds": 3 }), "time.sleep(20)", "time"),
    ] {
        let mut solver = template.clone();
        solver["manifest"]["name"] = name.into();
        solver["manifest"]["resources"] = resources;
        let code = solver["files"]["solver.py"].as_str().unwrap();
        // It misbehaves when it is used, and not yet when it is loaded.
        let at = code.find("def prepare(").and_then(|i| code[i..].find('\n').map(|n| i + n + 1)).unwrap();
        solver["files"]["solver.py"] = format!("{}        import time; {does}\n{}", &code[..at], &code[at..]).into();
        let saved = http.put(format!("{base}/api/solvers/{name}")).json(&solver).send().await.unwrap();
        assert_eq!(saved.status(), 204, "{}", saved.text().await.unwrap());
        let example: Value = http.get(format!("{base}/api/solvers/{name}/example")).send().await.unwrap().json().await.unwrap();
        let sent: Value = http.post(format!("{base}/api/solves")).json(&example).send().await.unwrap().json().await.unwrap();
        let began = std::time::Instant::now();
        let done = finished(&state, sent["id"].as_str().unwrap()).await;
        assert!(done["status"] == "failed" && done["error"].as_str().unwrap().contains(why), "{done}");
        assert!(began.elapsed() < Duration::from_secs(15));
    }
}

#[tokio::test]
#[ignore = "needs MYCEL_TEST_PYTHON"]
async fn a_watched_roster_is_replanned_when_somebody_falls_ill() {
    let file = std::env::temp_dir().join(format!("mycel-watch-{}.db", uuid::Uuid::now_v7())).display().to_string();
    let python = std::env::var("MYCEL_TEST_PYTHON").unwrap();
    let state = build_with(open_db(&file).unwrap(), Arc::new(Repeats), Settings { solvers: SolverPython::Use(python), ..Default::default() }).await.unwrap();
    let app = routes::router(state.clone()).merge(routes::federation(state.clone()));
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let base = format!("http://{}", listener.local_addr().unwrap());
    tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
    let http = reqwest::Client::new();
    let post = async |path: &str, token: &str, body: Value| {
        let sent = http.post(format!("{base}{path}")).bearer_auth(token).json(&body).send().await.unwrap();
        let status = sent.status().as_u16();
        (status, sent.json::<Value>().await.unwrap_or_default())
    };

    // A small roster: two of three people work each of four days.
    let files: Vec<(String, Vec<u8>)> = [
        ("staff.csv", "name,hourly_cost\nAnn,20\nBo,20\nCy,20\n"),
        ("shifts.csv", "shift,start,end\nDay,08:00,16:00\n"),
        ("demand.csv", "date,shift,needed\n2027-02-01,Day,2\n2027-02-02,Day,2\n2027-02-03,Day,2\n2027-02-04,Day,2\n"),
    ]
    .map(|(n, t)| (n.to_string(), t.as_bytes().to_vec()))
    .to_vec();
    let problem = json!({ "datasets": { "staff": "staff.csv", "shifts": "shifts.csv", "demand": "demand.csv" } });
    let first = solvers::start(&state, Request { solver: "workforce-scheduler".into(), problem, files }).await.unwrap();
    let plan = finished(&state, &first).await;
    assert_eq!(plan["status"], "solved", "{plan}");
    let ill = plan["result"]["solution"]["assignments"][0].clone();

    let (status, watch) = post("/api/watches", "", json!({ "solve": first, "name": "Roster" })).await;
    assert_eq!(status, 200, "{watch}");
    let (path, token) = (watch["path"].as_str().unwrap(), watch["token"].as_str().unwrap());
    assert_eq!((post(path, "wrong", json!({})).await.0, post("/hooks/watch/none", token, json!({})).await.0), (401, 401));

    // Something that changes nothing leaves the plan standing.
    let (_, sent) = post(path, token, json!({ "changes": ["staff.hourly_cost * 1"] })).await;
    let same = finished(&state, sent["id"].as_str().unwrap()).await;
    assert_eq!(same["result"]["watch"]["state"], "holds", "{same}");

    // An event that cannot be read is not built on.
    let (_, sent) = post(path, token, json!({ "add": { "requests": [{ "who": "Ann" }] } })).await;
    assert_ne!(finished(&state, sent["id"].as_str().unwrap()).await["status"], "solved");

    let event = json!({ "add": { "requests": [{ "name": ill["name"], "date": ill["date"], "want": "unavailable" }] } });
    let (status, sent) = post(path, token, event).await;
    assert_eq!(status, 202, "{sent}");
    let next = sent["id"].as_str().unwrap();
    let after = finished(&state, next).await;
    assert_eq!((&after["status"], &after["result"]["watch"]["state"], &after["result"]["metrics"]["changes"]), (&json!("solved"), &json!("broken"), &json!(2)), "{after}");

    // Only what the person saw can be put in force.
    let id = watch["id"].as_str().unwrap();
    assert_eq!(post(&format!("/api/watches/{id}/accept"), "", json!({ "plan": first })).await.0, 409);
    assert_eq!(post(&format!("/api/watches/{id}/accept"), "", json!({ "plan": next })).await.0, 200);
    let kept: Value = http.get(format!("{base}/api/watches")).send().await.unwrap().json().await.unwrap();
    assert!(kept[0]["plan"] == next && kept[0]["state"] == "holds" && !kept.to_string().contains(token), "{kept}");

    // An agent can pass on news too, and hears what it did.
    let line = format!("tell {id} | {}", json!({ "changes": ["staff.hourly_cost * 2"] }));
    let (capability, input) = mycel_server::tool::parse_call(&line);
    assert_eq!(capability, "watch.tell");
    let itself = Arc::new(std::sync::OnceLock::new());
    itself.set(Arc::downgrade(&state)).unwrap();
    let tell = mycel_server::watch::Tell { state: itself };
    let said = tell.call("worker-1", input).await.unwrap();
    assert!(said.starts_with("holds: "), "{said}");
    assert!(tell.call("worker-1", &line.replace("tell ", "").replace(id, &uuid::Uuid::now_v7().to_string())).await.unwrap_err().to_string().contains("no watch"));
    let history: Value = http.get(format!("{base}/api/watches/{id}/history")).send().await.unwrap().json().await.unwrap();
    let states: Vec<_> = history.as_array().unwrap().iter().map(|e| e["state"].as_str().unwrap()).collect();
    assert_eq!(states, ["waiting", "holds", "unsolved", "broken", "holds"], "{history}");
    assert_eq!(history[4]["metrics"]["labor_cost"].as_f64().unwrap(), 2.0 * history[0]["metrics"]["labor_cost"].as_f64().unwrap(), "{history}");
    assert_eq!(http.delete(format!("{base}/api/watches/{id}")).send().await.unwrap().status(), 200);
    assert_eq!(http.get(format!("{base}/api/watches/{id}/history")).send().await.unwrap().status(), 409);
    let _ = std::fs::remove_dir_all(format!("{file}-solves"));
}

/// Scenario A of the plan: a payment made twice is found, explained, approved,
/// put right and proved gone by the next month's files.
#[tokio::test]
#[ignore = "needs MYCEL_TEST_PYTHON"]
async fn a_problem_is_followed_from_the_finding_to_the_proof() {
    let state = server("cat nothing.txt").await;
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let base = format!("http://{}", listener.local_addr().unwrap());
    let app = routes::router(state.clone()).merge(routes::federation(state.clone()));
    tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
    let http = reqwest::Client::new();
    let post = |path: String, body: Value| {
        let call = http.post(format!("{base}{path}")).json(&body);
        async move {
            let answer = call.send().await.unwrap();
            (answer.status().as_u16(), answer.text().await.unwrap())
        }
    };
    let read = |path: String| {
        let call = http.get(format!("{base}{path}"));
        async move { call.send().await.unwrap().json::<Value>().await.unwrap() }
    };
    let invoices = "invoice_id,vendor,date,due_date,total\nA-1,Acme Ltd,2025-01-01,2025-01-31,100.00\nA-2,Birch Ltd,2025-01-02,2025-02-01,250.00\n";
    let twice = "payment_id,date,payee,amount,reference\nP1,2025-01-20,Acme Ltd,100.00,A-1\nP2,2025-01-21,Birch Ltd,250.00,A-2\nP3,2025-01-28,Birch Ltd,250.00,A-2\n";
    let audit = |payments: String| {
        let encode = |text: &str| base64::engine::general_purpose::STANDARD.encode(text);
        let body = json!({ "solver": "document-audit", "problem": { "objective": "find what is wrong", "datasets": { "invoices": "invoices.csv", "payments": "payments.csv" } }, "files": [{ "name": "invoices.csv", "content": encode(invoices) }, { "name": "payments.csv", "content": encode(&payments) }] });
        let (state, call) = (state.clone(), post("/api/solves".into(), body));
        async move {
            let id = serde_json::from_str::<Value>(&call.await.1).unwrap()["id"].as_str().unwrap().to_string();
            assert_eq!(finished(&state, &id).await["status"], "solved");
            id
        }
    };

    let first = audit(twice.into()).await;
    assert!(read("/api/problems".into()).await["problems"].as_array().unwrap().is_empty(), "nothing is taken in unasked");
    let (status, counts) = post(format!("/api/solves/{first}/problems"), json!({})).await;
    assert_eq!((status, counts.contains("\"new\":1")), (200, true), "{counts}");
    assert!(post(format!("/api/solves/{first}/problems"), json!({})).await.1.contains("\"again\":0"), "the same run is not counted twice");
    let all = read("/api/problems".into()).await;
    assert_eq!((&all["problems"][0]["kind"], &all["problems"][0]["state"], &all["exposure"]), (&json!("possible_duplicate_payment"), &json!("DETECTED"), &json!({ "confirmed": 0.0, "suspected": 250.0, "opportunity": 0.0 })), "{all}");
    let id = all["problems"][0]["id"].as_str().unwrap().to_string();

    // An agent proposes over MCP, and can neither approve nor close.
    let mcp = |arguments: Value| post("/mcp".into(), json!({ "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": { "name": "mycel_add_to_problem", "arguments": arguments } }));
    let said = mcp(json!({ "id": id, "act": "cause", "text": "The invoice was paid again in the next payment run", "because": "P2 and P3 are a week apart with the same reference" })).await.1;
    assert!(said.contains("version") && !said.contains("\"isError\":true"), "{said}");
    for act in [json!({ "id": id, "act": "approve" }), json!({ "id": id, "act": "confirm", "saw": "I checked it and it is gone" }), json!({ "id": id, "act": "dismiss", "why": "not needed" })] {
        assert!(mcp(act).await.1.contains("for a person"));
    }

    let act = |act: Value| {
        let (view, path) = (read(format!("/api/problems/{id}")), format!("/api/problems/{id}"));
        let post = &post;
        async move { post(path, json!({ "version": view.await["version"], "do": act })).await }
    };
    assert_eq!(post(format!("/api/problems/{id}"), json!({ "version": 1, "do": { "act": "investigate" } })).await.0, 409, "nobody acts on an old view");
    assert_eq!(act(json!({ "act": "done", "note": "it is paid back" })).await.0, 400, "nothing is done before it is approved");
    for step in [json!({ "act": "triage", "owner": "Ana" }), json!({ "act": "investigate" }), json!({ "act": "judge", "cause": 0, "verdict": "supported", "why": "Both runs list the invoice" }), json!({ "act": "choose", "plan": 0 }), json!({ "act": "approve" }), json!({ "act": "done", "note": "Birch Ltd paid 250.00 back" })] {
        let (status, why) = act(step.clone()).await;
        assert_eq!(status, 200, "{step}: {why}");
    }

    // An agent carries out what was approved, once at a time. It leaves the verdict to a person.
    let begin = format!("/api/problems/{id}/carry-out");
    assert_eq!(post(begin.clone(), json!({ "version": read(format!("/api/problems/{id}")).await["version"] })).await.0, 400, "it is done, so there is nothing to carry out");

    // The files of before prove nothing. Newer ones without the payment do.
    let same = audit(twice.into()).await;
    post(format!("/api/solves/{same}/problems"), json!({})).await;
    assert_eq!(read(format!("/api/problems/{id}")).await["state"], "REOPENED", "it is still there, so the fix did not work");
    for step in [json!({ "act": "choose", "plan": 0 }), json!({ "act": "approve" })] {
        assert_eq!(act(step).await.0, 200);
    }
    let version = read(format!("/api/problems/{id}")).await["version"].clone();
    let (first, second) = tokio::join!(post(begin.clone(), json!({ "version": version })), post(begin.clone(), json!({ "version": version })));
    let mut both = [first.0, second.0];
    both.sort();
    assert!(both[0] == 202 && both[1] >= 400, "two clicks start it once: {both:?}");
    let now = read(format!("/api/problems/{id}")).await;
    assert_eq!((now["carried"].as_array().unwrap().len(), now["work"].as_array().unwrap().iter().filter(|w| w["for"] == "plan").count(), &now["state"]), (1, 1, &json!("EXECUTING")), "{now}");
    assert_eq!(act(json!({ "act": "done", "note": "Now they really did" })).await.0, 200);
    let newer = audit(format!("{twice}P4,2025-02-03,Birch Ltd,-250.00,A-2\n")).await;
    let (_, counts) = post(format!("/api/solves/{newer}/problems"), json!({})).await;
    let end = read(format!("/api/problems/{id}")).await;
    assert_eq!((&end["state"], &end["proof"]["how"], &end["proof"]["solve"]), (&json!("RESOLVED"), &json!("run"), &json!(newer)), "{counts} {end}");
    let log: Vec<String> = end["history"].as_array().unwrap().iter().map(|s| s["to"].as_str().unwrap().to_string()).collect();
    assert_eq!(log, ["DETECTED", "TRIAGED", "INVESTIGATING", "ROOT_CAUSE_IDENTIFIED", "SOLUTIONS_GENERATED", "AWAITING_APPROVAL", "EXECUTING", "VERIFYING", "REOPENED", "SOLUTIONS_GENERATED", "AWAITING_APPROVAL", "EXECUTING", "VERIFYING", "RESOLVED"]);

    // What it brought is measured once, and the map shows who is behind the problems.
    let gain = json!({ "act": "gain", "kind": "recovered", "amount": 250, "measured": "Bank statement of February", "from": "2025-02-01", "until": "2025-02-28" });
    assert_eq!((act(gain.clone()).await.0, act(gain).await.0), (200, 400));
    let impact = read("/api/impact".into()).await;
    assert_eq!((&impact["measured"]["net"], &impact["no_longer_at_stake"]["proved_by_a_check"], &impact["proved"], &impact["came_back"]), (&json!(250.0), &json!(250.0), &json!(1), &json!(1)), "{impact}");
    let months = impact["months"].as_array().unwrap();
    let sum = |key: &str| months.iter().map(|m| m[key].as_f64().unwrap()).sum::<f64>();
    let gained = months.iter().find(|m| m["month"] == "2025-02").unwrap();
    assert!(gained["net"] == 250.0 && (sum("net"), sum("proved"), sum("came_back")) == (250.0, 1.0, 1.0) && sum("found") >= 1.0, "{impact}");
    let map = read("/api/map".into()).await;
    let birch = map["things"].as_array().unwrap().iter().find(|t| t["name"] == "Birch Ltd").unwrap_or_else(|| panic!("{map}"));
    assert_eq!(birch["type"], "supplier");
    let birch = read(format!("/api/map/{}", birch["id"].as_str().unwrap())).await;
    assert!(birch["links"].as_array().unwrap().iter().any(|l| l["name"] == "P3" && l["relation"] == "PAID_TO" && l["outward"] == false && l["place"] == "payments, line 4"), "{birch}");

    // Packs say how to look into it, and several problems can be dealt with as one.
    let packs = read("/api/solvers".into()).await["packs"].clone();
    assert!(packs.as_array().unwrap().iter().any(|p| p["name"] == "finance"));
    let open = read("/api/problems".into()).await["problems"].clone();
    assert!(!read(format!("/api/problems/{}", open[0]["id"].as_str().unwrap())).await["playbook"].as_array().unwrap().is_empty());
    let both = json!({ "title": "Two at once", "criterion": "Both are gone", "parts": [open[0]["id"]] });
    let made = http.post(format!("{base}/api/problems")).json(&both).send().await.unwrap();
    assert_eq!(made.status(), 201);
    let made: Value = made.json().await.unwrap();
    assert_eq!(read(format!("/api/problems/{}", open[0]["id"].as_str().unwrap())).await["parent"], made["id"]);
    // A part belongs to one only, and a refusal leaves nothing behind.
    let before = read("/api/problems".into()).await["problems"].as_array().unwrap().len();
    assert_eq!(http.post(format!("{base}/api/problems")).json(&both).send().await.unwrap().status(), 400);
    assert_eq!(read("/api/problems".into()).await["problems"].as_array().unwrap().len(), before);

    // Under watch, news is looked at and taken in without anybody asking.
    let (_, watch) = post("/api/watches".into(), json!({ "solve": newer, "name": "Payments" })).await;
    let watch: Value = serde_json::from_str(&watch).unwrap();
    let (status, event) = {
        let call = http.post(format!("{base}{}", watch["path"].as_str().unwrap())).bearer_auth(watch["token"].as_str().unwrap()).json(&json!({ "add": { "payments": [{ "payment_id": "P9", "date": "2025-02-10", "payee": "Nobody Inc", "amount": "75.00", "reference": "" }] } }));
        let answer = call.send().await.unwrap();
        (answer.status().as_u16(), answer.text().await.unwrap())
    };
    assert_eq!(status, 202, "{event}");
    let mut found = Value::Null;
    for _ in 0..300 {
        found = read("/api/problems".into()).await;
        if found["problems"].as_array().unwrap().iter().any(|p| p["subject"] == "P9") {
            break;
        }
        tokio::time::sleep(Duration::from_millis(100)).await;
    }
    assert!(found["problems"].as_array().unwrap().iter().any(|p| p["subject"] == "P9"), "{found}");
    assert!(state.audit_status().1, "every step is in the audit log");
}

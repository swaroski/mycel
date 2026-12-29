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
    assert_eq!((known["installed"].as_bool(), known["solvers"].as_array().unwrap().len()), (Some(true), 3));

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
    assert_eq!(rpc("mycel_list_solvers", json!({})).await.as_array().unwrap().len(), 3);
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
async fn a_python_without_the_solvers_is_an_error_when_it_was_chosen() {
    let settings = Settings { solvers: SolverPython::Use("/bin/false".into()), ..Default::default() };
    let refused = build_with(open_db(":memory:").unwrap(), Arc::new(OneCall("")), settings).await.err().unwrap().to_string();
    assert!(refused.contains("MYCEL_PYTHON=/bin/false"), "{refused}");
}

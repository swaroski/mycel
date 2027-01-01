//! End-to-end proof that the HTTP/DB boundary wires every crate together
//! exactly as `crates/mycel-examples/tests/reference_swarm.rs` does
//! in-process: discovery -> policy -> spawn -> collaboration -> model- and
//! tool-use -> injected-failure recovery -> verified result -> retained
//! learning, reused by a later run without re-triggering the failure.

use std::sync::Arc;
use std::time::Duration;

use mycel_server::provider::EchoProvider;
use mycel_server::{build_app, open_db};
use serde_json::Value;

async fn wait_for_terminal_event(state: &mycel_server::state::AppState, ws: &str) -> Vec<Value> {
    for _ in 0..200 {
        let events: Vec<(String, String)> = state
            .db
            .run({
                let ws = ws.to_string();
                move |conn| {
                    let mut stmt = conn.prepare(
                        "SELECT kind, payload FROM events WHERE workspace_id = ?1 ORDER BY seq",
                    )?;
                    stmt.query_map([&ws], |r| Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?)))?
                        .collect::<Result<Vec<_>, _>>()
                }
            })
            .await
            .unwrap();
        if events.iter().any(|(k, _)| k == "objective.completed" || k == "objective.failed") {
            return events
                .into_iter()
                .map(|(k, p)| serde_json::json!({ "kind": k, "payload": serde_json::from_str::<Value>(&p).unwrap() }))
                .collect();
        }
        tokio::time::sleep(Duration::from_millis(25)).await;
    }
    panic!("workspace {ws} did not reach a terminal event in time");
}

fn kinds(events: &[Value]) -> Vec<&str> {
    events.iter().map(|e| e["kind"].as_str().unwrap()).collect()
}

#[tokio::test]
async fn vertical_slice_runs_end_to_end_and_retains_learning() {
    let db = open_db(":memory:").unwrap();
    let state = build_app(db, Arc::new(EchoProvider)).await.unwrap();

    // First run: an injected tool failure is detected and automatically
    // rerouted to an alternate provider before the result is delivered.
    let ws1 = "ws-1".to_string();
    state
        .db
        .run({
            let ws1 = ws1.clone();
            move |conn| {
                conn.execute(
                    "INSERT INTO workspaces (id, objective, status, created_at) VALUES (?1, 'summarize the repo layout', 'running', '2026-01-01T00:00:00Z')",
                    [&ws1],
                )
            }
        })
        .await
        .unwrap();
    mycel_server::orchestrate::run(
        state.clone(),
        mycel_server::orchestrate::ObjectiveRequest {
            workspace_id: ws1.clone(),
            objective: "summarize the repo layout".into(),
            inject_failure: true,
            require_approval: false,
            dry_run: false,
            ..Default::default()
        },
    )
    .await;

    let events = wait_for_terminal_event(&state, &ws1).await;
    let k = kinds(&events);
    assert!(k.contains(&"discovery"));
    assert!(k.contains(&"policy.decision"));
    assert!(k.contains(&"agent.spawned"));
    assert!(k.contains(&"agent.task_claimed"));
    assert!(k.contains(&"healing.failure_detected"));
    assert!(k.contains(&"healing.recovered"));
    assert!(k.contains(&"agent.task_verified"));
    assert!(k.contains(&"result.delivered"));
    assert!(k.contains(&"learning.skill_promoted"));
    assert_eq!(k.last(), Some(&"objective.completed"));

    assert_eq!(state.memory.lock().await.get_skill("reroute_tool_shell_exec").unwrap().version, 1);

    // Second run: the learned recovery procedure is reused directly,
    // without re-triggering (or needing) the injected failure.
    let ws2 = "ws-2".to_string();
    state
        .db
        .run({
            let ws2 = ws2.clone();
            move |conn| {
                conn.execute(
                    "INSERT INTO workspaces (id, objective, status, created_at) VALUES (?1, 'list files', 'running', '2026-01-01T00:00:01Z')",
                    [&ws2],
                )
            }
        })
        .await
        .unwrap();
    mycel_server::orchestrate::run(
        state.clone(),
        mycel_server::orchestrate::ObjectiveRequest {
            workspace_id: ws2.clone(),
            objective: "list files".into(),
            inject_failure: false,
            require_approval: false,
            dry_run: false,
            ..Default::default()
        },
    )
    .await;

    let events2 = wait_for_terminal_event(&state, &ws2).await;
    let k2 = kinds(&events2);
    assert!(k2.contains(&"learning.skill_reused"), "{k2:?}");
    assert!(k2.contains(&"healing.skill_applied"), "{k2:?}");
    assert!(!k2.contains(&"healing.failure_detected"), "learned run should not relearn the failure");
    assert_eq!(k2.last(), Some(&"objective.completed"));

    assert_eq!(state.audit.read_all().unwrap().len(), 2, "one authorization decision per run");
}

#[tokio::test]
async fn a_denying_policy_stops_execution_before_any_tool_runs() {
    let db = open_db(":memory:").unwrap();
    let state = build_app(db, Arc::new(EchoProvider)).await.unwrap();
    // Replace the default policy with one that denies the terminal,
    // proving the orchestration actually honors mycel-policy.
    let mut state = Arc::try_unwrap(state).unwrap_or_else(|_| panic!("state must be uniquely owned here"));
    state.policy = mycel_policy::PolicySet::from_yaml("apiVersion: mycel.dev/v1alpha1\nkind: Policy\nid: deny-all\nsubjects:\n  - organization: mycel.workspace\nrules:\n  - { action: tool.shell_exec, effect: deny }\n").unwrap();
    let state = Arc::new(state);

    let ws = "ws-denied".to_string();
    state
        .db
        .run({
            let ws = ws.clone();
            move |conn| {
                conn.execute(
                    "INSERT INTO workspaces (id, objective, status, created_at) VALUES (?1, 'do something sensitive', 'running', '2026-01-01T00:00:00Z')",
                    [&ws],
                )
            }
        })
        .await
        .unwrap();
    mycel_server::orchestrate::run(
        state.clone(),
        mycel_server::orchestrate::ObjectiveRequest {
            workspace_id: ws.clone(),
            objective: "do something sensitive".into(),
            inject_failure: false,
            require_approval: true,
            dry_run: false,
            ..Default::default()
        },
    )
    .await;

    let events = wait_for_terminal_event(&state, &ws).await;
    let k = kinds(&events);
    assert_eq!(k.last(), Some(&"objective.failed"));
    assert!(!k.contains(&"tool.executed"), "a denied action must never reach the tool");
}

async fn body(res: axum::response::Response) -> Value {
    let bytes = axum::body::to_bytes(res.into_body(), 1 << 20).await.unwrap();
    serde_json::from_slice(&bytes).unwrap()
}

async fn run_objective(state: &Arc<mycel_server::state::AppState>, id: &str, inject_failure: bool) -> Vec<Value> {
    let ws = id.to_string();
    state
        .db
        .run({
            let ws = ws.clone();
            move |conn| {
                conn.execute(
                    "INSERT INTO workspaces (id, objective, status, created_at) VALUES (?1, 'list files', 'running', '2026-01-01T00:00:00Z')",
                    [&ws],
                )
            }
        })
        .await
        .unwrap();
    mycel_server::orchestrate::run(
        state.clone(),
        mycel_server::orchestrate::ObjectiveRequest {
            workspace_id: ws.clone(),
            objective: "list files".into(),
            inject_failure,
            require_approval: false,
            dry_run: false,
            ..Default::default()
        },
    )
    .await;
    wait_for_terminal_event(state, &ws).await
}

#[tokio::test]
async fn operations_endpoints_report_and_control_live_state() {
    use axum::Json;
    use axum::extract::{Path, State};
    use axum::http::StatusCode;
    use mycel_server::routes::ops;

    let db = open_db(":memory:").unwrap();
    let state = build_app(db, Arc::new(EchoProvider)).await.unwrap();
    run_objective(&state, "ws-a", true).await;

    // A promoted skill is listed as active, with its steps.
    let skills = body(ops::skills(State(state.clone())).await).await;
    assert_eq!(skills[0]["name"], "reroute_tool_shell_exec");
    assert_eq!(skills[0]["active"], true);
    assert_eq!(skills[0]["learned_in"], "ws-a");

    // The run left one episodic record; the registry lists both executors and the web reader.
    assert_eq!(body(ops::memory(State(state.clone())).await).await.as_array().unwrap().len(), 1);
    let providers: usize = state.tools.iter().map(|t| t.providers().len()).sum();
    assert!(providers >= 3, "two executors and the web reader, plus a browser where one is installed");
    assert_eq!(body(ops::registry(State(state.clone())).await).await.as_array().unwrap().len(), providers);
    let all = body(ops::events(State(state.clone())).await).await;
    assert!(all.as_array().unwrap().iter().all(|e| e["workspace_id"] == "ws-a"));

    // Forgetting the skill removes it from memory but not from history, and
    // forgetting it twice is a 404, not a silent success.
    let res = ops::forget_skill(State(state.clone()), Path("reroute_tool_shell_exec".into())).await;
    assert_eq!(res.status(), StatusCode::NO_CONTENT);
    let skills = body(ops::skills(State(state.clone())).await).await;
    assert_eq!(skills[0]["active"], false);
    let res = ops::forget_skill(State(state.clone()), Path("reroute_tool_shell_exec".into())).await;
    assert_eq!(res.status(), StatusCode::NOT_FOUND);

    // Out-of-range limits are rejected and change nothing.
    let bad = ops::Limits { max_concurrent_agents: 0, max_depth: 2 };
    assert_eq!(ops::set_limits(State(state.clone()), Json(bad)).await.status(), StatusCode::BAD_REQUEST);
    let system = body(ops::system(State(state.clone())).await).await;
    assert_eq!(system["ledger"]["budget"]["max_concurrent_agents"], 8);
    assert_eq!(system["audit"]["chain_valid"], true);

    // A limit of one agent is enforced: the next objective needs two and fails,
    // and cost already spent is carried over to the new limits.
    let spent = system["ledger"]["spent_cost"].clone();
    let one = ops::Limits { max_concurrent_agents: 1, max_depth: 2 };
    assert_eq!(ops::set_limits(State(state.clone()), Json(one)).await.status(), StatusCode::NO_CONTENT);
    let system = body(ops::system(State(state.clone())).await).await;
    assert_eq!(system["ledger"]["spent_cost"], spent);
    let events = run_objective(&state, "ws-b", false).await;
    assert_eq!(kinds(&events).last(), Some(&"objective.failed"));
    // The refused spawn released its slot, so raising the limit lets work run again.
    let system = body(ops::system(State(state.clone())).await).await;
    assert_eq!(system["ledger"]["active_agents"], 0);
    let two = ops::Limits { max_concurrent_agents: 2, max_depth: 2 };
    assert_eq!(ops::set_limits(State(state.clone()), Json(two)).await.status(), StatusCode::NO_CONTENT);
    let events = run_objective(&state, "ws-c", false).await;
    assert_eq!(kinds(&events).last(), Some(&"objective.completed"));
}

#[tokio::test]
async fn a_dry_run_plans_but_executes_nothing_and_never_waits_for_approval() {
    let db = open_db(":memory:").unwrap();
    let state = build_app(db, Arc::new(EchoProvider)).await.unwrap();
    let ws = mycel_server::orchestrate::submit(&state, "delete old logs".into(), false, true, true).await.unwrap();
    let events = wait_for_terminal_event(&state, &ws).await;
    let k = kinds(&events);
    assert!(k.contains(&"model.plan") && k.contains(&"tool.dry_run"), "{k:?}");
    assert!(!k.contains(&"tool.executed") && !k.contains(&"approval.requested"), "{k:?}");
    assert_eq!(k.last(), Some(&"objective.completed"));
    let summary = events.last().unwrap()["payload"]["summary"].as_str().unwrap();
    assert!(summary.starts_with("Dry run. Nothing was executed.") && summary.contains("approval"), "{summary}");
    assert_eq!(state.spawn_ledger.lock().await.active_agents(), 0);
}

#[tokio::test]
async fn the_stop_switch_refuses_new_work_and_fails_work_that_is_waiting() {
    use axum::Json;
    use axum::extract::State;
    use mycel_server::routes::ops;

    let db = open_db(":memory:").unwrap();
    let state = build_app(db, Arc::new(EchoProvider)).await.unwrap();
    // An objective that is parked on an approval when the stop arrives.
    let waiting = mycel_server::orchestrate::submit(&state, "restart the queue".into(), false, true, false).await.unwrap();
    for _ in 0..200 {
        let pending: i64 = state.db.run(|c| c.query_row("SELECT COUNT(*) FROM approvals", [], |r| r.get(0))).await.unwrap();
        if pending == 1 {
            break;
        }
        tokio::time::sleep(Duration::from_millis(10)).await;
    }

    ops::set_stopped(State(state.clone()), Json(ops::Stop { stopped: true })).await;
    assert_eq!(body(ops::system(State(state.clone())).await).await["stopped"], true);
    assert!(mycel_server::orchestrate::submit(&state, "anything".into(), false, false, false).await.is_err());
    let events = wait_for_terminal_event(&state, &waiting).await;
    assert_eq!(kinds(&events).last(), Some(&"objective.failed"));
    assert!(!kinds(&events).contains(&"tool.executed"));

    ops::set_stopped(State(state.clone()), Json(ops::Stop { stopped: false })).await;
    let events = run_objective(&state, "ws-after", false).await;
    assert_eq!(kinds(&events).last(), Some(&"objective.completed"));
}

#[tokio::test]
async fn a_person_approves_the_exact_command_that_then_runs() {
    let db = open_db(":memory:").unwrap();
    let state = build_app(db, Arc::new(EchoProvider)).await.unwrap();
    let base = serve(mycel_server::routes::router(state.clone())).await;
    let http = reqwest::Client::new();
    let ws = mycel_server::orchestrate::submit(&state, "restart the queue".into(), false, true, false).await.unwrap();

    // The pending request already carries the planned command.
    let mut pending = Value::Null;
    for _ in 0..200 {
        pending = http.get(format!("{base}/api/approvals")).send().await.unwrap().json().await.unwrap();
        if pending.as_array().is_some_and(|a| !a.is_empty()) {
            break;
        }
        tokio::time::sleep(Duration::from_millis(10)).await;
    }
    let approved = pending[0]["command"].as_str().expect("approval must show the command").to_string();
    assert_eq!(approved, "echo 'working on: restart the queue'");

    let id = pending[0]["id"].as_str().unwrap();
    let res = http.post(format!("{base}/api/approvals/{id}/decide")).json(&serde_json::json!({ "approved": true })).send().await.unwrap();
    assert_eq!(res.status(), 204);

    let events = wait_for_terminal_event(&state, &ws).await;
    let k = kinds(&events);
    assert_eq!(k.last(), Some(&"objective.completed"), "{k:?}");
    let at = |kind: &str| k.iter().position(|x| *x == kind).unwrap_or_else(|| panic!("no {kind} in {k:?}"));
    assert!(at("model.plan") < at("approval.requested") && at("approval.decided") < at("tool.executed"), "{k:?}");
    assert_eq!(events[at("approval.requested")]["payload"]["command"], approved);
    assert_eq!(events[at("tool.executed")]["payload"]["command"], approved, "what ran must be what was approved");
}

async fn serve(app: axum::Router) -> String {
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let addr = listener.local_addr().unwrap();
    tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
    format!("http://{addr}")
}

#[tokio::test]
async fn with_a_token_the_api_is_closed_until_you_sign_in() {
    const TOKEN: &str = "0123456789abcdef0123456789abcdef";
    let db = open_db(":memory:").unwrap();
    let state = build_app(db, Arc::new(EchoProvider)).await.unwrap();
    let base = serve(mycel_server::auth::protect(mycel_server::routes::router(state), Some(TOKEN.into()))).await;
    let http = reqwest::Client::new();
    let get = |path: &'static str| http.get(format!("{base}{path}"));

    assert_eq!(get("/api/objectives").send().await.unwrap().status(), 401);
    assert_eq!(get("/api/system").header("authorization", "Bearer wrong").send().await.unwrap().status(), 401);
    assert_eq!(get("/api/objectives").bearer_auth(TOKEN).send().await.unwrap().status(), 200);
    let session: Value = get("/api/session").send().await.unwrap().json().await.unwrap();
    assert_eq!(session, serde_json::json!({ "required": true, "signed_in": false }));

    let sign_in = |token: &'static str| http.post(format!("{base}/api/session")).json(&serde_json::json!({ "token": token }));
    assert_eq!(sign_in("not the token").send().await.unwrap().status(), 401);
    let res = sign_in(TOKEN).send().await.unwrap();
    assert_eq!(res.status(), 204);
    let cookie = res.headers()["set-cookie"].to_str().unwrap().to_string();
    assert!(cookie.contains("HttpOnly") && cookie.contains("SameSite=Strict"), "{cookie}");
    let pair = cookie.split(';').next().unwrap().to_string();
    assert_eq!(get("/api/objectives").header("cookie", &pair).send().await.unwrap().status(), 200);
    let session: Value = get("/api/session").header("cookie", &pair).send().await.unwrap().json().await.unwrap();
    assert_eq!(session["signed_in"], true);
}

#[tokio::test]
async fn an_openai_compatible_server_can_plan_and_summarize() {
    use axum::routing::post;
    use mycel_server::provider::{ModelProvider, OpenAiCompatible};

    // Stands in for OpenAI, OpenRouter or Ollama: answers with the key and model it was sent.
    let mock = axum::Router::new().route(
        "/v1/chat/completions",
        post(|headers: axum::http::HeaderMap, axum::Json(body): axum::Json<Value>| async move {
            let key = headers.get("authorization").and_then(|v| v.to_str().ok()).unwrap_or("none").to_string();
            let content = format!("  {} | {} | {}  ", body["model"].as_str().unwrap(), key, body["messages"][1]["content"].as_str().unwrap());
            axum::Json(serde_json::json!({ "choices": [{ "message": { "role": "assistant", "content": content } }], "usage": { "total_tokens": 7 } }))
        }),
    );
    let base = serve(mock).await;
    let provider = OpenAiCompatible::new("compatible", format!("{base}/v1/"), Some("sk-test".into()), "some-model");
    assert_eq!(provider.name(), "compatible: some-model");
    assert_eq!(provider.complete("system", "list files").await.unwrap(), "some-model | Bearer sk-test | list files");
    // A reply is read as the agent's next step: here, one shell command.
    let step = provider.next("list files", &[], "a shell command", "").await.unwrap();
    assert!(matches!(step, mycel_server::provider::Next::Call(call) if call.starts_with("some-model | Bearer sk-test | Task: list files")));
    // Saved knowledge is put in front of the task.
    let step = provider.next("list files", &[], "a shell command", "## Deploys\nAlways blue-green.").await.unwrap();
    assert!(matches!(step, mycel_server::provider::Next::Call(call) if call.contains("wrote down for you:")));

    // Inside an objective every call is counted, and refused once its limit is reached.
    let run = Arc::new(mycel_server::state::RunContext::new(10));
    mycel_server::state::RUN
        .scope(run.clone(), async {
            provider.complete("s", "u").await.unwrap();
            provider.complete("s", "u").await.unwrap();
            assert!(provider.complete("s", "u").await.unwrap_err().to_string().contains("token limit (14 of 10 used)"));
        })
        .await;
    assert_eq!(run.tokens(), 14);
    assert!(provider.summarize("list files", "a.txt").await.unwrap().contains("Tool output:\na.txt"));

    // An objective can be given a lower limit of its own, and never a higher one than the server's.
    let state = build_app(open_db(":memory:").unwrap(), Arc::new(provider.clone())).await.unwrap();
    let api = serve(mycel_server::routes::router(state.clone())).await;
    let start = async |limit: u64| {
        let body = serde_json::json!({ "objective": "list files", "max_tokens": limit });
        let response = reqwest::Client::new().post(format!("{api}/api/objectives")).json(&body).send().await.unwrap();
        (response.status().as_u16(), response.json::<Value>().await.unwrap_or_default())
    };
    assert_eq!(start(0).await.0, 400);
    let events = wait_for_terminal_event(&state, start(10).await.1["id"].as_str().unwrap()).await;
    assert!(events.last().unwrap()["payload"]["error"].as_str().unwrap().contains("token limit (14 of 10 used)"), "{:?}", events.last());
    assert_eq!(*of_kind(&events, "model.usage")[0], serde_json::json!({ "tokens": 14, "limit": 10 }));
    let events = wait_for_terminal_event(&state, start(u64::MAX).await.1["id"].as_str().unwrap()).await;
    assert_eq!(of_kind(&events, "model.usage")[0]["limit"], 500_000);

    // An objective can ask for another model, if the operator listed it.
    let settings = mycel_server::Settings { models: vec!["other-model".into()], max_tokens: Some(20), ..Default::default() };
    let state = mycel_server::build_with(open_db(":memory:").unwrap(), Arc::new(provider.clone()), settings).await.unwrap();
    let api = serve(mycel_server::routes::router(state.clone())).await;
    let ask = async |model: &str| {
        let body = serde_json::json!({ "objective": "list files", "model": model });
        let response = reqwest::Client::new().post(format!("{api}/api/objectives")).json(&body).send().await.unwrap();
        (response.status().as_u16(), response.json::<Value>().await.unwrap_or_default())
    };
    assert_eq!(ask("unlisted-model").await.0, 400);
    let events = wait_for_terminal_event(&state, ask("other-model").await.1["id"].as_str().unwrap()).await;
    assert!(of_kind(&events, "model.plan")[0]["command"].as_str().unwrap().starts_with("other-model | Bearer sk-test"), "{events:?}");

    // A server that is not there is an error, never a silent fallback.
    let gone = OpenAiCompatible::new("compatible", "http://127.0.0.1:1/v1", None, "m");
    assert!(gone.next("x", &[], "", "").await.is_err());
}

/// Makes one call, and then fails for as long as `down` says.
struct Unsteady {
    down: std::sync::atomic::AtomicBool,
    seen: std::sync::Mutex<Vec<(String, Vec<mycel_server::provider::Call>)>>,
}

#[async_trait::async_trait]
impl mycel_server::provider::ModelProvider for Unsteady {
    async fn complete(&self, _system: &str, user: &str) -> anyhow::Result<String> {
        Ok(user.into())
    }
    fn name(&self) -> &str {
        "unsteady"
    }
    async fn decompose(&self, _objective: &str) -> anyhow::Result<Vec<String>> {
        assert!(self.down.load(std::sync::atomic::Ordering::SeqCst), "split only once");
        Ok(vec!["a".into(), "b".into()])
    }
    async fn next(&self, task: &str, calls: &[mycel_server::provider::Call], _tools: &str, _notes: &str) -> anyhow::Result<mycel_server::provider::Next> {
        use mycel_server::provider::Next;
        self.seen.lock().unwrap().push((task.into(), calls.to_vec()));
        if calls.is_empty() {
            return Ok(Next::Call(format!("echo {task}")));
        }
        if task == "b" && self.down.load(std::sync::atomic::Ordering::SeqCst) {
            // Late enough for the other task to be verified first.
            tokio::time::sleep(Duration::from_millis(1500)).await;
            anyhow::bail!("the model is down");
        }
        Ok(Next::Done(calls.last().unwrap().1.trim().to_string()))
    }
    async fn verify(&self, _task: &str, _calls: &[mycel_server::provider::Call], _result: &str) -> anyhow::Result<bool> {
        Ok(true)
    }
}

#[tokio::test]
async fn an_objective_that_was_cut_off_goes_on_where_it_stopped() {
    use std::sync::atomic::Ordering::SeqCst;
    let provider = Arc::new(Unsteady { down: true.into(), seen: Default::default() });
    let state = build_app(open_db(":memory:").unwrap(), provider.clone()).await.unwrap();
    let base = serve(mycel_server::routes::router(state.clone())).await;
    let http = reqwest::Client::new();
    let go_on = async |id: &str| http.post(format!("{base}/api/objectives/{id}/continue")).send().await.unwrap().status().as_u16();
    let row = async |id: &str| -> Value { http.get(format!("{base}/api/objectives/{id}")).send().await.unwrap().json().await.unwrap() };
    let request = mycel_server::orchestrate::ObjectiveRequest {
        objective: "a; b".into(),
        attachments: vec![mycel_server::orchestrate::Attachment { name: "f.bin".into(), content: vec![0, 255, 7] }],
        ..Default::default()
    };
    let id = mycel_server::orchestrate::submit_in(&state, None, request).await.unwrap();
    assert_eq!(go_on(&id).await, 409, "it is still running");
    let events = wait_for_terminal_event(&state, &id).await;
    assert!(events.last().unwrap()["payload"]["error"].as_str().unwrap().contains("the model is down"));
    assert_eq!((of_kind(&events, "tool.executed").len(), of_kind(&events, "agent.task_verified").len()), (2, 1));
    assert_eq!(row(&id).await["can_continue"], true);

    // As after a crash in the middle of a call: chosen, and never reported back.
    let ws = id.clone();
    state.db.run(move |conn| conn.execute("UPDATE workspaces SET status = 'running' WHERE id = ?1", [&ws])).await.unwrap();
    state.emit(&id, "model.plan", serde_json::json!({ "agent": "x", "task_id": "task-2", "step": 2, "command": "send the letter" })).await.unwrap();
    mycel_server::orchestrate::recover(&state).await.unwrap();

    provider.down.store(false, SeqCst);
    provider.seen.lock().unwrap().clear();
    assert_eq!((go_on(&id).await, go_on(&id).await, go_on("nothing").await), (202, 409, 409));
    for _ in 0..200 {
        if row(&id).await["status"] == "completed" {
            break;
        }
        tokio::time::sleep(Duration::from_millis(25)).await;
    }
    // Only the open task was taken up, with the call it had made and the one nobody knows about.
    let seen = provider.seen.lock().unwrap().clone();
    assert_eq!((seen.len(), seen[0].0.as_str(), seen[0].1.len()), (1, "b", 2), "{seen:?}");
    assert_eq!((seen[0].1[0].0.as_str(), seen[0].1[0].1.trim(), seen[0].1[1].0.as_str()), ("echo b", "b", "send the letter"));
    assert!(seen[0].1[1].1.contains("not known whether"));
    let events = wait_for_terminal_event(&state, &id).await;
    assert_eq!((of_kind(&events, "tool.executed").len(), of_kind(&events, "objective.decomposed").len(), of_kind(&events, "objective.received").len()), (2, 1, 1));
    // The file went to the new agent too, and what is finished is not kept.
    assert_eq!(of_kind(&events, "files.attached").len(), 3);
    assert_eq!((&row(&id).await["can_continue"], go_on(&id).await), (&Value::Bool(false), 409));
}

#[tokio::test]
async fn an_objective_ends_at_its_limit_in_dollars() {
    use mycel_server::provider::{ModelProvider, OpenAiCompatible};
    let mock = axum::Router::new().fallback(axum::routing::any(|| async {
        axum::Json(serde_json::json!({ "choices": [{ "message": { "content": "ls" } }], "usage": { "prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1100, "prompt_tokens_details": { "cached_tokens": 400 } } }))
    }));
    let provider = Arc::new(OpenAiCompatible::new("compatible", serve(mock).await, None, "m"));
    let with = async |prices: &str| {
        let settings = mycel_server::Settings { prices: mycel_server::prices::Prices::parse(prices).unwrap(), max_cost: Some(0.004), ..Default::default() };
        let state = mycel_server::build_with(open_db(":memory:").unwrap(), provider.clone() as Arc<dyn ModelProvider>, settings).await.unwrap();
        let id = mycel_server::orchestrate::submit(&state, "list files".into(), false, false, true).await.unwrap();
        wait_for_terminal_event(&state, &id).await
    };
    // 600 read at $2, 400 from the cache at $1 and 100 written at $10 for a million: $0.0026 a call.
    let events = with("m=2/10/1/2").await;
    assert_eq!((of_kind(&events, "model.usage")[0]["dollars"].as_f64(), kinds(&events).last()), (Some(0.0052), Some(&"objective.completed")));
    let events = with("m=4/20/2/4").await;
    assert!(events.last().unwrap()["payload"]["error"].as_str().unwrap().contains("cost limit ($0.0052 of $0.0040 spent)"), "{events:?}");
    // A model whose price nobody wrote down is never asked.
    let events = with("other=1/1").await;
    assert!(events.last().unwrap()["payload"]["error"].as_str().unwrap().contains("no price for m") && of_kind(&events, "model.usage").is_empty(), "{events:?}");
}

#[tokio::test]
async fn azure_and_bedrock_are_asked_the_way_they_expect() {
    use axum::routing::any;
    use mycel_server::provider::{Bedrock, ModelProvider, OpenAiCompatible};
    let mock = axum::Router::new().fallback(any(|uri: axum::http::Uri, headers: axum::http::HeaderMap, axum::Json(body): axum::Json<Value>| async move {
        let said = serde_json::json!({ "path": uri.path(), "api-key": headers.get("api-key").map(|v| v.to_str().unwrap()), "bearer": headers.get("authorization").map(|v| v.to_str().unwrap()), "body": body }).to_string();
        if uri.path().contains("silent") {
            return axum::Json(serde_json::json!({ "output": { "message": { "content": [{ "reasoningContent": {} }] } } }));
        }
        axum::Json(serde_json::json!({
            "choices": [{ "message": { "content": said } }],
            "output": { "message": { "role": "assistant", "content": [{ "reasoningContent": {} }, { "text": said }] } }, "usage": { "inputTokens": 5, "outputTokens": 2, "cacheReadInputTokens": 3, "totalTokens": 7 }
        }))
    }));
    let base = serve(mock).await;
    let read = |text: String| serde_json::from_str::<Value>(&text).unwrap();

    let azure = OpenAiCompatible::azure(&base, "k".into(), "my-deployment");
    let said = read(azure.complete("s", "u").await.unwrap());
    assert_eq!((said["path"].as_str(), said["api-key"].as_str(), said["bearer"].is_null(), said["body"]["model"].as_str()), (Some("/openai/v1/chat/completions"), Some("k"), true, Some("my-deployment")));

    let bedrock = Bedrock::new(base.clone(), "k".into(), "openai.gpt-oss-120b-1:0");
    let run = Arc::new(mycel_server::state::RunContext::new(100));
    let said = read(mycel_server::state::RUN.scope(run.clone(), bedrock.complete("s", "u")).await.unwrap());
    assert_eq!((said["path"].as_str(), said["bearer"].as_str(), run.tokens()), (Some("/model/openai.gpt-oss-120b-1:0/converse"), Some("Bearer k"), 10));
    assert_eq!((&said["body"]["system"], &said["body"]["messages"][0]["content"]), (&serde_json::json!([{ "text": "s" }]), &serde_json::json!([{ "text": "u" }])));
    // Claude keeps what it has read, and the slash of a profile's address stays in its place.
    let said = read(Bedrock::new(base.clone(), "k".into(), "arn:aws:bedrock:us-east-1:1:inference-profile/us.anthropic.claude-x").complete("s", "u").await.unwrap());
    assert!(said["path"].as_str().unwrap().ends_with("inference-profile%2Fus.anthropic.claude-x/converse") && said["body"]["system"][1] == serde_json::json!({ "cachePoint": { "type": "default" } }), "{said}");
    assert!(Bedrock::new(base, "k".into(), "silent").complete("s", "u").await.is_err());
}

#[tokio::test]
async fn another_agent_can_run_and_follow_an_objective_over_mcp() {
    use axum::Json;
    use axum::extract::State;
    use mycel_server::mcp;

    let db = open_db(":memory:").unwrap();
    let state = build_app(db, Arc::new(EchoProvider)).await.unwrap();
    let rpc = |method: &'static str, params: Value| {
        let state = state.clone();
        async move {
            let msg = serde_json::json!({ "jsonrpc": "2.0", "id": 1, "method": method, "params": params });
            body(mcp::handle(State(state), Default::default(), Json(msg)).await).await
        }
    };
    let tool = |name: &'static str, args: Value| {
        let call = rpc("tools/call", serde_json::json!({ "name": name, "arguments": args }));
        async move {
            let res = call.await;
            let text = res["result"]["content"][0]["text"].as_str().unwrap().to_string();
            (res["result"]["isError"].as_bool().unwrap(), text)
        }
    };

    let init = rpc("initialize", serde_json::json!({ "protocolVersion": "2025-03-26" })).await;
    assert_eq!(init["result"]["protocolVersion"], "2025-03-26");
    // Four of them are about problems, and five more come where the solvers are installed.
    assert_eq!(rpc("tools/list", Value::Null).await["result"]["tools"].as_array().unwrap().len(), if state.solvers.is_some() { 13 } else { 8 });
    assert_eq!(rpc("nope", Value::Null).await["error"]["code"], -32601);
    let note = serde_json::json!({ "jsonrpc": "2.0", "method": "notifications/initialized" });
    assert_eq!(mcp::handle(State(state.clone()), Default::default(), Json(note)).await.status(), 202);

    assert!(tool("mycel_run_objective", serde_json::json!({ "objective": "  " })).await.0);
    let (failed, text) = tool("mycel_run_objective", serde_json::json!({ "objective": "list files", "dry_run": true })).await;
    assert!(!failed, "{text}");
    let id = serde_json::from_str::<Value>(&text).unwrap()["id"].as_str().unwrap().to_string();
    wait_for_terminal_event(&state, &id).await;
    let (_, status) = tool("mycel_objective_status", serde_json::json!({ "id": id })).await;
    assert!(status.contains("\"status\":\"completed\"") && status.contains("Dry run"), "{status}");
    assert!(tool("mycel_objective_status", serde_json::json!({ "id": "missing" })).await.0);

    assert!(!tool("mycel_stop", Value::Null).await.0);
    assert!(state.is_stopped());
    let (refused, why) = tool("mycel_run_objective", serde_json::json!({ "objective": "list files" })).await;
    assert!(refused && why.contains("stopped"), "{why}");
}

/* ───────────── The swarm: several agents, grants, verification ───────────── */

/// A stand-in model with a fixed split and a fixed plan, whose verifier
/// rejects task "a" a set number of times.
struct Scripted {
    tasks: &'static [&'static str],
    plan: &'static str,
    rejections: std::sync::atomic::AtomicUsize,
    /// The background the swarm handed over with the last step.
    notes: std::sync::Mutex<String>,
    /// What it plans in place of a task that failed.
    instead: &'static [&'static str],
    /// The task and what it was given, each time an agent begins one.
    begun: std::sync::Mutex<Vec<(String, String)>>,
}

#[async_trait::async_trait]
impl mycel_server::provider::ModelProvider for Scripted {
    async fn complete(&self, _system: &str, user: &str) -> anyhow::Result<String> {
        Ok(user.to_string())
    }
    fn name(&self) -> &str {
        "scripted"
    }
    async fn decompose(&self, _objective: &str) -> anyhow::Result<Vec<String>> {
        Ok(self.tasks.iter().map(|t| t.to_string()).collect())
    }
    async fn replan(&self, _objective: &str, _task: &str, _calls: &[mycel_server::provider::Call], _tools: &str) -> anyhow::Result<Vec<String>> {
        Ok(self.instead.iter().map(|t| t.to_string()).collect())
    }
    async fn next(&self, task: &str, calls: &[mycel_server::provider::Call], _tools: &str, notes: &str) -> anyhow::Result<mycel_server::provider::Next> {
        use mycel_server::provider::Next;
        *self.notes.lock().unwrap() = notes.to_string();
        let given = calls.first().filter(|c| c.0 == mycel_server::provider::GIVEN).map(|c| c.1.clone());
        let calls = &calls[usize::from(given.is_some())..];
        if calls.is_empty() {
            self.begun.lock().unwrap().push((task.into(), given.unwrap_or_default()));
        }
        // The script is `;`-separated calls, made in order, then a result.
        let script: Vec<String> = if self.plan.is_empty() { vec![format!("echo {task}")] } else { self.plan.split(';').map(|c| c.trim().to_string()).collect() };
        Ok(match script.get(calls.len()) {
            Some(call) => Next::Call(call.clone()),
            None => Next::Done(calls.last().map(|(_, output)| output.trim().to_string()).unwrap_or_default()),
        })
    }
    async fn verify(&self, task: &str, _calls: &[mycel_server::provider::Call], _result: &str) -> anyhow::Result<bool> {
        use std::sync::atomic::Ordering::SeqCst;
        Ok(task != "never" && !(task == "a" && self.rejections.fetch_update(SeqCst, SeqCst, |n| n.checked_sub(1)).is_ok()))
    }
}

fn scripted(tasks: &'static [&'static str], plan: &'static str, rejections: usize) -> Arc<Scripted> {
    Arc::new(Scripted { tasks, plan, rejections: rejections.into(), notes: Default::default(), instead: &[], begun: Default::default() })
}

fn of_kind<'a>(events: &'a [Value], kind: &str) -> Vec<&'a Value> {
    events.iter().filter(|e| e["kind"] == kind).map(|e| &e["payload"]).collect()
}

async fn agents(state: &Arc<mycel_server::state::AppState>) -> Value {
    body(mycel_server::routes::ops::agents(axum::extract::State(state.clone())).await).await
}

#[tokio::test]
async fn a_task_waits_for_the_results_it_needs() {
    let model = scripted(&["a", "b", "after 1, 2: c", "after 3: d"], "", 0);
    let state = build_app(open_db(":memory:").unwrap(), model.clone()).await.unwrap();
    let ws = mycel_server::orchestrate::submit(&state, "x".into(), false, false, false).await.unwrap();
    let events = wait_for_terminal_event(&state, &ws).await;
    assert_eq!(kinds(&events).last(), Some(&"objective.completed"), "{:?}", events.last());
    let begun = model.begun.lock().unwrap().clone();
    assert_eq!(begun[2..].iter().map(|b| b.0.as_str()).collect::<Vec<_>>(), ["c", "d"]);
    assert!(begun[0].1.is_empty() && begun[1].1.is_empty());
    assert!(begun[2].1.contains("Task: a\nResult: a") && begun[2].1.contains("Task: b\nResult: b"), "{begun:?}");
    assert!(begun[3].1.contains("Result: c") && !begun[3].1.contains("Task: a"), "{begun:?}");
    // What it was told is no call of its own.
    assert!(of_kind(&events, "model.plan").iter().all(|p| p["step"] == 1));
}

#[tokio::test]
async fn a_task_that_failed_is_planned_another_way_once() {
    let run = async |tasks, instead, rejections| {
        let model = Arc::new(Scripted { tasks, plan: "", rejections: std::sync::atomic::AtomicUsize::new(rejections), notes: Default::default(), instead, begun: Default::default() });
        let state = build_app(open_db(":memory:").unwrap(), model.clone()).await.unwrap();
        let ws = mycel_server::orchestrate::submit(&state, "x".into(), false, false, false).await.unwrap();
        (wait_for_terminal_event(&state, &ws).await, model.begun.lock().unwrap().clone())
    };
    let (events, begun) = run(&["a", "after 1: z"], &["b", "after 1: c"], 9).await;
    assert_eq!(kinds(&events).last(), Some(&"objective.completed"), "{:?}", events.last());
    let new = of_kind(&events, "objective.replanned");
    assert_eq!((new.len(), &new[0]["task_id"], &new[0]["tasks"], of_kind(&events, "agent.task_rejected").len()), (1, &"task-1".into(), &serde_json::json!(["b", "after 1: c"]), 2));
    // Two agents tried the first task. Then came its replacements, and last what had waited for it.
    assert_eq!(begun.iter().map(|b| b.0.as_str()).collect::<Vec<_>>(), ["a", "a", "b", "c", "z"]);
    assert!(begun[2].1.contains("rejected. That agent reported: a") && begun[4].1.contains("Task: c") && begun[4].1.contains("Task: b"), "{begun:?}");
    // One agent alone gets a second way too, and never a third.
    let (events, begun) = run(&["a"], &["never"], 9).await;
    assert!(kinds(&events).last() == Some(&"objective.failed") && of_kind(&events, "objective.replanned").len() == 1 && begun.len() == 2, "{begun:?}");
}

#[tokio::test]
async fn an_agent_that_makes_the_same_call_again_and_again_is_stopped() {
    // The fourth call is refused with a reason, and a fifth ends the task.
    let state = build_app(open_db(":memory:").unwrap(), scripted(&["b"], "echo x; echo x; echo x; echo x; echo x; echo x", 0)).await.unwrap();
    let ws = mycel_server::orchestrate::submit(&state, "b".into(), false, false, false).await.unwrap();
    let events = wait_for_terminal_event(&state, &ws).await;
    assert_eq!((of_kind(&events, "tool.executed").len(), of_kind(&events, "agent.stuck").len()), (3, 1), "{events:?}");
    assert!(of_kind(&events, "agent.task_verified")[0]["result"].as_str().unwrap().contains("kept making the same call: echo x"));
    // One that takes the hint goes on, and so does one whose calls differ in between.
    for plan in ["echo x; echo x; echo x; echo x; echo y", "echo x; echo x; echo y; echo x; echo x"] {
        let state = build_app(open_db(":memory:").unwrap(), scripted(&["b"], plan, 0)).await.unwrap();
        let ws = mycel_server::orchestrate::submit(&state, "b".into(), false, false, false).await.unwrap();
        let events = wait_for_terminal_event(&state, &ws).await;
        assert!(!of_kind(&events, "agent.task_verified")[0]["result"].as_str().unwrap().contains("kept making"), "{plan}");
    }
}

#[tokio::test]
async fn one_agent_can_be_given_the_whole_objective() {
    let state = build_app(open_db(":memory:").unwrap(), Arc::new(EchoProvider)).await.unwrap();
    let request = mycel_server::orchestrate::ObjectiveRequest { objective: "list files; count lines; show the date".into(), one_agent: true, ..Default::default() };
    let ws = mycel_server::orchestrate::submit_in(&state, None, request).await.unwrap();
    let events = wait_for_terminal_event(&state, &ws).await;
    assert_eq!(kinds(&events).last(), Some(&"objective.completed"), "{:?}", events.last());
    assert_eq!(of_kind(&events, "agent.spawned").len(), 2);
    assert_eq!(of_kind(&events, "objective.decomposed")[0]["tasks"], serde_json::json!(["list files; count lines; show the date"]));
}

#[tokio::test]
async fn several_workers_share_one_objective_each_under_its_own_grant() {
    let state = build_app(open_db(":memory:").unwrap(), Arc::new(EchoProvider)).await.unwrap();
    let ws = mycel_server::orchestrate::submit(&state, "list files; count lines; show the date".into(), false, false, false).await.unwrap();
    let events = wait_for_terminal_event(&state, &ws).await;
    assert_eq!(kinds(&events).last(), Some(&"objective.completed"), "{:?}", events.last());

    // One coordinator and one worker per task. A worker's grant reaches its
    // own terminal only, never the whole fleet's.
    let spawned = of_kind(&events, "agent.spawned");
    assert_eq!(spawned.len(), 4);
    let coordinator = spawned[0]["id"].as_str().unwrap();
    assert_eq!(spawned[0]["role"], "coordinator");
    assert!(spawned[0]["scopes"].as_array().unwrap().contains(&"sandbox://*".into()));
    for (n, worker) in spawned[1..].iter().enumerate() {
        assert_eq!(worker["parent"], coordinator);
        let scopes = worker["scopes"].as_array().unwrap();
        assert!(scopes.contains(&format!("sandbox://worker-{}/*", n + 1).into()) && !scopes.contains(&"sandbox://*".into()), "{scopes:?}");
    }

    // Every task was claimed by a worker, run, and verified by the
    // coordinator, never by the agent that did the work.
    let tasks = |kind: &str| {
        let mut ids: Vec<String> = of_kind(&events, kind).iter().map(|p| p["task_id"].as_str().unwrap().to_string()).collect();
        ids.sort();
        ids
    };
    for kind in ["agent.task_claimed", "tool.executed", "agent.task_verified"] {
        assert_eq!(tasks(kind), ["task-1", "task-2", "task-3"], "{kind}");
    }
    for verdict in of_kind(&events, "agent.task_verified") {
        assert_eq!(verdict["verifier"], coordinator);
        assert_ne!(verdict["worker"], coordinator);
    }

    // Each tool call left one decision made through a two-link grant chain.
    let decisions = state.audit.read_all().unwrap();
    assert_eq!(decisions.len(), 3);
    for d in &decisions {
        assert_eq!(d.record.decision, Some(mycel_core::Outcome::Allow));
        assert_eq!((d.record.delegation_depth, d.record.grant_ids.len()), (Some(1), 2));
        assert_eq!(d.record.chain[0], coordinator);
        assert_eq!(d.record.purpose.as_deref(), Some(ws.as_str()));
    }

    // The agents outlive the objective: asleep now, and woken for the next
    // one instead of new ones being made.
    assert_eq!(state.spawn_ledger.lock().await.active_agents(), 0);
    let fleet = agents(&state).await;
    assert_eq!(fleet.as_array().unwrap().len(), 4);
    assert!(fleet.as_array().unwrap().iter().all(|a| a["status"] == "Sleeping" && a["runs"] == 1), "{fleet}");
    assert!(fleet[1]["resources"].as_array().unwrap().contains(&"sandbox://worker-1/*".into()));
    let events = run_objective(&state, "ws-next", false).await;
    assert_eq!(of_kind(&events, "agent.spawned")[1]["id"], "spiffe://mycel.workspace/agents/worker-1");
    let fleet = agents(&state).await;
    assert_eq!(fleet.as_array().unwrap().len(), 4);
    assert_eq!((&fleet[0]["runs"], &fleet[1]["runs"], &fleet[2]["runs"]), (&2.into(), &2.into(), &1.into()));
}

#[tokio::test]
async fn a_rejected_task_is_redone_by_a_different_worker_or_fails_the_objective() {
    // Rejected once: the other worker redoes it and the objective completes.
    let state = build_app(open_db(":memory:").unwrap(), scripted(&["a", "b"], "", 1)).await.unwrap();
    let ws = mycel_server::orchestrate::submit(&state, "two things".into(), false, false, false).await.unwrap();
    let events = wait_for_terminal_event(&state, &ws).await;
    assert_eq!(kinds(&events).last(), Some(&"objective.completed"), "{:?}", events.last());
    let rejected = of_kind(&events, "agent.task_rejected");
    assert_eq!(rejected.len(), 1);
    let redone = of_kind(&events, "agent.task_verified").into_iter().find(|p| p["task_id"] == rejected[0]["task_id"]).unwrap();
    assert_ne!(redone["worker"], rejected[0]["worker"], "the agent whose work was rejected must not redo it");

    // Rejected every time: the objective fails, nothing is delivered and
    // every agent is released.
    let state = build_app(open_db(":memory:").unwrap(), scripted(&["a", "b"], "", usize::MAX)).await.unwrap();
    let ws = mycel_server::orchestrate::submit(&state, "two things".into(), false, false, false).await.unwrap();
    let events = wait_for_terminal_event(&state, &ws).await;
    assert_eq!(kinds(&events).last(), Some(&"objective.failed"));
    assert!(events.last().unwrap()["payload"]["error"].as_str().unwrap().contains("rejected"));
    assert!(!kinds(&events).contains(&"result.delivered"));
    assert_eq!(of_kind(&events, "agent.task_rejected").len(), 2);
    assert_eq!(state.spawn_ledger.lock().await.active_agents(), 0);
    assert!(agents(&state).await.as_array().unwrap().iter().all(|a| a["status"] == "Sleeping"));
}

#[tokio::test]
async fn a_call_policy_does_not_allow_is_refused_before_the_tool_and_recorded() {
    // Plain http is outside the default policy, which allows https pages only.
    let state = build_app(open_db(":memory:").unwrap(), scripted(&["a"], "fetch http://example.com/", 0)).await.unwrap();
    let ws = mycel_server::orchestrate::submit(&state, "read a page".into(), false, false, false).await.unwrap();
    let events = wait_for_terminal_event(&state, &ws).await;
    assert_eq!(kinds(&events).last(), Some(&"objective.failed"));
    assert!(!kinds(&events).contains(&"tool.executed"));
    let decision = of_kind(&events, "policy.decision")[0];
    assert_eq!((&decision["action"], &decision["resource"]), (&"web.fetch".into(), &"http://example.com/".into()));
    let recorded = state.audit.read_all().unwrap();
    assert_eq!(recorded.last().unwrap().record.decision, Some(mycel_core::Outcome::Deny));
}

#[tokio::test]
async fn what_the_runtime_knows_survives_a_restart() {
    use axum::Json;
    use axum::extract::State;
    use mycel_server::routes::ops;

    let dir = std::env::temp_dir().join(format!("mycel-test-{}", uuid::Uuid::now_v7()));
    std::fs::create_dir_all(&dir).unwrap();
    let path = dir.join("mycel.db");
    let path = path.to_str().unwrap();

    let (audit_events, key) = {
        let state = build_app(open_db(path).unwrap(), Arc::new(EchoProvider)).await.unwrap();
        // Learns a recovery, then the operator lowers a limit and stops everything.
        run_objective(&state, "ws-1", true).await;
        let limits = ops::Limits { max_concurrent_agents: 3, max_depth: 2 };
        assert!(ops::set_limits(State(state.clone()), Json(limits)).await.status().is_success());
        ops::set_stopped(State(state.clone()), Json(ops::Stop { stopped: true })).await;
        // An objective the process dies in the middle of, waiting on a person.
        state
            .db
            .run(|c| {
                c.execute("INSERT INTO workspaces (id, objective, status, created_at) VALUES ('ws-dead', 'x', 'running', '2026-01-01T00:00:00Z')", [])?;
                c.execute("INSERT INTO approvals (id, workspace_id, action, resource, reason, status, created_at) VALUES ('a1', 'ws-dead', 'tool.shell_exec', 'sandbox://worker-1/exec', 'r', 'pending', '2026-01-01T00:00:00Z')", [])
            })
            .await
            .unwrap();
        (state.audit.read_all().unwrap().len(), state.authority.public_key())
    };

    let state = build_app(open_db(path).unwrap(), Arc::new(EchoProvider)).await.unwrap();
    assert!(state.is_stopped(), "a stop must outlive the process");
    assert_eq!(state.authority.public_key(), key, "a runner told this key once must still trust the server");
    assert_eq!(state.memory.lock().await.get_skill("reroute_tool_shell_exec").unwrap().steps["retry_with"], "executor-backup");
    let system = body(ops::system(State(state.clone())).await).await;
    assert_eq!(system["ledger"]["budget"]["max_concurrent_agents"], 3);
    assert_eq!((&system["ledger"]["spent_cost"], &system["ledger"]["active_agents"]), (&2.into(), &0.into()));
    assert_eq!(system["audit"]["chain_valid"], true);
    assert_eq!(system["audit"]["events"], audit_events);
    assert_eq!(body(ops::memory(State(state.clone())).await).await.as_array().unwrap().len(), 1);

    // Interrupted work is closed out, not left running or waiting forever.
    let (status, pending): (String, i64) = state
        .db
        .run(|c| {
            Ok((
                c.query_row("SELECT status FROM workspaces WHERE id = 'ws-dead'", [], |r| r.get(0))?,
                c.query_row("SELECT COUNT(*) FROM approvals WHERE status = 'pending'", [], |r| r.get(0))?,
            ))
        })
        .await
        .unwrap();
    assert_eq!((status.as_str(), pending), ("failed", 0));

    // The same agents wake up for the next objective and apply what was learned.
    ops::set_stopped(State(state.clone()), Json(ops::Stop { stopped: false })).await;
    let events = run_objective(&state, "ws-2", false).await;
    assert_eq!(kinds(&events).last(), Some(&"objective.completed"));
    assert!(kinds(&events).contains(&"learning.skill_reused"));
    let fleet = agents(&state).await;
    assert_eq!(fleet.as_array().unwrap().len(), 2);
    assert!(fleet.as_array().unwrap().iter().all(|a| a["runs"] == 2), "{fleet}");
    std::fs::remove_dir_all(&dir).unwrap();
}

#[tokio::test]
async fn the_terminal_is_isolated_and_each_agent_keeps_its_own_files() {
    use mycel_server::tool::{Sandbox, Shell, Tool};

    let root = std::env::temp_dir().join(format!("mycel-test-{}", uuid::Uuid::now_v7()));
    let shell = Shell { root: root.clone(), sandbox: Sandbox::detect().await, quota_bytes: 1 << 20, runners: Default::default() };
    assert!(matches!(shell.sandbox, Sandbox::Bubblewrap), "this check needs bubblewrap: {:?}", shell.sandbox);
    let run = async |agent: &str, command: &str| shell.call(agent, command).await.unwrap();

    // An agent's files are still there on its next call, and are its own.
    run("worker-1", "echo mine > note.txt").await;
    assert_eq!(run("worker-1", "cat note.txt").await.trim(), "mine");
    assert_eq!(run("worker-2", "ls").await.trim(), "");

    // The host is out of reach: no home directory, no system files, no
    // writes outside the agent's directory, no network, no host environment.
    let home = std::env::var("HOME").unwrap();
    assert!(run("worker-1", &format!("ls -d {home}")).await.contains("No such file"));
    assert!(run("worker-1", "cat /etc/passwd").await.contains("No such file"));
    assert!(run("worker-1", "touch /usr/x").await.contains("Read-only"));
    assert_eq!(run("worker-1", "grep -c : /proc/net/dev").await.trim(), "1", "only loopback may exist");
    assert_eq!(run("worker-1", "echo $HOME $USER; cat /proc/sys/kernel/hostname").await.trim(), "/workspace\nagent");
    // A failed command says so, for the verifier to see.
    assert!(run("worker-1", "exit 3").await.contains("exit status: 3"));
    // One command cannot fill the disk with a single file or hold the CPU.
    assert_eq!(run("worker-1", "ulimit -t; ulimit -f; ulimit -v; ulimit -p").await.split_whitespace().collect::<Vec<_>>(), ["20", "204800", "4194304", "256"]);
    // Nor fill it with many: over its quota (1 MB here) an agent can delete but not write.
    run("worker-2", "head -c 2M /dev/zero > a").await;
    let over = run("worker-2", "echo more > b").await;
    assert!(over.contains("nothing can be written until you delete files"), "{over}");
    assert!(run("worker-2", "rm a; wc -c < b").await.starts_with("0\n"), "nothing was written, and deleting still works");
    assert_eq!(run("worker-2", "echo more > b; cat b").await.trim(), "more");
    // A command that passes the quota while it runs is stopped then, not after its ten seconds.
    let began = std::time::Instant::now();
    let stopped = run("worker-2", "i=0; while :; do i=$((i+1)); head -c 400K /dev/zero > part$i; sleep 0.2; done").await;
    assert!(stopped.contains("stopped: this command took your directory past its 1 MB limit"), "{stopped}");
    assert!(began.elapsed() < Duration::from_secs(6), "{:?}", began.elapsed());
    tokio::time::sleep(Duration::from_millis(400)).await;
    let files = run("worker-2", "ls | wc -l").await;
    tokio::time::sleep(Duration::from_millis(600)).await;
    assert_eq!(run("worker-2", "ls | wc -l").await.lines().next(), files.lines().next(), "nothing it started is still writing");
    run("worker-2", "rm part*").await;
    // With room to spare in the directory, or a slow disk lets the 1 MB limit stop it first.
    let roomy = Shell { root: root.clone(), sandbox: Sandbox::detect().await, quota_bytes: 1 << 30, runners: Default::default() };
    assert!(roomy.call("worker-1", "head -c 110M /dev/zero > big; ls -l big").await.unwrap().contains("File size limit exceeded"));
    std::fs::remove_dir_all(&root).unwrap();
}

#[tokio::test]
async fn an_agent_works_a_task_over_several_steps_in_its_own_directory() {
    let plan = "printf 'a\\nb\\nc\\n' > lines.txt; wc -l < lines.txt";
    let state = build_app(open_db(":memory:").unwrap(), scripted(&["count the lines"], plan, 0)).await.unwrap();
    let ws = mycel_server::orchestrate::submit(&state, "count the lines".into(), false, false, false).await.unwrap();
    let events = wait_for_terminal_event(&state, &ws).await;
    assert_eq!(kinds(&events).last(), Some(&"objective.completed"), "{:?}", events.last());

    // Two calls by the same agent; the second reads the file the first wrote.
    let ran = of_kind(&events, "tool.executed");
    assert_eq!(ran.len(), 2);
    assert_eq!(ran[0]["agent"], ran[1]["agent"]);
    assert_eq!(ran[1]["output"].as_str().unwrap().trim(), "3");
    assert_eq!(of_kind(&events, "agent.task_verified")[0]["result"], "3");
    // Each call was authorized on its own.
    assert_eq!(state.audit.read_all().unwrap().len(), 2);
}

#[tokio::test]
async fn a_failed_call_goes_back_to_the_agent_instead_of_ending_the_objective() {
    // The first call is refused by the web reader (not a public address); the agent carries on.
    let state = build_app(open_db(":memory:").unwrap(), scripted(&["a"], "fetch https://127.0.0.1/; echo recovered", 0)).await.unwrap();
    let ws = mycel_server::orchestrate::submit(&state, "read a page".into(), false, false, false).await.unwrap();
    let events = wait_for_terminal_event(&state, &ws).await;
    assert_eq!(kinds(&events).last(), Some(&"objective.completed"), "{:?}", events.last());
    let ran = of_kind(&events, "tool.executed");
    assert_eq!(ran[0]["ok"], false);
    assert!(ran[0]["output"].as_str().unwrap().starts_with("[error]"), "{}", ran[0]["output"]);
    assert_eq!((&ran[1]["ok"], ran[1]["output"].as_str().unwrap().trim()), (&true.into(), "recovered"));
}

/* ───────────── Mail, retirement and terminal limits ───────────── */

fn mail_config(api: Option<String>) -> mycel_server::Settings {
    let mail = mycel_server::mail::MailConfig { domain: "agents.test".into(), api: api.map(|base| (base, "re_test".into())), webhook_secret: None };
    mycel_server::Settings { mail: Some(mail), ..Default::default() }
}

/// Waits for the first request a person has to decide, and returns it.
async fn pending_approval(http: &reqwest::Client, base: &str) -> Value {
    for _ in 0..300 {
        let pending: Value = http.get(format!("{base}/api/approvals")).send().await.unwrap().json().await.unwrap();
        if let Some(first) = pending.as_array().and_then(|a| a.first()) {
            return first.clone();
        }
        tokio::time::sleep(Duration::from_millis(10)).await;
    }
    panic!("nothing asked for approval");
}

async fn approve(http: &reqwest::Client, base: &str, request: &Value) {
    let id = request["id"].as_str().unwrap();
    let res = http.post(format!("{base}/api/approvals/{id}/decide")).json(&serde_json::json!({ "approved": true })).send().await.unwrap();
    assert_eq!(res.status(), 204);
}

#[tokio::test]
async fn an_email_leaves_from_the_agents_own_address_only_after_a_person_approves() {
    use axum::routing::post;

    // Stands in for the mail provider: keeps what it was sent.
    let sent: Arc<std::sync::Mutex<Vec<(String, Value)>>> = Arc::default();
    let seen = sent.clone();
    let provider = axum::Router::new().route(
        "/emails",
        post(move |headers: axum::http::HeaderMap, axum::Json(message): axum::Json<Value>| {
            let seen = seen.clone();
            async move {
                let key = headers.get("authorization").and_then(|v| v.to_str().ok()).unwrap_or_default().to_string();
                seen.lock().unwrap().push((key, message));
                axum::Json(serde_json::json!({ "id": "1" }))
            }
        }),
    );
    let api = serve(provider).await;
    let plan = r"mail dana@example.com | Tuesday | Works for me.\nSee you then.";
    let state = mycel_server::build_with(open_db(":memory:").unwrap(), scripted(&["reply to Dana"], plan, 0), mail_config(Some(api))).await.unwrap();
    let base = serve(mycel_server::routes::router(state.clone())).await;
    let http = reqwest::Client::new();

    // The objective did not ask for approvals: policy alone holds the email back.
    let ws = mycel_server::orchestrate::submit(&state, "reply to Dana".into(), false, false, false).await.unwrap();
    let request = pending_approval(&http, &base).await;
    assert_eq!((&request["action"], &request["resource"]), (&"mail.send".into(), &"mail://worker-1/to/dana@example.com".into()));
    assert_eq!(request["command"], plan, "the person sees the whole email");
    assert!(sent.lock().unwrap().is_empty(), "nothing leaves before the decision");

    approve(&http, &base, &request).await;
    let events = wait_for_terminal_event(&state, &ws).await;
    assert_eq!(kinds(&events).last(), Some(&"objective.completed"), "{:?}", events.last());
    let sent = sent.lock().unwrap();
    assert_eq!(sent.len(), 1);
    assert_eq!(sent[0].0, "Bearer re_test");
    let expected = serde_json::json!({ "from": "worker-1@agents.test", "to": ["dana@example.com"], "subject": "Tuesday", "text": "Works for me.\nSee you then." });
    assert_eq!(sent[0].1, expected);
    let decisions: Vec<_> = state.audit.read_all().unwrap().iter().map(|d| (d.record.decision, d.record.approval_id.is_some())).collect();
    assert_eq!(decisions, [(Some(mycel_core::Outcome::RequireApproval), false), (Some(mycel_core::Outcome::Allow), true)]);
}

#[tokio::test]
async fn agents_read_only_their_own_mail_and_can_write_to_each_other() {
    use axum::Json;
    use axum::extract::State;
    use mycel_server::routes::ops;

    let state = mycel_server::build_with(open_db(":memory:").unwrap(), scripted(&["check the mail"], "inbox", 0), mail_config(None)).await.unwrap();
    let inbound = async |from: &str, to: &str| {
        let mail = ops::InboundMail { from: from.into(), to: to.into(), subject: "Invoice 14".into(), text: "Attached, as agreed.".into() };
        ops::inbound_mail(State(state.clone()), Json(mail)).await.status().as_u16()
    };
    let check_mail = async || {
        let ws = mycel_server::orchestrate::submit(&state, "check the mail".into(), false, false, false).await.unwrap();
        let events = wait_for_terminal_event(&state, &ws).await;
        assert_eq!(kinds(&events).last(), Some(&"objective.completed"), "{:?}", events.last());
        of_kind(&events, "tool.executed")[0]["output"].as_str().unwrap().to_string()
    };

    // No agent exists yet, so no address does either.
    assert_eq!(inbound("dana@example.com", "worker-1@agents.test").await, 404);
    assert_eq!(check_mail().await, "Your address is worker-1@agents.test. No mail yet.");

    // Mail from outside arrives for a working agent at this domain, and for nobody else.
    assert_eq!(inbound("Dana Lee <dana@example.com>", "worker-1@agents.test").await, 204);
    assert_eq!(inbound("dana@example.com", "nobody@agents.test").await, 404);
    assert_eq!(inbound("dana@example.com", "worker-1@elsewhere.test").await, 404);
    assert_eq!(inbound("not an address", "worker-1@agents.test").await, 400);

    // One agent writes to another without any outside provider. Without
    // one, mail to the outside is refused, and so is a doubled recipient.
    let send = state.tool("mail.send").unwrap();
    assert_eq!(send.call("coordinator-1", "worker-1@agents.test | Status? | Anything new?").await.unwrap(), "Delivered to worker-1@agents.test.");
    for refused in ["worker-9@agents.test | a | b", "dana@example.com | a | b", "a@b.co, c@d.co | a | b", "worker-1@agents.test | no body"] {
        assert!(send.call("coordinator-1", refused).await.is_err(), "{refused}");
    }

    let inbox = check_mail().await;
    let at = |text: &str| inbox.find(text).unwrap_or_else(|| panic!("no {text:?} in {inbox}"));
    assert!(at("From: coordinator-1@agents.test") < at("From: dana@example.com"), "newest first");
    assert!(at("Subject: Status?") < at("Subject: Invoice 14") && inbox.contains("Attached, as agreed."));
    // The coordinator's own inbox holds none of it.
    assert_eq!(state.tool("mail.read").unwrap().call("coordinator-1", "").await.unwrap(), "Your address is coordinator-1@agents.test. No mail yet.");

    let fleet = agents(&state).await;
    assert_eq!(fleet[1]["email"], "worker-1@agents.test");
    let own = fleet[1]["resources"].as_array().unwrap().iter().filter(|r| *r == "mail://worker-1/*").count();
    assert_eq!(own, 1, "{fleet}");
}

#[tokio::test]
async fn a_retired_agent_is_cut_off_mid_objective_and_never_woken() {
    let state = build_app(open_db(":memory:").unwrap(), Arc::new(EchoProvider)).await.unwrap();
    let base = serve(mycel_server::routes::router(state.clone())).await;
    let http = reqwest::Client::new();
    let retire = async |name: &str| http.post(format!("{base}/api/agents/{name}/retire")).send().await.unwrap().status().as_u16();

    // Its worker is waiting on a person when the operator retires it.
    let ws = mycel_server::orchestrate::submit(&state, "restart the queue".into(), false, true, false).await.unwrap();
    let request = pending_approval(&http, &base).await;
    assert_eq!(retire("worker-1").await, 204);
    approve(&http, &base, &request).await;

    // The approved call is refused all the same: the grant no longer verifies.
    let events = wait_for_terminal_event(&state, &ws).await;
    assert_eq!(kinds(&events).last(), Some(&"objective.failed"));
    assert!(!kinds(&events).contains(&"tool.executed"));
    let refused = of_kind(&events, "policy.decision").into_iter().last().unwrap();
    assert_eq!((&refused["outcome"], &refused["reason"]), (&"DENY".into(), &serde_json::json!(mycel_core::ReasonCode::AgentRevoked)));

    let fleet = agents(&state).await;
    assert_eq!((&fleet[0]["status"], &fleet[1]["status"]), (&"Sleeping".into(), &"Terminated".into()), "{fleet}");
    assert_eq!(state.spawn_ledger.lock().await.active_agents(), 0);
    assert_eq!((retire("worker-1").await, retire("nobody").await), (404, 404));
    // A restart forgets nothing: the list of the retired is filled from the agents table.
    let agent = mycel_core::AgentId::parse("spiffe://mycel.workspace/agents/worker-1").unwrap();
    let scope = vec![mycel_core::ResourcePattern::parse("sandbox://worker-1/*").unwrap()];
    let action = vec![mycel_core::Capability::parse("tool.shell_exec").unwrap()];
    let after_restart = build_app(state.db.clone(), scripted(&["x"], "true", 0)).await.unwrap();
    mycel_server::orchestrate::recover(&after_restart).await.unwrap();
    let held = after_restart.authority.root(agent, action.clone(), scope.clone(), "ws").unwrap();
    let proof = held.prove(after_restart.authority.audience(), b"id").unwrap();
    assert!(after_restart.authority.authorize(&held.chain, &proof, &action[0], &mycel_core::ResourcePattern::parse("sandbox://worker-1/exec").unwrap(), b"id").is_err());
    assert!(state.audit.read_all().unwrap().iter().any(|e| e.record.action.as_deref() == Some("agent.retire") && e.record.detail.as_deref() == Some("worker-1")));

    // The next objective gets a new worker, never the retired one.
    let events = run_objective(&state, "ws-next", false).await;
    assert_eq!(kinds(&events).last(), Some(&"objective.completed"));
    assert_eq!(of_kind(&events, "agent.spawned")[1]["id"], "spiffe://mycel.workspace/agents/worker-2");
}

#[tokio::test]
async fn an_agent_with_its_own_machine_runs_its_commands_there() {
    use mycel_server::runner::{self, Runners};
    use mycel_server::tool::{Sandbox, Shell, Tool};

    const TOKEN: &str = "0123456789abcdef0123456789abcdef";
    let tmp = std::env::temp_dir().join(format!("mycel-test-{}", uuid::Uuid::now_v7()));
    let sandbox = Sandbox::detect().await;
    let shell = |root: &str, runners| Shell { root: tmp.join(root), sandbox: sandbox.clone(), quota_bytes: 1 << 20, runners };

    // The server's side: one coordinator, and a grant for each worker that
    // covers that worker's own things and nothing else.
    use mycel_core::{AgentId, ResourcePattern};
    use mycel_server::authz::{Authority, Gate, Held, WARRANT};
    let caps = runner::capabilities();
    let res = |v: &[&str]| v.iter().map(|s| ResourcePattern::parse(s).unwrap()).collect::<Vec<_>>();
    let agent = |name: &str| AgentId::parse(&format!("spiffe://mycel.workspace/agents/{name}")).unwrap();
    let authority = Authority::new("mycel.workspace", &caps, mycel_grant::KeyPair::generate()).unwrap();
    let root = authority.root(agent("coordinator-1"), caps.clone(), res(&["sandbox://*", "https://*", "browser://*"]), "ws-1").unwrap();
    let grant = |name: &str| authority.delegate(&root, agent(name), caps.clone(), res(&[&format!("sandbox://{name}/*"), "https://*", &format!("browser://{name}/*")])).unwrap();
    let (worker_1, worker_2) = (grant("worker-1"), grant("worker-2"));

    // The other machine: a runner with its own directory for agents, told
    // only the public half of the key that signs grants.
    let there = mycel_server::tool::Browser::detect(tmp.join("machine")).await;
    let has_browser = there.is_some();
    let gate = Gate::new("mycel.workspace", &authority.public_key(), &caps, 30).unwrap();
    let machine = serve(runner::router(shell("machine", Default::default()), there, None, TOKEN.into(), gate)).await;
    let here = shell("server", Runners::parse(&format!("worker-1={machine}"), TOKEN).unwrap());
    let run = async |held: &Held, agent: &str, command: &str| WARRANT.scope(held.clone(), here.call(agent, command)).await;

    // worker-1's files land on its machine; worker-2 has none and stays on the server.
    assert_eq!(run(&worker_1, "worker-1", "echo there > where; cat where").await.unwrap().trim(), "there");
    run(&worker_2, "worker-2", "echo here > where").await.unwrap();
    assert!(tmp.join("machine/worker-1/where").is_file() && !tmp.join("server/worker-1").exists());
    assert!(tmp.join("server/worker-2/where").is_file() && !tmp.join("machine/worker-2").exists());
    // A failed command comes back the same way it does locally.
    assert!(run(&worker_1, "worker-1", "exit 3").await.unwrap().contains("exit status: 3"));

    // The runner answers nobody without the token.
    let wrong = shell("server", Runners::parse(&format!("worker-1={machine}"), "wrong-token-wrong-token-wrong").unwrap());
    assert!(WARRANT.scope(worker_1.clone(), wrong.call("worker-1", "id")).await.unwrap_err().to_string().contains("401"));

    // The token alone runs nothing: the machine wants worker-1's own grant.
    let refused = async |held: Option<&Held>| match held {
        Some(held) => run(held, "worker-1", "id").await.unwrap_err().to_string(),
        None => here.call("worker-1", "id").await.unwrap_err().to_string(),
    };
    assert!(refused(None).await.contains("carries the agent's grant"));
    // Not another worker's grant, not the coordinator's, and not one signed by somebody else.
    assert!(refused(Some(&worker_2)).await.contains("403"));
    assert!(refused(Some(&root)).await.contains("this grant is not worker-1's"));
    let stranger = Authority::new("mycel.workspace", &caps, mycel_grant::KeyPair::generate()).unwrap();
    let forged = stranger.root(agent("worker-1"), caps.clone(), res(&["sandbox://*"]), "ws-1").unwrap();
    assert!(refused(Some(&forged)).await.contains("403"));

    // Sent by hand with the token: no grant, a name that could leave the
    // directory, a proof for other bytes, and a proof used twice.
    let http = reqwest::Client::new();
    let send = async |body: &str, proof: Option<&str>| {
        let mut request = http.post(format!("{machine}/api/exec")).bearer_auth(TOKEN).body(body.to_string());
        if let Some(proof) = proof {
            request = request.header("x-mycel-grants", worker_1.chain.join(" ")).header("x-mycel-proof", proof);
        }
        request.send().await.unwrap().status().as_u16()
    };
    let id = serde_json::json!({ "agent": "worker-1", "command": "id" }).to_string();
    let proof = worker_1.prove("mycel.workspace", id.as_bytes()).unwrap();
    assert_eq!(send(&id, None).await, 403);
    assert_eq!((send(r#"{"agent":"../server","command":"id"}"#, None).await, send(r#"{"agent":"","command":"id"}"#, None).await), (400, 400));
    assert_eq!(send(r#"{"agent":"worker-1","command":"cat /etc/passwd"}"#, Some(&proof)).await, 403);
    assert_eq!((send(&id, Some(&proof)).await, send(&id, Some(&proof)).await), (200, 403));

    // Files go in and out of its directory on that machine, under the same grant.
    WARRANT.scope(worker_1.clone(), here.put("worker-1", "data.csv", b"a,b".to_vec())).await.unwrap();
    assert_eq!(std::fs::read(tmp.join("machine/worker-1/attachments/data.csv")).unwrap(), b"a,b");
    let listed = WARRANT.scope(worker_1.clone(), here.files("worker-1")).await.unwrap();
    assert_eq!(listed.iter().map(|f| f.path.as_str()).collect::<Vec<_>>(), ["attachments/data.csv", "where"]);
    assert_eq!(WARRANT.scope(worker_1.clone(), here.file("worker-1", "attachments/data.csv")).await.unwrap(), b"a,b");
    assert!(WARRANT.scope(worker_1.clone(), here.file("worker-1", "../worker-2/x")).await.unwrap_err().to_string().contains("no such file"));
    assert!(WARRANT.scope(worker_2.clone(), here.files("worker-1")).await.unwrap_err().to_string().contains("403"));
    assert!(here.put("worker-1", "x", vec![]).await.unwrap_err().to_string().contains("carries the agent's grant"));

    // Retired, an agent is cut off on its own machine as well. Telling the
    // machine takes the token, and a name it could be an agent's.
    let retire = async |token: &str, agent: &str| http.post(format!("{machine}/api/retire")).bearer_auth(token).json(&serde_json::json!({ "agent": agent })).send().await.unwrap().status().as_u16();
    assert_eq!((retire("wrong-token-wrong-token-wrong", "worker-2").await, retire(TOKEN, "../x").await), (401, 400));
    let over_there = Runners::parse(&format!("worker-1={machine},worker-2={machine}"), TOKEN).unwrap();
    let elsewhere = shell("server", over_there.clone());
    assert!(WARRANT.scope(worker_2.clone(), elsewhere.call("worker-2", "echo still here")).await.is_ok());
    over_there.retire("worker-2").await.unwrap();
    over_there.retire("worker-9").await.unwrap();
    assert!(WARRANT.scope(worker_2.clone(), elsewhere.call("worker-2", "id")).await.unwrap_err().to_string().contains("403"));
    assert!(run(&worker_1, "worker-1", "id").await.is_ok(), "the others carry on");

    // The machine wrote the retirement down: restarted, it still refuses worker-2.
    let restarted = serve(runner::router(shell("machine", Default::default()), None, None, TOKEN.into(), Gate::new("mycel.workspace", &authority.public_key(), &caps, 30).unwrap())).await;
    let again = shell("server", Runners::parse(&format!("worker-1={restarted},worker-2={restarted}"), TOKEN).unwrap());
    assert!(WARRANT.scope(worker_2.clone(), again.call("worker-2", "id")).await.unwrap_err().to_string().contains("403"));
    assert!(WARRANT.scope(worker_1.clone(), again.call("worker-1", "id")).await.is_ok());

    // Its browser is on that machine too, behind the same rules: the
    // refusals below come back from the runner.
    if let (true, Some(browser)) = (has_browser, mycel_server::tool::Browser::detect(tmp.join("server")).await) {
        use mycel_server::tool::Step;
        let browser = browser.with(Default::default(), Runners::parse(&format!("worker-1={machine}"), TOKEN).unwrap());
        let step = async |held: &Held, step: Step| WARRANT.scope(held.clone(), browser.step("worker-1", step)).await.unwrap_err().to_string();
        let private = step(&worker_1, Step::Open("https://127.0.0.1/".into())).await;
        assert!(private.contains("worker-1's machine answered 422") && private.contains("not a public address"), "{private}");
        let closed = step(&worker_1, Step::Act("click x".into())).await;
        assert!(closed.contains("worker-1's machine answered 422") && closed.contains("no page is open"), "{closed}");
        // Nobody else drives worker-1's browser, and its grant covers no secret.
        assert!(step(&worker_2, Step::Act("click x".into())).await.contains("403"));
        let fill = Step::Fill { name: "github".into(), field: "Password".into(), value: "x".into(), site: "github.com".into() };
        assert!(step(&worker_1, fill).await.contains("403"));
    }
    std::fs::remove_dir_all(&tmp).unwrap();
}

#[tokio::test]
async fn a_stored_secret_is_asked_for_by_name_and_its_value_stays_out_of_sight() {
    let secrets = mycel_server::tool::Secrets::parse([("GITHUB".to_string(), "github.com:hunter2-hunter2".to_string())]).unwrap();
    let settings = mycel_server::Settings { secrets, ..Default::default() };
    // The agent writes the name in capitals; it is the same secret.
    let plan = "type Password | secret:GITHUB";
    let state = mycel_server::build_with(open_db(":memory:").unwrap(), scripted(&["sign in"], plan, 0), settings).await.unwrap();
    if state.tool("browser.fill_secret").is_err() {
        eprintln!("skipped: no Chromium on this machine");
        return;
    }
    let base = serve(mycel_server::routes::router(state.clone())).await;
    let http = reqwest::Client::new();
    let ws = mycel_server::orchestrate::submit(&state, "sign in".into(), false, false, false).await.unwrap();

    // Policy holds each use back for a person, who sees the name and nothing more.
    let request = pending_approval(&http, &base).await;
    assert_eq!((&request["action"], &request["resource"], &request["command"]), (&"browser.fill_secret".into(), &"secret://github".into(), &plan.into()));
    approve(&http, &base, &request).await;
    let events = wait_for_terminal_event(&state, &ws).await;
    assert_eq!(kinds(&events).last(), Some(&"objective.completed"), "{:?}", events.last());
    // No page is open, so nothing was typed anywhere, and the agent is told so.
    assert!(of_kind(&events, "tool.executed")[0]["output"].as_str().unwrap().contains("no page is open"));
    // The value is in no event and no audit record.
    assert!(!serde_json::to_string(&events).unwrap().contains("hunter2"));
    assert!(!serde_json::to_string(&state.audit.read_all().unwrap()).unwrap().contains("hunter2"));
    assert!(body(mycel_server::routes::ops::registry(axum::extract::State(state.clone())).await).await.to_string().contains("browser-secrets"));
}

#[tokio::test]
async fn one_objective_can_be_stopped_without_stopping_the_rest() {
    let state = build_app(open_db(":memory:").unwrap(), Arc::new(EchoProvider)).await.unwrap();
    let base = serve(mycel_server::routes::router(state.clone())).await;
    let http = reqwest::Client::new();
    let cancel = async |id: &str| http.post(format!("{base}/api/objectives/{id}/cancel")).send().await.unwrap().status().as_u16();

    // It is waiting on a person when the operator stops it.
    let ws = mycel_server::orchestrate::submit(&state, "restart the queue".into(), false, true, false).await.unwrap();
    pending_approval(&http, &base).await;
    assert_eq!(cancel(&ws).await, 204);
    let events = wait_for_terminal_event(&state, &ws).await;
    assert_eq!(kinds(&events).last(), Some(&"objective.failed"));
    assert!(events.last().unwrap()["payload"]["error"].as_str().unwrap().contains("cancelled by the operator"));
    assert!(!kinds(&events).contains(&"tool.executed"));
    let pending: Value = http.get(format!("{base}/api/approvals")).send().await.unwrap().json().await.unwrap();
    assert_eq!(pending.as_array().unwrap().len(), 0, "its open question is closed with it");
    assert_eq!(state.spawn_ledger.lock().await.active_agents(), 0);
    // It is over, so there is nothing left to stop, and other work goes on as before.
    assert_eq!((cancel(&ws).await, cancel("nope").await), (404, 404));
    assert!(!state.is_stopped());
    let events = run_objective(&state, "ws-next", false).await;
    assert_eq!(kinds(&events).last(), Some(&"objective.completed"));
}

#[tokio::test]
async fn what_the_operator_saved_as_knowledge_reaches_every_agent() {
    let provider = scripted(&["deploy"], "", 0);
    let state = build_app(open_db(":memory:").unwrap(), provider.clone()).await.unwrap();
    state
        .db
        .run(|c| c.execute("INSERT INTO knowledge (id, title, content, created_at) VALUES ('k1', 'Deploys', 'Always blue-green.', '2026-01-01T00:00:00Z')", []))
        .await
        .unwrap();
    let ws = mycel_server::orchestrate::submit(&state, "deploy".into(), false, false, false).await.unwrap();
    let events = wait_for_terminal_event(&state, &ws).await;
    assert_eq!(kinds(&events).last(), Some(&"objective.completed"));
    assert_eq!(of_kind(&events, "knowledge.used")[0]["titles"], serde_json::json!(["Deploys"]));
    assert_eq!(*provider.notes.lock().unwrap(), "## Deploys\nAlways blue-green.\n\n");

    // What the operator says to a running objective reaches its agent at the next step.
    let base = serve(mycel_server::routes::router(state.clone())).await;
    let http = reqwest::Client::new();
    let steer = async |id: &str, text: &str| {
        http.post(format!("{base}/api/objectives/{id}/steer")).json(&serde_json::json!({ "text": text })).send().await.unwrap().status().as_u16()
    };
    let ws = mycel_server::orchestrate::submit(&state, "deploy".into(), false, true, false).await.unwrap();
    let request = pending_approval(&http, &base).await;
    assert_eq!((steer(&ws, "Skip the staging step.").await, steer(&ws, " ").await, steer("nope", "x").await), (204, 400, 404));
    approve(&http, &base, &request).await;
    let events = wait_for_terminal_event(&state, &ws).await;
    assert_eq!(kinds(&events).last(), Some(&"objective.completed"));
    assert_eq!(of_kind(&events, "operator.steered")[0]["text"], "Skip the staging step.");
    assert!(provider.notes.lock().unwrap().ends_with("## The operator said, while you were working\nSkip the staging step.\n\n"));
    assert_eq!(steer(&ws, "too late").await, 404);

    // The list says what each objective used: none here, as the scripted model reports no tokens.
    let listed: Value = http.get(format!("{base}/api/objectives")).send().await.unwrap().json().await.unwrap();
    assert_eq!(listed.as_array().unwrap().len(), 2);
    assert!(listed[0]["tokens"] == 0 && listed[0]["seconds"].as_i64().unwrap() >= 0, "{listed}");
    let events = state.emit(&ws, "model.usage", serde_json::json!({ "tokens": 321, "limit": 500 })).await;
    assert!(events.is_ok());
    let one: Value = http.get(format!("{base}/api/objectives/{ws}")).send().await.unwrap().json().await.unwrap();
    assert_eq!(one["tokens"], 321);

    // The security screen is told the rules in force, and the public half of the key only.
    let security: Value = http.get(format!("{base}/api/security")).send().await.unwrap().json().await.unwrap();
    assert_eq!((&security["organization"], &security["max_tokens"], &security["mail"]), (&"mycel.workspace".into(), &500_000.into(), &Value::Null));
    let rules = security["policies"][0]["rules"].as_array().unwrap();
    assert!(rules.iter().any(|r| r["action"] == "tool.shell_exec" && r["effect"] == "allow"), "{rules:?}");
    assert!(security["signing_key"].as_str().is_some_and(|kid| !kid.is_empty()) && !security.to_string().contains("\"d\""));
}

#[tokio::test]
async fn a_projects_notes_go_only_to_its_own_objectives() {
    let provider = scripted(&["invoice"], "", 0);
    let state = build_app(open_db(":memory:").unwrap(), provider.clone()).await.unwrap();
    let base = serve(mycel_server::routes::router(state.clone())).await;
    let http = reqwest::Client::new();
    let post = async |path: &str, body: Value| http.post(format!("{base}{path}")).json(&body).send().await.unwrap();
    let note = |title: &str, project: Option<&str>| serde_json::json!({ "title": title, "content": "x", "project": project });
    assert!(post("/api/knowledge", note("Everyone", None)).await.status().is_success());
    assert!(post("/api/knowledge", note("Billing only", Some(" Billing "))).await.status().is_success());
    assert_eq!(post("/api/knowledge", note("Bad", Some("two\nlines"))).await.status(), 400);

    let run = async |project: Option<&str>| {
        let started: Value = post("/api/objectives", serde_json::json!({ "objective": "invoice", "project": project })).await.json().await.unwrap();
        let events = wait_for_terminal_event(&state, started["id"].as_str().unwrap()).await;
        assert_eq!(kinds(&events).last(), Some(&"objective.completed"));
        of_kind(&events, "knowledge.used")[0]["titles"].clone()
    };
    assert_eq!(run(None).await, serde_json::json!(["Everyone"]));
    assert_eq!(run(Some("Billing")).await, serde_json::json!(["Billing only", "Everyone"]));
    assert_eq!(run(Some("Growth")).await, serde_json::json!(["Everyone"]));

    let listed: Value = http.get(format!("{base}/api/objectives")).send().await.unwrap().json().await.unwrap();
    let projects: Vec<&Value> = listed.as_array().unwrap().iter().map(|w| &w["project"]).collect();
    assert_eq!(projects, [&Value::from("Growth"), &Value::from("Billing"), &Value::Null]);
    let notes: Value = http.get(format!("{base}/api/knowledge")).send().await.unwrap().json().await.unwrap();
    assert_eq!(notes[0]["project"], "Billing");
}

#[tokio::test]
async fn an_objective_can_be_given_only_some_of_the_tools() {
    let plan = "fetch https://example.com/; echo hi";
    let state = build_app(open_db(":memory:").unwrap(), scripted(&["say hi"], plan, 0)).await.unwrap();
    let base = serve(mycel_server::routes::router(state.clone())).await;
    let http = reqwest::Client::new();
    let start = async |extra: Value| {
        let mut body = serde_json::json!({ "objective": "say hi" });
        body.as_object_mut().unwrap().extend(extra.as_object().unwrap().clone());
        http.post(format!("{base}/api/objectives")).json(&body).send().await.unwrap()
    };
    // Tools the server has, at least one, and the terminal if files come along.
    assert_eq!(start(serde_json::json!({ "tools": [] })).await.status(), 400);
    assert_eq!(start(serde_json::json!({ "tools": ["payment.execute"] })).await.status(), 400);
    assert_eq!(start(serde_json::json!({ "tools": ["web.fetch"], "attachments": [{ "name": "a", "content": "" }] })).await.status(), 400);

    let started: Value = start(serde_json::json!({ "tools": ["tool.shell_exec"] })).await.json().await.unwrap();
    let events = wait_for_terminal_event(&state, started["id"].as_str().unwrap()).await;
    assert_eq!(kinds(&events).last(), Some(&"objective.completed"), "{:?}", events.last());
    // Every grant in the objective covers the terminal and nothing else.
    for agent in of_kind(&events, "agent.spawned") {
        assert_eq!((&agent["capabilities"], agent["scopes"].as_array().unwrap().len()), (&serde_json::json!(["tool.shell_exec"]), 1), "{agent}");
    }
    // The web reader was asked for and never reached: no decision, no fetch.
    let ran: Vec<&str> = of_kind(&events, "tool.executed").iter().map(|e| e["command"].as_str().unwrap()).collect();
    assert_eq!(ran, ["echo hi"]);
    assert!(of_kind(&events, "policy.decision").iter().all(|d| d["action"] == "tool.shell_exec"));
    assert!(of_kind(&events, "agent.task_verified")[0].to_string().contains("hi"));
}

#[tokio::test]
async fn files_are_handed_to_agents_and_their_work_can_be_downloaded() {
    use base64::Engine as _;
    let b64 = |bytes: &[u8]| base64::engine::general_purpose::STANDARD.encode(bytes);
    let state = build_app(open_db(":memory:").unwrap(), scripted(&["total"], "cat attachments/data.csv > copy.html", 0)).await.unwrap();
    if !matches!(state.sandbox, mycel_server::tool::Sandbox::Bubblewrap) {
        eprintln!("skipped: no sandbox on this machine");
        return;
    }
    let base = serve(mycel_server::routes::router(state.clone())).await;
    let http = reqwest::Client::new();
    let start = async |files: Value| http.post(format!("{base}/api/objectives")).json(&serde_json::json!({ "objective": "total", "attachments": files })).send().await.unwrap();
    let file = |name: &str, content: &str| serde_json::json!({ "name": name, "content": content });

    // Only plain file names, real base64, and no more than five.
    for bad in [file("../x", ""), file(".env", ""), file("a/b.csv", ""), file("ok.csv", "not base64!")] {
        assert_eq!(start(serde_json::json!([bad])).await.status(), 400, "{bad}");
    }
    assert_eq!(start(serde_json::json!([file("a", ""), file("a", "")])).await.status(), 400);
    assert_eq!(start(Value::Array((0..6).map(|i| file(&format!("f{i}"), "")).collect())).await.status(), 400);

    let page = b"<script>alert(1)</script>";
    let started: Value = start(serde_json::json!([file("data.csv", &b64(page))])).await.json().await.unwrap();
    let events = wait_for_terminal_event(&state, started["id"].as_str().unwrap()).await;
    assert_eq!(kinds(&events).last(), Some(&"objective.completed"), "{:?}", events.last());
    assert_eq!(of_kind(&events, "files.attached")[0]["files"], serde_json::json!(["data.csv"]));
    assert!(of_kind(&events, "tool.executed")[0]["ok"] == true);

    // What the agent made of it comes back out, always as a download:
    // the agent chose that file's name and content.
    let files: Value = http.get(format!("{base}/api/agents/worker-1/files")).send().await.unwrap().json().await.unwrap();
    assert_eq!(files.as_array().unwrap().iter().map(|f| f["path"].as_str().unwrap()).collect::<Vec<_>>(), ["attachments/data.csv", "copy.html"]);
    let download = http.get(format!("{base}/api/agents/worker-1/files/copy.html")).send().await.unwrap();
    let header = |name: &str| download.headers().get(name).unwrap().to_str().unwrap().to_string();
    assert_eq!((header("content-type"), header("content-disposition"), header("x-content-type-options")), ("application/octet-stream".into(), "attachment".into(), "nosniff".into()));
    assert_eq!(download.bytes().await.unwrap().as_ref(), page);

    // Nothing outside that agent's directory, by any spelling.
    std::os::unix::fs::symlink("/etc/hostname", state.shell.root.join("worker-1/link")).unwrap();
    for path in ["worker-1/files/link", "worker-1/files/..%2Fcoordinator-1%2Fx", "worker-1/files/%2Fetc%2Fhostname", "..%2Fx/files", "nobody/files/x"] {
        assert_eq!(http.get(format!("{base}/api/agents/{path}")).send().await.unwrap().status(), 404, "{path}");
    }
    let none: Value = http.get(format!("{base}/api/agents/worker-9/files")).send().await.unwrap().json().await.unwrap();
    assert_eq!(none, serde_json::json!([]));
}

#[tokio::test]
async fn agents_call_the_tools_of_a_service_the_operator_connected() {
    // The service: another Mycel, whose MCP endpoint sits behind its own token.
    const TOKEN: &str = "service-token-0123456789abcdef";
    let remote = build_app(open_db(":memory:").unwrap(), Arc::new(EchoProvider)).await.unwrap();
    let service = serve(mycel_server::auth::protect(mycel_server::routes::router(remote.clone()), Some(TOKEN.into()))).await;

    let plan = "use other.mycel_run_objective | {\"objective\": \"count files\", \"dry_run\": true}; use other.no_such_tool; use other.mycel_objective_status | [1]; use nobody.x | {}";
    let tokens = mycel_server::integrations::Tokens::parse([("OTHER".to_string(), TOKEN.to_string())]);
    let settings = mycel_server::Settings { integration_tokens: tokens, ..Default::default() };
    let state = mycel_server::build_with(open_db(":memory:").unwrap(), scripted(&["hand it over"], plan, 0), settings).await.unwrap();
    let base = serve(mycel_server::routes::router(state.clone())).await;
    let http = reqwest::Client::new();
    let connect = async |body: Value| http.post(format!("{base}/api/integrations")).json(&body).send().await.unwrap();

    // Only an address that keeps the token private, and only a service that answers.
    assert_eq!(connect(serde_json::json!({ "name": "other", "url": "http://mcp.example.com/mcp" })).await.status(), 422);
    assert_eq!(connect(serde_json::json!({ "name": "Not A Name", "url": format!("{service}/mcp") })).await.status(), 422);
    let no_token = connect(serde_json::json!({ "name": "stranger", "url": format!("{service}/mcp") })).await;
    assert!(no_token.status() == 422 && no_token.text().await.unwrap().contains("401"));
    let listed: Value = http.get(format!("{base}/api/integrations")).send().await.unwrap().json().await.unwrap();
    assert_eq!(listed, serde_json::json!([]), "a service that did not answer is not saved");

    let connected = connect(serde_json::json!({ "name": "other", "url": format!("{service}/mcp") })).await;
    assert_eq!(connected.status(), 200);
    let connected: Value = connected.json().await.unwrap();
    assert_eq!(connected["has_token"], true);
    let run = connected["tools"].as_array().unwrap().iter().find(|t| t["name"] == "mycel_run_objective").unwrap();
    assert_eq!(run["arguments"], serde_json::json!(["dry_run", "objective*", "require_approval"]));
    assert!(!connected.to_string().contains(TOKEN));

    // Policy holds each call back for a person, who sees the exact call.
    let ws = mycel_server::orchestrate::submit(&state, "hand it over".into(), false, false, false).await.unwrap();
    let request = pending_approval(&http, &base).await;
    assert_eq!((&request["action"], &request["resource"]), (&"integration.call".into(), &"service://other/mycel_run_objective".into()));
    assert!(request["command"].as_str().unwrap().starts_with("use other.mycel_run_objective | {"));
    approve(&http, &base, &request).await;
    for _ in 0..3 {
        let next = pending_approval(&http, &base).await;
        approve(&http, &base, &next).await;
    }
    let events = wait_for_terminal_event(&state, &ws).await;
    assert_eq!(kinds(&events).last(), Some(&"objective.completed"), "{:?}", events.last());
    let ran = of_kind(&events, "tool.executed");
    let outputs: Vec<(&str, bool)> = ran.iter().map(|e| (e["output"].as_str().unwrap(), e["ok"].as_bool().unwrap())).collect();
    assert!(outputs[0].1 && outputs[0].0.contains("\"status\":\"running\""), "{outputs:?}");
    assert!(!outputs[1].1 && outputs[1].0.contains("has no tool named no_such_tool"), "{outputs:?}");
    assert!(!outputs[2].1 && outputs[2].0.contains("one JSON object"), "{outputs:?}");
    assert!(!outputs[3].1 && outputs[3].0.contains("no service named nobody"), "{outputs:?}");
    // The other Mycel really was handed the objective.
    let handed: i64 = remote.db.run(|c| c.query_row("SELECT COUNT(*) FROM workspaces WHERE objective = 'count files'", [], |r| r.get(0))).await.unwrap();
    assert_eq!(handed, 1);
    // The token is in no event and no audit record.
    let audit = state.audit.read_all().unwrap();
    assert!(!format!("{events:?}{audit:?}").contains(TOKEN));
    assert!(audit.iter().any(|r| r.record.action.as_deref() == Some("integration.connect")));

    // It is still connected after a restart would reload it, and gone at once when removed.
    assert_eq!(state.integrations.list().len(), 1);
    assert_eq!(http.delete(format!("{base}/api/integrations/other")).send().await.unwrap().status(), 204);
    assert_eq!(http.delete(format!("{base}/api/integrations/other")).send().await.unwrap().status(), 404);
    assert!(state.tool("integration.call").unwrap().call("worker-1", "other.mycel_stop | {}").await.unwrap_err().to_string().contains("no service named other"));
}

/// The events of one objective so far, by kind.
async fn so_far(http: &reqwest::Client, base: &str, ws: &str, kind: &str) -> usize {
    let events: Value = http.get(format!("{base}/api/events")).send().await.unwrap().json().await.unwrap();
    events.as_array().unwrap().iter().filter(|e| e["workspace_id"] == ws && e["kind"] == kind).count()
}

#[tokio::test]
async fn a_held_objective_waits_between_steps_until_it_is_let_go() {
    let state = build_app(open_db(":memory:").unwrap(), scripted(&["hand it over"], "echo one; echo two", 0)).await.unwrap();
    let base = serve(mycel_server::routes::router(state.clone())).await;
    let http = reqwest::Client::new();
    let hold = async |id: &str, paused: bool| http.post(format!("{base}/api/objectives/{id}/pause")).json(&serde_json::json!({ "paused": paused })).send().await.unwrap().status().as_u16();
    let listed = async |id: &str| http.get(format!("{base}/api/objectives/{id}")).send().await.unwrap().json::<Value>().await.unwrap();

    // Held while its first call waits on a person: that step still finishes, the next does not start.
    let ws = mycel_server::orchestrate::submit(&state, "hand it over".into(), false, true, false).await.unwrap();
    let first = pending_approval(&http, &base).await;
    assert_eq!((hold(&ws, true).await, hold(&ws, true).await), (204, 204));
    approve(&http, &base, &first).await;
    for _ in 0..300 {
        if so_far(&http, &base, &ws, "tool.executed").await == 1 {
            break;
        }
        tokio::time::sleep(Duration::from_millis(10)).await;
    }
    tokio::time::sleep(Duration::from_millis(500)).await;
    assert_eq!(so_far(&http, &base, &ws, "tool.executed").await, 1);
    assert_eq!(so_far(&http, &base, &ws, "approval.requested").await, 1, "the second call was not even planned");
    let row = listed(&ws).await;
    assert_eq!((&row["status"], &row["paused"]), (&"running".into(), &true.into()));

    // Let go, it carries on from where it stood.
    assert_eq!(hold(&ws, false).await, 204);
    let second = pending_approval(&http, &base).await;
    assert_eq!(second["command"], "echo two");
    approve(&http, &base, &second).await;
    let events = wait_for_terminal_event(&state, &ws).await;
    assert_eq!(kinds(&events).last(), Some(&"objective.completed"));
    assert_eq!((of_kind(&events, "operator.paused").len(), of_kind(&events, "operator.resumed").len()), (1, 1), "holding twice is recorded once");
    assert_eq!(listed(&ws).await["paused"], false);
    assert_eq!((hold(&ws, true).await, hold("nope", true).await), (404, 404));

    // A held objective can still be stopped.
    let ws = mycel_server::orchestrate::submit(&state, "hand it over".into(), false, true, false).await.unwrap();
    pending_approval(&http, &base).await;
    assert_eq!(hold(&ws, true).await, 204);
    assert_eq!(http.post(format!("{base}/api/objectives/{ws}/cancel")).send().await.unwrap().status(), 204);
    let events = wait_for_terminal_event(&state, &ws).await;
    assert_eq!(kinds(&events).last(), Some(&"objective.failed"));
}

#[tokio::test]
async fn agents_call_an_api_described_by_an_openapi_document() {
    use axum::extract::{Path, Query};
    use axum::http::{HeaderMap, StatusCode};
    use axum::routing::get;
    const TOKEN: &str = "shop-token-0123456789abcdef";
    let signed = |headers: &HeaderMap| headers.get("authorization").and_then(|v| v.to_str().ok()) == Some(&format!("Bearer {TOKEN}"));
    let spec = |server: &'static str| {
        move || async move {
            axum::Json(serde_json::json!({
                "openapi": "3.0.0",
                "servers": [{ "url": server }],
                "paths": {
                    "/items/{id}": { "get": { "operationId": "getItem", "summary": "One item", "parameters": [
                        { "name": "id", "in": "path", "required": true }, { "name": "verbose", "in": "query" } ] } },
                    "/items": { "post": { "operationId": "addItem", "requestBody": { "required": true } } }
                }
            }))
        }
    };
    let api = axum::Router::new()
        .route("/openapi.json", get(spec("/api")))
        .route("/elsewhere.json", get(spec("https://elsewhere.example/api")))
        .route("/empty.json", get(|| async { axum::Json(serde_json::json!({ "openapi": "3.0.0" })) }))
        .route(
            "/api/items/{id}",
            get(move |Path(id): Path<String>, Query(q): Query<std::collections::HashMap<String, String>>, headers: HeaderMap| async move {
                match signed(&headers) {
                    true => Ok(axum::Json(serde_json::json!({ "id": id, "verbose": q.get("verbose") }))),
                    false => Err(StatusCode::UNAUTHORIZED),
                }
            }),
        )
        .route("/api/items", axum::routing::post(|axum::Json(body): axum::Json<Value>| async move { (StatusCode::CREATED, axum::Json(serde_json::json!({ "added": body }))) }));
    let api = serve(api).await;

    let plan = "use shop.getItem | {\"id\": \"a b/c\", \"verbose\": true}; use shop.addItem | {\"body\": {\"name\": \"lamp\"}}; use shop.getItem | {}";
    let tokens = mycel_server::integrations::Tokens::parse([("SHOP".to_string(), TOKEN.to_string())]);
    let settings = mycel_server::Settings { integration_tokens: tokens, ..Default::default() };
    let state = mycel_server::build_with(open_db(":memory:").unwrap(), scripted(&["hand it over"], plan, 0), settings).await.unwrap();
    let base = serve(mycel_server::routes::router(state.clone())).await;
    let http = reqwest::Client::new();
    let connect = async |name: &str, doc: &str| http.post(format!("{base}/api/integrations")).json(&serde_json::json!({ "name": name, "kind": "openapi", "url": format!("{api}/{doc}") })).send().await.unwrap();

    // A document may not send requests somewhere else, and has to describe something.
    let elsewhere = connect("shop", "elsewhere.json").await;
    assert!(elsewhere.status() == 422 && elsewhere.text().await.unwrap().contains("not where it was read from"));
    assert_eq!(connect("shop", "empty.json").await.status(), 422);
    assert_eq!(connect("shop", "missing.json").await.status(), 422);
    let connected: Value = connect("shop", "openapi.json").await.json().await.unwrap();
    assert_eq!((&connected["kind"], &connected["base"]), (&"openapi".into(), &format!("{api}/api").into()));
    let get_item = connected["tools"].as_array().unwrap().iter().find(|t| t["name"] == "getItem").unwrap();
    assert_eq!(get_item["arguments"], serde_json::json!(["id*", "verbose"]));

    let ws = mycel_server::orchestrate::submit(&state, "hand it over".into(), false, false, false).await.unwrap();
    for n in 0..3 {
        let request = pending_approval(&http, &base).await;
        if n == 0 {
            assert_eq!((&request["action"], &request["resource"]), (&"integration.call".into(), &"service://shop/getItem".into()));
        }
        approve(&http, &base, &request).await;
        while so_far(&http, &base, &ws, "tool.executed").await <= n {
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
    }
    let events = wait_for_terminal_event(&state, &ws).await;
    let ran = of_kind(&events, "tool.executed");
    let outputs: Vec<(&str, bool)> = ran.iter().map(|e| (e["output"].as_str().unwrap(), e["ok"].as_bool().unwrap())).collect();
    // The token went along, the path value stayed one segment, and the query was sent.
    assert!(outputs[0].1 && outputs[0].0.contains("\"id\":\"a b/c\"") && outputs[0].0.contains("\"verbose\":\"true\""), "{outputs:?}");
    assert!(outputs[1].1 && outputs[1].0.contains("\"added\":{\"name\":\"lamp\"}"), "{outputs:?}");
    assert!(!outputs[2].1 && outputs[2].0.contains("the argument id is required"), "{outputs:?}");
    assert!(!format!("{events:?}").contains(TOKEN));

    // What was connected is read back from the database as it was.
    let again = mycel_server::integrations::Integrations::open(state.db.clone(), Default::default(), state.integrations.sign_ins.clone(), state.federation.clone()).await.unwrap().list();
    assert_eq!((again.len(), again[0].kind, again[0].base.clone()), (1, mycel_server::integrations::Kind::Openapi, Some(format!("{api}/api"))));
    assert!(again[0].tools.iter().all(|t| t.http.is_some()));
}

#[tokio::test]
async fn a_fix_can_wait_for_a_person_before_it_is_kept() {
    let settings = mycel_server::Settings { review_fixes: true, ..Default::default() };
    let state = mycel_server::build_with(open_db(":memory:").unwrap(), Arc::new(EchoProvider), settings).await.unwrap();
    let base = serve(mycel_server::routes::router(state.clone())).await;
    let http = reqwest::Client::new();
    let skills = async || http.get(format!("{base}/api/skills")).send().await.unwrap().json::<Value>().await.unwrap().as_array().unwrap().len();

    // Turned down: the work is delivered all the same, and nothing is learned.
    let ws = mycel_server::orchestrate::submit(&state, "list files".into(), true, false, false).await.unwrap();
    let request = pending_approval(&http, &base).await;
    assert_eq!((&request["action"], &request["resource"]), (&"skill.promote".into(), &"skill://reroute_tool_shell_exec".into()));
    assert!(request["command"].as_str().unwrap().contains("executor-backup"));
    assert_eq!(so_far(&http, &base, &ws, "result.delivered").await, 1, "the result does not wait for the fix");
    let id = request["id"].as_str().unwrap();
    assert_eq!(http.post(format!("{base}/api/approvals/{id}/decide")).json(&serde_json::json!({ "approved": false })).send().await.unwrap().status(), 204);
    let events = wait_for_terminal_event(&state, &ws).await;
    let k = kinds(&events);
    assert_eq!(k.last(), Some(&"objective.completed"), "{k:?}");
    assert!(k.contains(&"learning.skill_declined") && !k.contains(&"learning.skill_promoted"), "{k:?}");
    assert_eq!(skills().await, 0);

    // Agreed to: the fix is kept, and the next run uses it without asking again.
    let ws = mycel_server::orchestrate::submit(&state, "list files".into(), true, false, false).await.unwrap();
    let request = pending_approval(&http, &base).await;
    approve(&http, &base, &request).await;
    let events = wait_for_terminal_event(&state, &ws).await;
    assert!(kinds(&events).contains(&"learning.skill_promoted"));
    assert_eq!(skills().await, 1);
    let ws = mycel_server::orchestrate::submit(&state, "list files".into(), true, false, false).await.unwrap();
    let events = wait_for_terminal_event(&state, &ws).await;
    let k = kinds(&events);
    assert!(k.contains(&"healing.skill_applied") && !k.contains(&"approval.requested"), "{k:?}");
}

#[tokio::test]
async fn two_organizations_hand_each_other_work_under_grants_made_out_to_each_other() {
    use axum::body::Bytes;
    use axum::http::{HeaderMap, StatusCode};
    use mycel_server::federation::{Federation, GRANTS_HEADER, ORG_HEADER, PROOF_HEADER};
    const TOKEN: &str = "our-own-token-0123456789abcdef";

    // The other organization: its own domain and key, and an endpoint that
    // admits only calls carrying a grant we signed for it.
    let partner = Federation::open(open_db(":memory:").unwrap(), "partner.example", mycel_grant::KeyPair::generate()).await.unwrap();
    let theirs = {
        let partner = partner.clone();
        axum::Router::new().route(
            "/federation/mcp",
            axum::routing::post(move |headers: HeaderMap, raw: Bytes| {
                let partner = partner.clone();
                async move {
                    let header = |name: &str| headers.get(name).and_then(|v| v.to_str().ok());
                    let msg: Value = serde_json::from_slice(&raw).unwrap();
                    let action = if msg["method"] == "tools/call" { "objective.run" } else { "objective.read" };
                    if let Err(why) = partner.admit(header(ORG_HEADER), header(GRANTS_HEADER), header(PROOF_HEADER), &raw, action) {
                        return (StatusCode::FORBIDDEN, why).into_response();
                    }
                    let result = match msg["method"].as_str().unwrap() {
                        "tools/list" => serde_json::json!({ "tools": [{ "name": "quote", "description": "A price", "inputSchema": { "type": "object", "properties": { "item": {} }, "required": ["item"] } }] }),
                        "tools/call" => serde_json::json!({ "content": [{ "type": "text", "text": format!("12 for {}", msg["params"]["arguments"]["item"]) }] }),
                        _ => serde_json::json!({}),
                    };
                    match msg.get("id") {
                        Some(id) => axum::Json(serde_json::json!({ "jsonrpc": "2.0", "id": id, "result": result })).into_response(),
                        None => StatusCode::ACCEPTED.into_response(),
                    }
                }
            }),
        )
    };
    use axum::response::IntoResponse;
    let their_url = format!("{}/federation/mcp", serve(theirs).await);

    // Our server, with its API behind a token and the partner endpoint beside it.
    let state = build_app(open_db(":memory:").unwrap(), scripted(&["hand it over"], "use partner-example.quote | {\"item\": \"lamp\"}", 0)).await.unwrap();
    let app = mycel_server::auth::protect(mycel_server::routes::router(state.clone()), Some(TOKEN.into())).merge(mycel_server::routes::federation(state.clone()));
    let base = serve(app).await;
    let http = reqwest::Client::new();
    let ours = async |method: reqwest::Method, path: &str, body: Value| http.request(method, format!("{base}{path}")).bearer_auth(TOKEN).json(&body).send().await.unwrap();
    let me: Value = ours(reqwest::Method::GET, "/api/federation", Value::Null).await.json().await.unwrap();
    assert_eq!((&me["organization"], &me["endpoint"]), (&"mycel.workspace".into(), &"/federation/mcp".into()));

    // What the partner sends us: a JSON-RPC message with a grant for exactly those bytes.
    let from_them = async |who: &Federation, message: Value| {
        let body = message.to_string();
        let mut request = http.post(format!("{base}/federation/mcp")).header("content-type", "application/json");
        for (name, value) in who.warrant("mycel.workspace", body.as_bytes()).unwrap() {
            request = request.header(name, value);
        }
        request.body(body).send().await.unwrap()
    };
    let tool = |name: &str, arguments: Value| serde_json::json!({ "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": { "name": name, "arguments": arguments } });
    let text = async |res: reqwest::Response| serde_json::from_str::<Value>(res.json::<Value>().await.unwrap()["result"]["content"][0]["text"].as_str().unwrap()).unwrap_or_default();
    partner.add("mycel.workspace", &me["public_key"].to_string(), Some(&format!("{base}/federation/mcp"))).await.unwrap();

    // Before we register them, their grant is worth nothing here, and neither is no grant at all.
    let run = tool("mycel_run_objective", serde_json::json!({ "objective": "count files", "require_approval": false }));
    assert_eq!(from_them(&partner, run.clone()).await.status(), 403);
    assert_eq!(http.post(format!("{base}/federation/mcp")).json(&run).send().await.unwrap().status(), 403);
    assert_eq!(http.post(format!("{base}/mcp")).json(&run).send().await.unwrap().status(), 401, "the operator's own endpoint still wants the token");

    // Registering needs their real key, their own domain, and an address that keeps a grant private.
    let add = async |body: Value| ours(reqwest::Method::POST, "/api/federation/partners", body).await.status().as_u16();
    assert_eq!(add(serde_json::json!({ "domain": "mycel.workspace", "public_key": partner.public_key() })).await, 422);
    assert_eq!(add(serde_json::json!({ "domain": "partner.example", "public_key": "not a key" })).await, 422);
    assert_eq!(add(serde_json::json!({ "domain": "partner.example", "public_key": partner.public_key(), "url": "http://partner.example/federation/mcp" })).await, 422);
    assert_eq!(add(serde_json::json!({ "domain": "partner.example", "public_key": partner.public_key(), "url": their_url })).await, 200);

    // Now they can hand us work. It is filed apart, and waits for our operator whatever they asked for.
    let mine = mycel_server::orchestrate::submit(&state, "our own business".into(), false, false, true).await.unwrap();
    wait_for_terminal_event(&state, &mine).await;
    let started = text(from_them(&partner, run.clone()).await).await;
    let id = started["id"].as_str().expect("an objective id").to_string();
    let waiting = pending_approval(&http_with(TOKEN), &base).await;
    assert_eq!(waiting["workspace_id"], id);
    let listed: Value = ours(reqwest::Method::GET, &format!("/api/objectives/{id}"), Value::Null).await.json().await.unwrap();
    assert_eq!(listed["project"], "partner:partner.example");
    // They see what they started and nothing of ours, and cannot stop this server.
    let theirs_only = text(from_them(&partner, tool("mycel_list_objectives", serde_json::json!({}))).await).await;
    assert_eq!(theirs_only.as_array().unwrap().iter().map(|o| o["id"].as_str().unwrap()).collect::<Vec<_>>(), [id.as_str()]);
    let peek = from_them(&partner, tool("mycel_objective_status", serde_json::json!({ "id": mine }))).await.json::<Value>().await.unwrap();
    assert_eq!(peek["result"]["isError"], true);
    let stop = from_them(&partner, tool("mycel_stop", serde_json::json!({}))).await.json::<Value>().await.unwrap();
    assert!(stop["result"]["isError"] == true && !state.is_stopped());
    let offered = from_them(&partner, serde_json::json!({ "jsonrpc": "2.0", "id": 2, "method": "tools/list" })).await.json::<Value>().await.unwrap();
    assert!(!offered.to_string().contains("mycel_stop") && !offered.to_string().contains("require_approval"));
    // No one of ours can file under a partner's name.
    let own = ours(reqwest::Method::POST, "/api/objectives", serde_json::json!({ "objective": "x", "project": "partner:partner.example" })).await;
    assert_eq!(own.status(), 400);
    assert_eq!(ours(reqwest::Method::POST, &format!("/api/objectives/{id}/cancel"), Value::Null).await.status(), 204);
    wait_for_terminal_event(&state, &id).await;

    // The other way: our agent calls their tool. The call reaches them only with our grant.
    let connected = ours(reqwest::Method::POST, "/api/integrations", serde_json::json!({ "name": "partner-example", "url": their_url })).await;
    assert_eq!(connected.status(), 200, "{}", connected.text().await.unwrap());
    let ws = mycel_server::orchestrate::submit(&state, "hand it over".into(), false, false, false).await.unwrap();
    let request = pending_approval(&http_with(TOKEN), &base).await;
    assert_eq!(request["resource"], "service://partner-example/quote");
    approve(&http_with(TOKEN), &base, &request).await;
    let events = wait_for_terminal_event(&state, &ws).await;
    let ran = of_kind(&events, "tool.executed");
    assert!(ran[0]["ok"] == true && ran[0]["output"] == "12 for \"lamp\"", "{ran:?}");

    // Every call from outside is in the audit log, let through or not.
    let audit = state.audit.read_all().unwrap();
    let decisions: Vec<_> = audit.iter().filter(|r| r.record.event_type == "federation.decision").collect();
    assert!(decisions.iter().any(|r| r.record.decision == Some(mycel_core::Outcome::Deny)) && decisions.iter().any(|r| r.record.decision == Some(mycel_core::Outcome::Allow)));
    assert!(decisions.iter().all(|r| r.record.organization.as_deref().is_none_or(|org| org == "partner.example")));

    // The partnership ends on our word, at once.
    assert_eq!(ours(reqwest::Method::DELETE, "/api/federation/partners/partner.example", Value::Null).await.status(), 204);
    assert_eq!(from_them(&partner, run).await.status(), 403);
}

/// A client that signs in with `token` on every request.
fn http_with(token: &str) -> reqwest::Client {
    let mut headers = reqwest::header::HeaderMap::new();
    headers.insert("authorization", format!("Bearer {token}").parse().unwrap());
    reqwest::Client::builder().default_headers(headers).build().unwrap()
}

#[tokio::test]
async fn outside_mail_arrives_through_the_providers_signed_webhook() {
    use axum::extract::Path;
    use axum::http::{HeaderMap, StatusCode};
    use axum::response::IntoResponse;
    use base64::Engine;
    const TOKEN: &str = "our-own-token-0123456789abcdef";
    const KEY: &[u8] = b"0123456789abcdef0123456789abcdef";

    // Stands in for the mail provider: the webhook has no body, so the server asks here for it.
    let provider = axum::Router::new().route(
        "/emails/receiving/{id}",
        axum::routing::get(|Path(id): Path<String>, headers: HeaderMap| async move {
            if headers.get("authorization").and_then(|v| v.to_str().ok()) != Some("Bearer re_test") {
                return StatusCode::UNAUTHORIZED.into_response();
            }
            match id.as_str() {
                "aaaa-1" => axum::Json(serde_json::json!({ "id": id, "text": null, "html": "<p>Can we move to <b>Thursday</b>?</p>" })).into_response(),
                "bbbb-2" => axum::Json(serde_json::json!({ "id": id, "text": "Plain words." })).into_response(),
                _ => StatusCode::NOT_FOUND.into_response(),
            }
        }),
    );
    let secret = format!("whsec_{}", base64::engine::general_purpose::STANDARD.encode(KEY));
    let mail = mycel_server::mail::MailConfig { domain: "agents.test".into(), api: Some((serve(provider).await, "re_test".into())), webhook_secret: Some(secret) };
    let settings = mycel_server::Settings { mail: Some(mail), ..Default::default() };
    let state = mycel_server::build_with(open_db(":memory:").unwrap(), scripted(&["check mail"], "inbox", 0), settings).await.unwrap();
    let app = mycel_server::auth::protect(mycel_server::routes::router(state.clone()), Some(TOKEN.into())).merge(mycel_server::routes::federation(state.clone()));
    let base = serve(app).await;
    let http = reqwest::Client::new();
    let read_inbox = async || {
        let ws = mycel_server::orchestrate::submit(&state, "check mail".into(), false, false, false).await.unwrap();
        let events = wait_for_terminal_event(&state, &ws).await;
        of_kind(&events, "tool.executed")[0]["output"].as_str().unwrap().to_string()
    };
    // Its first objective makes worker-1, and so its address.
    read_inbox().await;

    let now = || chrono::Utc::now().timestamp();
    let received = |email_id: &str, kind: &str| {
        serde_json::json!({ "type": kind, "created_at": "2026-02-22T23:41:12.126Z", "data": {
            "email_id": email_id, "from": "Dana Lee <dana@example.com>", "subject": "Tuesday",
            "to": ["Worker-1@agents.test", "someone@elsewhere.test"], "cc": [], "bcc": [], "received_for": ["worker-1@agents.test"], "attachments": []
        } })
        .to_string()
    };
    // Sent as the provider sends it: no access token, a signature over id, time and body.
    let post = async |id: &str, at: i64, signature: Option<String>, body: &str| {
        let mut request = http.post(format!("{base}/hooks/resend")).header("svix-id", id).header("svix-timestamp", at.to_string()).body(body.to_string());
        if let Some(signature) = signature {
            request = request.header("svix-signature", signature);
        }
        let res = request.send().await.unwrap();
        (res.status().as_u16(), res.json::<Value>().await.unwrap_or_default()["delivered"].as_u64())
    };
    let sign = |key: &[u8], id: &str, at: i64, body: &str| Some(format!("v1,{}", mycel_server::mail::webhook_signature(key, id, &at.to_string(), body.as_bytes())));

    let body = received("aaaa-1", "email.received");
    // Unsigned, signed with another key, signed for other words, or signed ten minutes ago: refused.
    assert_eq!(post("msg_1", now(), None, &body).await.0, 401);
    assert_eq!(post("msg_1", now(), sign(b"somebody else's key, not ours...", "msg_1", now(), &body), &body).await.0, 401);
    let at = now();
    assert_eq!(post("msg_1", at, sign(KEY, "msg_1", at, &body), &received("bbbb-2", "email.received")).await.0, 401);
    assert_eq!(post("msg_1", at - 600, sign(KEY, "msg_1", at - 600, &body), &body).await.0, 401);
    assert!(!read_inbox().await.contains("Thursday"), "nothing refused was filed");

    // Signed by the provider, it reaches the agent it names once, with its body fetched and made text.
    let rotated = format!("v1,AAAA {}", sign(KEY, "msg_1", at, &body).unwrap());
    assert_eq!(post("msg_1", at, Some(rotated.clone()), &body).await, (200, Some(1)));
    assert_eq!(post("msg_1", at, Some(rotated), &body).await, (200, Some(0)), "a second copy is dropped");
    // Other events are taken and ignored, and an id that is not one goes nowhere.
    let other = received("bbbb-2", "email.delivered");
    assert_eq!(post("msg_2", at, sign(KEY, "msg_2", at, &other), &other).await, (200, Some(0)));
    let odd = received("../../emails", "email.received");
    assert_eq!(post("msg_3", at, sign(KEY, "msg_3", at, &odd), &odd).await.0, 400);
    let gone = received("cccc-3", "email.received");
    assert_eq!(post("msg_4", at, sign(KEY, "msg_4", at, &gone), &gone).await.0, 502, "the provider retries what could not be fetched");

    let inbox = read_inbox().await;
    assert!(inbox.contains("dana@example.com") && inbox.contains("Tuesday") && inbox.contains("Can we move to") && inbox.contains("Thursday"), "{inbox}");
    assert_eq!(inbox.matches("Tuesday").count(), 1, "{inbox}");
    assert!(!inbox.contains("<p>"), "{inbox}");

    // The operator's own way in still wants the token, and a server with no secret has no such door.
    assert_eq!(http.post(format!("{base}/api/mail/inbound")).json(&serde_json::json!({ "from": "a@b.example", "to": "worker-1@agents.test" })).send().await.unwrap().status(), 401);
    let plain = mycel_server::build_with(open_db(":memory:").unwrap(), scripted(&["check mail"], "inbox", 0), mail_config(None)).await.unwrap();
    let closed = serve(mycel_server::routes::federation(plain)).await;
    let at = now();
    let res = http.post(format!("{closed}/hooks/resend")).header("svix-id", "msg_1").header("svix-timestamp", at.to_string()).header("svix-signature", sign(KEY, "msg_1", at, &body).unwrap()).body(body).send().await.unwrap();
    assert_eq!(res.status(), 404);
}

#[tokio::test]
async fn a_large_api_is_connected_with_the_tools_the_operator_names_and_the_address_they_give() {
    // The document is hosted on one server and the API runs on another.
    let api = axum::Router::new()
        .route("/v1/issues", axum::routing::get(|| async { axum::Json(serde_json::json!([{ "title": "Lamp flickers" }])) }))
        .route("/v1/users", axum::routing::get(|| async { axum::Json(serde_json::json!([])) }));
    let api = serve(api).await;
    let spec = serde_json::json!({
        "openapi": "3.0.0",
        "servers": [{ "url": format!("{api}/v1") }],
        "paths": {
            "/issues": { "get": { "operationId": "issues_list", "summary": "List issues" }, "post": { "operationId": "issues_create" } },
            "/users": { "get": { "operationId": "users_list" } }
        }
    });
    let docs = serve(axum::Router::new().route("/openapi.json", axum::routing::get(move || { let spec = spec.clone(); async move { axum::Json(spec) } }))).await;
    let state = build_app(open_db(":memory:").unwrap(), scripted(&["x"], "true", 0)).await.unwrap();
    let base = serve(mycel_server::routes::router(state.clone())).await;
    let http = reqwest::Client::new();
    let connect = async |body: Value| {
        let res = http.post(format!("{base}/api/integrations")).json(&body).send().await.unwrap();
        (res.status().as_u16(), res.text().await.unwrap())
    };
    let document = format!("{docs}/openapi.json");

    // On the document's word alone, requests would go to another host: refused, and it says what to do.
    let (status, why) = connect(serde_json::json!({ "name": "tracker", "url": document, "kind": "openapi" })).await;
    assert!(status == 422 && why.contains("give it when you connect"), "{why}");
    // The address the operator gives keeps a token as private as any other.
    let (status, _) = connect(serde_json::json!({ "name": "tracker", "url": document, "kind": "openapi", "base": "http://api.example.com/v1" })).await;
    assert_eq!(status, 422);
    let (status, _) = connect(serde_json::json!({ "name": "tracker", "url": document, "kind": "openapi", "base": format!("{api}/v1"), "tools": ["payments*"] })).await;
    assert_eq!(status, 422, "none of its tools has that name");

    let (status, saved) = connect(serde_json::json!({ "name": "tracker", "url": document, "kind": "openapi", "base": format!("{api}/v1"), "tools": ["issues*", " "] })).await;
    assert_eq!(status, 200, "{saved}");
    let saved: Value = serde_json::from_str(&saved).unwrap();
    assert_eq!(saved["tools"].as_array().unwrap().iter().map(|t| t["name"].as_str().unwrap()).collect::<Vec<_>>(), ["issues_list", "issues_create"]);
    assert_eq!((&saved["only"], saved["base"].as_str().unwrap()), (&serde_json::json!(["issues*"]), format!("{api}/v1").as_str()));
    assert!(state.integrations.call("tracker", "issues_list", serde_json::json!({})).await.unwrap().contains("Lamp flickers"));
    assert!(state.integrations.call("tracker", "users_list", serde_json::json!({})).await.unwrap_err().to_string().contains("no tool named users_list"));

    // What was chosen is remembered across a restart.
    let again = mycel_server::integrations::Integrations::open(state.db.clone(), Default::default(), state.integrations.sign_ins.clone(), state.federation.clone()).await.unwrap();
    assert_eq!(again.list()[0].only, ["issues*"]);
}

#[tokio::test]
async fn the_audit_chain_is_checked_as_it_grows_without_reading_it_all_again() {
    let state = build_app(open_db(":memory:").unwrap(), scripted(&["x"], "true", 0)).await.unwrap();
    assert_eq!(state.audit_status(), (0, true));
    let record = |action: &str| mycel_audit::AuditRecord { action: Some(action.into()), ..mycel_audit::AuditRecord::new("admin.test") };
    for action in ["a", "b", "c"] {
        state.audit.append(record(action)).unwrap();
    }
    assert_eq!(state.audit_status(), (3, true));
    state.audit.append(record("d")).unwrap();
    assert_eq!(state.audit_status(), (4, true));
    assert_eq!(state.audit_status(), (4, true), "nothing new, nothing read");
    let base = serve(mycel_server::routes::router(state.clone())).await;
    let listed: Value = reqwest::get(format!("{base}/api/audit")).await.unwrap().json().await.unwrap();
    assert_eq!(listed.as_array().unwrap().iter().map(|e| e["action"].as_str().unwrap()).collect::<Vec<_>>(), ["d", "c", "b", "a"]);
    let system: Value = reqwest::get(format!("{base}/api/system")).await.unwrap().json().await.unwrap();
    assert_eq!(system["audit"], serde_json::json!({ "events": 4, "chain_valid": true }));
}

/// A bank with an API document. It keeps every payment it takes, and can
/// change what paying needs or stop answering.
#[derive(Default)]
struct Bank {
    paid: std::sync::Mutex<Vec<Value>>,
    stricter: std::sync::atomic::AtomicBool,
    silent: std::sync::atomic::AtomicBool,
}

async fn bank() -> (Arc<Bank>, String) {
    use axum::extract::State;
    use axum::routing::{get, post};
    use std::sync::atomic::Ordering::SeqCst;
    let bank = Arc::new(Bank::default());
    let document = async |State(bank): State<Arc<Bank>>| {
        let money = if bank.stricter.load(SeqCst) { serde_json::json!({ "type": "integer", "description": "in cents" }) } else { serde_json::json!({ "type": "number" }) };
        axum::Json(serde_json::json!({
            "openapi": "3.0.0",
            "components": { "schemas": { "Payment": { "type": "object", "properties": { "to": { "type": "string" }, "amount": money } } } },
            "paths": {
                "/pay": { "post": { "operationId": "pay", "summary": "Pay somebody", "requestBody": { "required": true, "content": { "application/json": { "schema": { "$ref": "#/components/schemas/Payment" } } } } } },
                "/balance": { "get": { "operationId": "balance" } }
            }
        }))
    };
    let pay = async |State(bank): State<Arc<Bank>>, axum::Json(body): axum::Json<Value>| {
        bank.paid.lock().unwrap().push(body);
        if bank.silent.load(SeqCst) {
            tokio::time::sleep(Duration::from_secs(60)).await;
        }
        "paid"
    };
    let site = axum::Router::new().route("/openapi.json", get(document)).route("/pay", post(pay)).route("/balance", get(async || "1200")).with_state(bank.clone());
    (bank, serve(site).await)
}

/// Runs calls on the bank as one agent's work. Each has to run, or be
/// refused, by itself: a request for approval is approved when `approving`,
/// and otherwise its arguments are returned.
async fn calls(state: &Arc<mycel_server::state::AppState>, base: &str, approving: bool) -> (Vec<(String, bool)>, Vec<Value>, String) {
    let http = reqwest::Client::new();
    let ws = mycel_server::orchestrate::submit(state, "pay the bills".into(), false, false, false).await.unwrap();
    let mut asked = vec![];
    for _ in 0..1000 {
        let pending: Vec<Value> = http.get(format!("{base}/api/approvals")).send().await.unwrap().json().await.unwrap();
        for request in pending {
            if !asked.iter().any(|a: &Value| a["id"] == request["id"]) {
                asked.push(request.clone());
            }
            http.post(format!("{base}/api/approvals/{}/decide", request["id"].as_str().unwrap())).json(&serde_json::json!({ "approved": approving })).send().await.unwrap();
        }
        let done: String = { let ws = ws.clone(); state.db.run(move |c| c.query_row("SELECT status FROM workspaces WHERE id = ?1", [ws], |r| r.get(0))).await.unwrap() };
        if done != "running" {
            break;
        }
        tokio::time::sleep(Duration::from_millis(10)).await;
    }
    let events = wait_for_terminal_event(state, &ws).await;
    let ran = of_kind(&events, "tool.executed").iter().map(|e| (e["command"].as_str().unwrap().to_string(), e["ok"].as_bool().unwrap())).collect();
    (ran, asked, ws)
}

#[tokio::test]
async fn an_approved_call_becomes_a_rule_with_limits_that_a_person_can_switch_off() {
    let (site, api) = bank().await;
    let plan = "use bank.pay | {\"body\": {\"to\": \"power co\", \"amount\": 100}}";
    let state = build_app(open_db(":memory:").unwrap(), scripted(&["pay the bills"], plan, 0)).await.unwrap();
    let base = serve(mycel_server::routes::router(state.clone())).await;
    let http = reqwest::Client::new();
    state.integrations.connect("bank", &format!("{api}/openapi.json"), mycel_server::integrations::Kind::Openapi).await.unwrap();
    let paid = || site.paid.lock().unwrap().len();
    let make = async |rule: Value| {
        let res = http.post(format!("{base}/api/rules")).json(&rule).send().await.unwrap();
        (res.status().as_u16(), res.text().await.unwrap())
    };
    let set = async |id: &str, set: &str| http.post(format!("{base}/api/rules/{id}")).json(&serde_json::json!({ "set": set })).send().await.unwrap().status().as_u16();
    let rules = async || http.get(format!("{base}/api/rules")).send().await.unwrap().json::<Vec<Value>>().await.unwrap();

    // Without a rule a person is asked, and sees the call in its parts.
    let (_, asked, _) = calls(&state, &base, true).await;
    assert_eq!((asked.len(), paid()), (1, 1));
    assert_eq!(asked[0]["call"], serde_json::json!(["bank", "pay", { "body": { "to": "power co", "amount": 100 } }]));

    // A rule from that approval has to be about that call.
    let approval = &asked[0]["id"];
    let rule = |tool: &str, most: &str| serde_json::json!({ "service": "bank", "tool": tool, "effect": "allow", "approval_id": approval, "limits": [{ "argument": "body.amount", "most": most }, { "argument": "body.to", "equal": "power co" }] });
    assert_eq!(make(rule("balance", "100")).await.0, 422);
    assert!(make(rule("pay", "99.99")).await.1.contains("would not have covered"));
    let mut unknown = rule("pay", "100");
    unknown["approval_id"] = "nope".into();
    assert_eq!(make(unknown).await.0, 422);
    let (status, made) = make(rule("pay", "100")).await;
    assert_eq!(status, 201, "{made}");
    let id = serde_json::from_str::<Value>(&made).unwrap()["id"].as_str().unwrap().to_string();

    // The next matching call runs without waiting, and the log names the rule.
    let (ran, asked, _) = calls(&state, &base, false).await;
    assert_eq!((ran.len(), asked.len(), paid()), (1, 0, 2));
    let shown = rules().await;
    assert_eq!((&shown[0]["uses"], &shown[0]["sentence"], &shown[0]["approval_id"]), (&1.into(), &"Allow bank.pay when body.amount is at most 100 and body.to is \"power co\"".into(), approval));
    let audit = state.audit.read_all().unwrap();
    assert!(audit.iter().any(|e| e.record.policy.as_deref() == Some(&format!("rule:{id}")) && e.record.decision == Some(mycel_core::Outcome::Allow)));
    // An objective that wants approval for everything still gets it.
    let request = mycel_server::orchestrate::ObjectiveRequest { objective: "pay the bills".into(), require_approval: true, ..Default::default() };
    mycel_server::orchestrate::submit_in(&state, None, request).await.unwrap();
    let waiting = pending_approval(&http, &base).await;
    http.post(format!("{base}/api/approvals/{}/decide", waiting["id"].as_str().unwrap())).json(&serde_json::json!({ "approved": false })).send().await.unwrap();
    assert_eq!(paid(), 2);

    // Refusing wins over allowing, and the agent hears of it.
    let refuse = make(serde_json::json!({ "service": "bank", "tool": "pay", "effect": "refuse", "limits": [{ "argument": "body.to", "equal": "power co" }] })).await.1;
    let refuse = serde_json::from_str::<Value>(&refuse).unwrap()["id"].as_str().unwrap().to_string();
    let (ran, asked, ws) = calls(&state, &base, true).await;
    assert_eq!((ran.len(), asked.len(), paid()), (0, 0, 2));
    let result: String = state.db.run(move |c| c.query_row("SELECT result FROM workspaces WHERE id = ?1", [ws], |r| r.get(0))).await.unwrap();
    assert!(result.contains("refuses this call"), "{result}");
    assert_eq!(set(&refuse, "off").await, 204);
    assert_eq!(set("nope", "off").await, 404);

    // The tool changes inside a shared part of its document. The rule rests
    // until a person confirms it.
    site.stricter.store(true, std::sync::atomic::Ordering::SeqCst);
    state.integrations.connect("bank", &format!("{api}/openapi.json"), mycel_server::integrations::Kind::Openapi).await.unwrap();
    let (_, asked, _) = calls(&state, &base, false).await;
    assert_eq!((asked.len(), paid()), (1, 2));
    assert!(rules().await.iter().any(|r| r["id"] == id.as_str() && r["changed"] == true));
    assert_eq!(set(&id, "confirm").await, 204);
    let (_, asked, _) = calls(&state, &base, false).await;
    assert_eq!((asked.len(), paid()), (0, 3));
    // Switched off, it no longer counts from the next call on.
    assert_eq!(set(&id, "off").await, 204);
    let (_, asked, _) = calls(&state, &base, false).await;
    assert_eq!((asked.len(), paid()), (1, 3));
}

/// Writes down a problem, has `plan` approved for it with a limit, and gives its id.
async fn approved(http: &reqwest::Client, base: &str, most: Option<&str>) -> String {
    let made: Value = http.post(format!("{base}/api/problems")).json(&serde_json::json!({ "title": "The power bill is open", "department": "Finance", "criterion": "the bill is paid" })).send().await.unwrap().json().await.unwrap();
    let id = made["id"].as_str().unwrap().to_string();
    for act in [serde_json::json!({ "act": "plan", "plan": { "title": "pay the bills" } }), serde_json::json!({ "act": "choose", "plan": 0 }), serde_json::json!({ "act": "approve", "most": most })] {
        assert_eq!(act_on(http, base, &id, act).await, 200);
    }
    id
}

async fn problem(http: &reqwest::Client, base: &str, id: &str) -> Value {
    http.get(format!("{base}/api/problems/{id}")).send().await.unwrap().json().await.unwrap()
}

async fn act_on(http: &reqwest::Client, base: &str, id: &str, act: Value) -> u16 {
    let version = problem(http, base, id).await["version"].clone();
    http.post(format!("{base}/api/problems/{id}")).json(&serde_json::json!({ "version": version, "do": act })).send().await.unwrap().status().as_u16()
}

/// Starts `what` on a problem and answers what waits for approval. Gives how
/// many calls waited, or the refusal.
async fn set_to_work(http: &reqwest::Client, base: &str, id: &str, what: &str, approving: bool) -> Result<usize, String> {
    let version = problem(http, base, id).await["version"].clone();
    let begun = http.post(format!("{base}/api/problems/{id}/{what}")).json(&serde_json::json!({ "version": version })).send().await.unwrap();
    if begun.status().as_u16() != 202 {
        return Err(begun.text().await.unwrap());
    }
    let mut asked = std::collections::BTreeSet::new();
    for _ in 0..1000 {
        let pending: Vec<Value> = http.get(format!("{base}/api/approvals")).send().await.unwrap().json().await.unwrap();
        for request in pending {
            let request = request["id"].as_str().unwrap().to_string();
            http.post(format!("{base}/api/approvals/{request}/decide")).json(&serde_json::json!({ "approved": approving })).send().await.unwrap();
            asked.insert(request);
        }
        if problem(http, base, id).await["work"].as_array().unwrap().iter().all(|w| w["status"] != "running") {
            return Ok(asked.len());
        }
        tokio::time::sleep(Duration::from_millis(10)).await;
    }
    panic!("it never ended");
}

#[tokio::test]
async fn an_approved_plan_moves_no_more_money_than_a_person_allowed_and_can_be_put_back() {
    let (site, api) = bank().await;
    // 100 fits into 150, 60 more does not, 50 does, one cent more does not. The last names no amount.
    let plan = "use bank.pay | {\"body\": {\"amount\": 100}}; use bank.pay | {\"body\": {\"amount\": 60}}; use bank.pay | {\"body\": {\"amount\": \"50.00\"}}; use bank.pay | {\"body\": {\"amount\": 0.01}}; use bank.pay | {\"body\": {\"invoice\": \"A-1\"}}";
    let state = build_app(open_db(":memory:").unwrap(), scripted(&["pay the bills"], plan, 0)).await.unwrap();
    let base = serve(mycel_server::routes::router(state.clone())).await;
    let http = reqwest::Client::new();
    state.integrations.connect("bank", &format!("{api}/openapi.json"), mycel_server::integrations::Kind::Openapi).await.unwrap();
    // A rule lets every payment run by itself.
    let allow = mycel_server::rules::New { service: "bank".into(), tool: "pay".into(), effect: mycel_server::rules::Effect::Allow, limits: vec![], approval_id: None };
    mycel_server::rules::create(&state, allow).await.unwrap();
    let paid = || site.paid.lock().unwrap().len();
    let level = async |n: u8| http.put(format!("{base}/api/autonomy")).json(&serde_json::json!({ "other": 0, "departments": { "finance": n } })).send().await.unwrap().status().as_u16();

    // Below level 3 no agent carries out a plan, and 5 does not exist.
    assert_eq!((level(5).await, level(2).await), (400, 200));
    let id = approved(&http, &base, Some("150")).await;
    assert!(set_to_work(&http, &base, &id, "carry-out", true).await.unwrap_err().contains("may not carry out"));
    // At level 4 the rule holds, up to the limit. What names no amount is asked about.
    assert_eq!(level(4).await, 200);
    assert_eq!(set_to_work(&http, &base, &id, "carry-out", true).await, Ok(1));
    assert_eq!(paid(), 3, "100, 50 and the one a person allowed: {:?}", site.paid.lock().unwrap());
    let seen = problem(&http, &base, &id).await;
    assert_eq!((&seen["moved"], &seen["most"], seen["changes"].as_array().unwrap().len()), (&"150".into(), &"150".into(), 3), "{seen}");
    // A second agent on the same approval finds the limit used up.
    assert_eq!(set_to_work(&http, &base, &id, "carry-out", false).await, Ok(1));
    assert_eq!(paid(), 3);

    // At level 3 a person sees every change, whatever the rule says.
    assert_eq!(level(3).await, 200);
    let other = approved(&http, &base, None).await;
    assert_eq!(set_to_work(&http, &base, &other, "carry-out", false).await, Ok(1), "the first no ends it");
    assert_eq!(paid(), 3);
    assert!(set_to_work(&http, &base, &other, "undo", true).await.unwrap_err().contains("nothing to put back"));

    // Putting back asks about each change too, and works after the plan failed.
    assert_eq!(act_on(&http, &base, &id, serde_json::json!({ "act": "fail", "why": "the wrong bill was paid" })).await, 200);
    assert!(set_to_work(&http, &base, &id, "carry-out", true).await.unwrap_err().contains("only an approved plan"));
    assert_eq!(set_to_work(&http, &base, &id, "undo", true).await, Ok(5));
    assert_eq!((paid(), problem(&http, &base, &id).await["undone"].as_array().unwrap().len()), (8, 1));
}

#[tokio::test]
async fn a_rule_stops_at_its_limit_and_at_the_grant() {
    let (site, api) = bank().await;
    // A dollar over, a cent over, no amount, an amount that is no number, and one that fits.
    let plan = "use bank.pay | {\"body\": {\"amount\": 101}}; use bank.pay | {\"body\": {\"amount\": \"100.01\"}}; use bank.pay | {\"body\": {}}; use bank.pay | {\"body\": {\"amount\": \"lots\"}}; use bank.pay | {\"body\": {\"amount\": 100.00}}";
    let state = build_app(open_db(":memory:").unwrap(), scripted(&["pay the bills"], plan, 0)).await.unwrap();
    let base = serve(mycel_server::routes::router(state.clone())).await;
    state.integrations.connect("bank", &format!("{api}/openapi.json"), mycel_server::integrations::Kind::Openapi).await.unwrap();
    let allow = mycel_server::rules::New { service: "bank".into(), tool: "pay".into(), effect: mycel_server::rules::Effect::Allow, limits: serde_json::from_str(r#"[{"argument": "body.amount", "most": "100"}]"#).unwrap(), approval_id: None };
    mycel_server::rules::create(&state, allow).await.unwrap();
    let (ran, asked, _) = calls(&state, &base, true).await;
    assert_eq!((ran.len(), asked.len(), site.paid.lock().unwrap().len()), (5, 4, 5), "{asked:?}");

    // A grant for another service is not widened by the rule.
    use mycel_core::{Capability, Outcome, ResourcePattern};
    let me = mycel_server::agents::agent_id("outsider");
    let caps = || Capability::parse("integration.call").unwrap();
    let res = |r: &str| ResourcePattern::parse(r).unwrap();
    let held = state.authority.root(me.clone(), vec![caps()], vec![res("service://crm/*")], "test").unwrap();
    let call = "use bank.pay | {\"body\": {\"amount\": 1}}";
    let decided = mycel_server::orchestrate::decide(&state, "test", &me, &held, &caps(), &res("service://bank/pay"), call, None).await.unwrap();
    assert_eq!(decided.0, Outcome::Deny);
}

#[tokio::test]
async fn a_second_model_takes_over_a_small_one_helps_and_details_stay_here() {
    use axum::routing::post;
    use mycel_server::provider::{ModelProvider, Models, OpenAiCompatible};
    let mock = axum::Router::new()
        .route("/up/chat/completions", post(async |axum::Json(body): axum::Json<Value>| {
            let said = format!("{} heard {}", body["model"].as_str().unwrap(), body["messages"][1]["content"].as_str().unwrap());
            axum::Json(serde_json::json!({ "choices": [{ "message": { "content": said } }], "usage": { "total_tokens": 1 } }))
        }))
        .route("/down/chat/completions", post(async || axum::http::StatusCode::SERVICE_UNAVAILABLE));
    let base = serve(mock).await;
    let model = |path: &str, name: &str| -> Arc<dyn ModelProvider> { Arc::new(OpenAiCompatible::new("compatible", format!("{base}/{path}"), None, name)) };
    let models = Models { main: model("up", "big"), small: Some(model("up", "little")), check: Some(model("up", "pass")), fallback: Some(model("up", "spare")), hide: true };
    // The reply names the address again, though the model only saw a mark.
    assert_eq!(models.complete("s", "write to a@b.example").await.unwrap(), "big heard write to a@b.example");
    assert_eq!(models.decompose("count").await.unwrap(), ["little heard count"]);
    // The verdict is another model's than the one that did the work.
    assert!(models.verify("t", &[], "done").await.unwrap());

    let broken = Models { main: model("down", "big"), small: None, check: None, fallback: Some(model("up", "spare")), hide: false };
    let run = Arc::new(mycel_server::state::RunContext::new(2).with_model(Some("asked-for".into())));
    mycel_server::state::RUN
        .scope(run, async {
            // A model the objective named belongs to the first provider.
            assert_eq!(models.complete("s", "x").await.unwrap(), "asked-for heard x");
            assert_eq!(broken.complete("s", "x").await.unwrap(), "spare heard x");
            assert!(broken.complete("s", "x").await.unwrap_err().to_string().contains("token limit"));
        })
        .await;
    let nothing = Models { main: model("down", "a"), small: None, check: None, fallback: Some(model("down", "b")), hide: false };
    assert!(nothing.complete("s", "x").await.unwrap_err().to_string().contains("fallback failed too"));
}

#[tokio::test]
async fn another_system_is_told_when_work_ends_and_tried_again() {
    use mycel_server::webhook::Webhook;
    const SECRET: &str = "whsec_MfKQ9r8GKYqrTwjUPD8ILPZIo2LaLaSwMfKQ9r8GKYqr";
    type Got = Arc<std::sync::Mutex<Vec<(axum::http::HeaderMap, String)>>>;
    let got: Got = Default::default();
    let taker = axum::Router::new()
        .route("/", axum::routing::post(async |axum::extract::State(got): axum::extract::State<Got>, headers: axum::http::HeaderMap, body: String| {
            let mut got = got.lock().unwrap();
            got.push((headers, body));
            // The first one is refused, as if the receiver was restarting.
            if got.len() == 1 { axum::http::StatusCode::BAD_GATEWAY } else { axum::http::StatusCode::OK }
        }))
        .with_state(got.clone());
    let url = serve(taker).await;
    assert!(Webhook::new("http://example.com/hook", SECRET).is_err() && Webhook::new(&url, "whsec_c2hvcnQ=").is_err());
    let settings = mycel_server::Settings { webhook: Some(Webhook::new(&url, SECRET).unwrap()), ..Default::default() };
    let state = mycel_server::build_with(open_db(":memory:").unwrap(), Arc::new(EchoProvider), settings).await.unwrap();
    let ws = mycel_server::orchestrate::submit(&state, "a private matter".into(), false, false, false).await.unwrap();
    wait_for_terminal_event(&state, &ws).await;
    for _ in 0..500 {
        if got.lock().unwrap().len() >= 2 {
            break;
        }
        tokio::time::sleep(Duration::from_millis(10)).await;
    }
    let got = got.lock().unwrap().clone();
    assert_eq!(got.len(), 2);
    let header = |i: usize, name: &str| got[i].0.get(name).unwrap().to_str().unwrap().to_string();
    assert_eq!((header(0, "webhook-id"), &got[0].1), (header(1, "webhook-id"), &got[1].1));
    use base64::Engine;
    let key = base64::engine::general_purpose::STANDARD.decode(SECRET.strip_prefix("whsec_").unwrap()).unwrap();
    let expected = mycel_server::mail::webhook_signature(&key, &header(1, "webhook-id"), &header(1, "webhook-timestamp"), got[1].1.as_bytes());
    assert_eq!(header(1, "webhook-signature"), format!("v1,{expected}"));
    let said: Value = serde_json::from_str(&got[1].1).unwrap();
    assert_eq!((&said["type"], &said["data"]["id"], &said["data"]["status"]), (&"objective.completed".into(), &ws.as_str().into(), &"completed".into()));
    assert!(!got[1].1.contains("private matter"));
}

/// Never done: it makes one short call after another.
struct Endless;

#[async_trait::async_trait]
impl mycel_server::provider::ModelProvider for Endless {
    async fn complete(&self, _system: &str, user: &str) -> anyhow::Result<String> {
        Ok(user.to_string())
    }
    fn name(&self) -> &str {
        "endless"
    }
    async fn next(&self, _task: &str, calls: &[mycel_server::provider::Call], _tools: &str, _notes: &str) -> anyhow::Result<mycel_server::provider::Next> {
        Ok(mycel_server::provider::Next::Call(format!("sleep 0.6; echo {}", calls.len())))
    }
}

/// An objective ends when its time is up, by its own limit or by the server's lower one.
#[tokio::test]
async fn an_objective_stops_when_its_time_is_up() {
    for (server, own, had) in [(None, Some(1), 1), (Some(2), Some(600), 2)] {
        let settings = mycel_server::Settings { max_seconds: server, ..Default::default() };
        let state = mycel_server::build_with(open_db(":memory:").unwrap(), Arc::new(Endless), settings).await.unwrap();
        let request = mycel_server::orchestrate::ObjectiveRequest { objective: "go on".into(), one_agent: true, max_seconds: own, ..Default::default() };
        let id = mycel_server::orchestrate::submit_in(&state, None, request).await.unwrap();
        let events = wait_for_terminal_event(&state, &id).await;
        let last = events.last().unwrap();
        assert!(last["kind"] == "objective.failed" && last["payload"]["error"].as_str().unwrap().contains(&format!("time limit ({had} seconds)")), "{last}");
    }
}

#[tokio::test]
async fn a_date_that_comes_near_or_passes_is_announced_once() {
    use mycel_server::webhook::Webhook;
    type Got = Arc<std::sync::Mutex<Vec<Value>>>;
    let got: Got = Default::default();
    let taker = axum::Router::new()
        .route("/", axum::routing::post(async |axum::extract::State(got): axum::extract::State<Got>, axum::Json(body): axum::Json<Value>| got.lock().unwrap().push(body)))
        .with_state(got.clone());
    let hook = Webhook::new(&serve(taker).await, "whsec_MfKQ9r8GKYqrTwjUPD8ILPZIo2LaLaSwMfKQ9r8GKYqr").unwrap();
    let state = mycel_server::build_with(open_db(":memory:").unwrap(), Arc::new(EchoProvider), mycel_server::Settings { webhook: Some(hook), ..Default::default() }).await.unwrap();
    let base = serve(mycel_server::routes::router(state.clone())).await;
    let http = reqwest::Client::new();
    let day = |n: i64| (chrono::Utc::now().date_naive() + chrono::Duration::days(n)).to_string();
    let mut ids = Vec::new();
    for n in [-2, 2, 30] {
        let made: Value = http.post(format!("{base}/api/problems")).json(&serde_json::json!({ "title": format!("due in {n}"), "criterion": "it is done", "due": day(n) })).send().await.unwrap().json().await.unwrap();
        ids.push(made["id"].as_str().unwrap().to_string());
    }
    let told = async |n: usize| {
        for _ in 0..200 {
            if got.lock().unwrap().iter().filter(|m| m["type"] == "problem.due").count() >= n {
                break;
            }
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
        // Long enough for one too many to arrive as well.
        tokio::time::sleep(Duration::from_millis(100)).await;
        let mut all: Vec<(String, String)> = got.lock().unwrap().iter().filter(|m| m["type"] == "problem.due").map(|m| (m["data"]["id"].as_str().unwrap().into(), m["data"]["status"].as_str().unwrap().into())).collect();
        all.sort();
        all
    };
    let mut expected = vec![(ids[0].clone(), "overdue".to_string()), (ids[1].clone(), "soon".to_string())];
    expected.sort();
    let version = problem(&http, &base, &ids[0]).await["version"].clone();
    for _ in 0..3 {
        mycel_server::problems::remind(&state).await.unwrap();
    }
    assert_eq!(told(2).await, expected);
    assert_eq!(problem(&http, &base, &ids[0]).await["version"], version);
    // Another date is told again, and a closed problem is left in peace.
    assert_eq!(act_on(&http, &base, &ids[2], serde_json::json!({ "act": "triage", "due": day(1) })).await, 200);
    assert_eq!(act_on(&http, &base, &ids[0], serde_json::json!({ "act": "dismiss", "why": "no longer needed" })).await, 200);
    mycel_server::problems::remind(&state).await.unwrap();
    expected.push((ids[2].clone(), "soon".into()));
    expected.sort();
    assert_eq!(told(3).await, expected);
}

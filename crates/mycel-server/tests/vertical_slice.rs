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
    let state = Arc::new(mycel_server::state::AppState {
        policy: mycel_policy::PolicySet::from_yaml(
            "apiVersion: mycel.dev/v1alpha1\nkind: Policy\nid: deny-all\nsubjects:\n  - organization: mycel.workspace\nrules:\n  - { action: tool.shell_exec, effect: deny }\n",
        )
        .unwrap(),
        ..Arc::try_unwrap(state).unwrap_or_else(|_| panic!("state must be uniquely owned here"))
    });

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
            axum::Json(serde_json::json!({ "choices": [{ "message": { "role": "assistant", "content": content } }] }))
        }),
    );
    let base = serve(mock).await;
    let provider = OpenAiCompatible::new("compatible", format!("{base}/v1/"), Some("sk-test".into()), "some-model");
    assert_eq!(provider.name(), "compatible: some-model");
    assert_eq!(provider.complete("system", "list files").await.unwrap(), "some-model | Bearer sk-test | list files");
    // A reply is read as the agent's next step: here, one shell command.
    let step = provider.next("list files", &[], "a shell command").await.unwrap();
    assert!(matches!(step, mycel_server::provider::Next::Call(call) if call.starts_with("some-model | Bearer sk-test | Task: list files")));
    assert!(provider.summarize("list files", "a.txt").await.unwrap().contains("Tool output:\na.txt"));

    // A server that is not there is an error, never a silent fallback.
    let gone = OpenAiCompatible::new("compatible", "http://127.0.0.1:1/v1", None, "m");
    assert!(gone.next("x", &[], "").await.is_err());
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
            body(mcp::handle(State(state), Json(msg)).await).await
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
    assert_eq!(rpc("tools/list", Value::Null).await["result"]["tools"].as_array().unwrap().len(), 4);
    assert_eq!(rpc("nope", Value::Null).await["error"]["code"], -32601);
    let note = serde_json::json!({ "jsonrpc": "2.0", "method": "notifications/initialized" });
    assert_eq!(mcp::handle(State(state.clone()), Json(note)).await.status(), 202);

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
    async fn next(&self, task: &str, calls: &[mycel_server::provider::Call], _tools: &str) -> anyhow::Result<mycel_server::provider::Next> {
        use mycel_server::provider::Next;
        // The script is `;`-separated calls, made in order, then a result.
        let script: Vec<String> = if self.plan.is_empty() { vec![format!("echo {task}")] } else { self.plan.split(';').map(|c| c.trim().to_string()).collect() };
        Ok(match script.get(calls.len()) {
            Some(call) => Next::Call(call.clone()),
            None => Next::Done(calls.last().map(|(_, output)| output.trim().to_string()).unwrap_or_default()),
        })
    }
    async fn verify(&self, task: &str, _calls: &[mycel_server::provider::Call], _result: &str) -> anyhow::Result<bool> {
        use std::sync::atomic::Ordering::SeqCst;
        Ok(!(task == "a" && self.rejections.fetch_update(SeqCst, SeqCst, |n| n.checked_sub(1)).is_ok()))
    }
}

fn scripted(tasks: &'static [&'static str], plan: &'static str, rejections: usize) -> Arc<Scripted> {
    Arc::new(Scripted { tasks, plan, rejections: rejections.into() })
}

fn of_kind<'a>(events: &'a [Value], kind: &str) -> Vec<&'a Value> {
    events.iter().filter(|e| e["kind"] == kind).map(|e| &e["payload"]).collect()
}

async fn agents(state: &Arc<mycel_server::state::AppState>) -> Value {
    body(mycel_server::routes::ops::agents(axum::extract::State(state.clone())).await).await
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

    let audit_events = {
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
        state.audit.read_all().unwrap().len()
    };

    let state = build_app(open_db(path).unwrap(), Arc::new(EchoProvider)).await.unwrap();
    assert!(state.is_stopped(), "a stop must outlive the process");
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
    let shell = Shell { root: root.clone(), sandbox: Sandbox::detect().await };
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
    assert_eq!(run("worker-1", "echo $HOME $USER").await.trim(), "/workspace");
    // A failed command says so, for the verifier to see.
    assert!(run("worker-1", "exit 3").await.contains("exit status: 3"));
    // One command cannot fill the disk with a single file or hold the CPU.
    assert_eq!(run("worker-1", "ulimit -t; ulimit -f; ulimit -v").await.split_whitespace().collect::<Vec<_>>(), ["20", "204800", "4194304"]);
    assert!(run("worker-1", "head -c 110M /dev/zero > big; ls -l big").await.contains("File size limit exceeded"));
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

fn mail_config(api: Option<String>) -> Option<mycel_server::mail::MailConfig> {
    Some(mycel_server::mail::MailConfig { domain: "agents.test".into(), api: api.map(|base| (base, "re_test".into())) })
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
    assert!(state.audit.read_all().unwrap().iter().any(|e| e.record.action.as_deref() == Some("agent.retire") && e.record.detail.as_deref() == Some("worker-1")));

    // The next objective gets a new worker, never the retired one.
    let events = run_objective(&state, "ws-next", false).await;
    assert_eq!(kinds(&events).last(), Some(&"objective.completed"));
    assert_eq!(of_kind(&events, "agent.spawned")[1]["id"], "spiffe://mycel.workspace/agents/worker-2");
}

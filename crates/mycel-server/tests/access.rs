//! Outside AIs that call connected services with a key of their own.

use std::sync::atomic::{AtomicBool, Ordering::SeqCst};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use axum::extract::State;
use axum::http::{HeaderMap, StatusCode};
use axum::routing::{get, post};
use axum::{Json, Router};
use mycel_server::integrations::{Kind, Tokens};
use mycel_server::provider::EchoProvider;
use mycel_server::state::AppState;
use mycel_server::{Settings, build_with, open_db};
use serde_json::{Value, json};

const TOKEN: &str = "the-operators-own-token-0123456789";
const SECRET: &str = "the-banks-token";

async fn serve(app: Router) -> String {
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let addr = listener.local_addr().unwrap();
    tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
    format!("http://{addr}")
}

#[derive(Default)]
struct Bank {
    paid: Mutex<Vec<Value>>,
    stricter: AtomicBool,
}

/// A service that pays, and repeats the token it is sent.
async fn bank() -> (Arc<Bank>, String) {
    let bank = Arc::new(Bank::default());
    let document = async |State(bank): State<Arc<Bank>>| {
        let money = if bank.stricter.load(SeqCst) { "integer" } else { "number" };
        let body = json!({ "required": true, "content": { "application/json": { "schema": { "type": "object", "properties": { "to": { "type": "string" }, "amount": { "type": money } } } } } });
        Json(json!({ "openapi": "3.0.0", "paths": {
            "/pay": { "post": { "operationId": "pay", "summary": "Pay somebody", "requestBody": body } },
            "/lose": { "post": { "operationId": "lose", "requestBody": body } },
            "/balance": { "get": { "operationId": "account.balance" } }
        } }))
    };
    let pay = async |State(bank): State<Arc<Bank>>, Json(body): Json<Value>| {
        tokio::time::sleep(Duration::from_millis(50)).await;
        bank.paid.lock().unwrap().push(body);
        "paid"
    };
    let balance = async |headers: HeaderMap| format!("1200 for {}", headers["authorization"].to_str().unwrap());
    let app = Router::new().route("/openapi.json", get(document)).route("/pay", post(pay)).route("/lose", post(async || StatusCode::BAD_GATEWAY)).route("/balance", get(balance)).with_state(bank.clone());
    (bank, serve(app).await)
}

struct Office {
    state: Arc<AppState>,
    base: String,
    http: reqwest::Client,
}

impl Office {
    async fn open(db: &str) -> Self {
        let settings = Settings { integration_tokens: Tokens::parse([("BANK".to_string(), SECRET.to_string())]), ..Default::default() };
        let state = build_with(open_db(db).unwrap(), Arc::new(EchoProvider), settings).await.unwrap();
        let base = serve(mycel_server::auth::protect(mycel_server::routes::router(state.clone()), Some(TOKEN.into()))).await;
        Self { state, base, http: reqwest::Client::new() }
    }

    async fn with_bank(db: &str) -> (Self, Arc<Bank>, String) {
        let ((bank, site), office) = (bank().await, Self::open(db).await);
        for name in ["bank", "other"] {
            office.state.integrations.connect(name, &format!("{site}/openapi.json"), Kind::Openapi).await.unwrap();
        }
        (office, bank, site)
    }

    async fn api(&self, method: &str, path: &str, body: Value) -> (u16, Value) {
        let answer = self.http.request(method.parse().unwrap(), format!("{}{path}", self.base)).bearer_auth(TOKEN).json(&body).send().await.unwrap();
        (answer.status().as_u16(), answer.json().await.unwrap_or_default())
    }

    async fn key(&self, name: &str, services: Value) -> (String, String) {
        let (status, made) = self.api("POST", "/api/keys", json!({ "name": name, "services": services })).await;
        assert_eq!(status, 201);
        (made["id"].as_str().unwrap().into(), made["key"].as_str().unwrap().into())
    }

    async fn mcp(&self, key: &str, method: &str, params: Value) -> (u16, Value) {
        let answer = self.http.post(format!("{}/mcp", self.base)).bearer_auth(key).json(&json!({ "jsonrpc": "2.0", "id": 1, "method": method, "params": params })).send().await.unwrap();
        (answer.status().as_u16(), answer.json::<Value>().await.unwrap_or_default()["result"].clone())
    }

    /// Calls a tool, and returns what the AI is told. Text stands for an error.
    async fn call(&self, key: &str, name: &str, arguments: Value) -> Value {
        let (status, result) = self.mcp(key, "tools/call", json!({ "name": name, "arguments": arguments })).await;
        assert_eq!(status, 200);
        let text = result["content"][0]["text"].as_str().unwrap();
        if result["isError"] == true { text.into() } else { serde_json::from_str(text).unwrap() }
    }

    async fn result(&self, key: &str, id: &Value) -> Value {
        for _ in 0..500 {
            let told = self.call(key, "mycel_result", json!({ "id": id })).await;
            if told["status"] != "running" {
                return told;
            }
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
        panic!("the call never ended");
    }

    async fn decide(&self, id: &Value, approved: bool) -> u16 {
        self.api("POST", &format!("/api/approvals/{}/decide", id.as_str().unwrap()), json!({ "approved": approved })).await.0
    }
}

fn pay(amount: u32) -> Value {
    json!({ "body": { "to": "Bell Farm", "amount": amount } })
}

#[tokio::test]
async fn an_outside_ai_reads_under_a_rule_and_waits_for_a_person_to_write() {
    let (office, bank, _) = Office::with_bank(":memory:").await;
    let (id, key) = office.key("laptop", json!(["bank"])).await;
    // The key opens this one door, and only its hash is kept.
    let stored: String = office.state.db.run(|c| c.query_row("SELECT hash || name || id FROM access_keys", [], |r| r.get(0))).await.unwrap();
    assert!(key.starts_with("mcl_") && !stored.contains(&key[4..]) && !office.api("GET", "/api/keys", Value::Null).await.1.to_string().contains(&key));
    assert_eq!(office.http.get(format!("{}/api/keys", office.base)).bearer_auth(&key).send().await.unwrap().status(), 401);
    assert_eq!(office.mcp("mcl_made-up", "tools/list", Value::Null).await.0, 401);

    // It sees the tools of its own service with what they take, and none of the operator's.
    let (_, listed) = office.mcp(&key, "tools/list", Value::Null).await;
    let names: Vec<&str> = listed["tools"].as_array().unwrap().iter().map(|t| t["name"].as_str().unwrap()).collect();
    assert!(names.contains(&"bank__pay") && names.contains(&"mycel_result") && names.len() == 4, "{names:?}");
    let paying = listed["tools"].as_array().unwrap().iter().find(|t| t["name"] == "bank__pay").unwrap();
    assert!(paying["inputSchema"].to_string().contains("amount") && paying["annotations"]["readOnlyHint"] == false);
    assert!(office.mcp(&key, "initialize", json!({})).await.1["instructions"].as_str().unwrap().contains("mycel_result"));
    for hidden in ["other__pay", "mycel_stop", "mycel_run_objective"] {
        assert!(office.call(&key, hidden, pay(1)).await.as_str().unwrap().contains("unknown tool"), "{hidden}");
    }
    // The operator's token still gets what it had.
    assert!(office.mcp(TOKEN, "tools/list", Value::Null).await.1.to_string().contains("mycel_stop"));

    // A read runs at once under a rule, and the token the bank repeats is hidden.
    let balance = names.iter().find(|n| n.contains("balance")).unwrap().to_string();
    assert_eq!(office.call(&key, &balance, json!({})).await["status"], "waiting");
    assert_eq!(office.api("POST", "/api/rules", json!({ "service": "bank", "tool": "account.balance", "effect": "allow" })).await.0, 201);
    let read = office.call(&key, &balance, json!({})).await;
    assert_eq!((&read["status"], &read["output"]), (&"done".into(), &"1200 for Bearer [hidden]".into()));

    // A write waits, once however often it is asked for, and runs once however often it is approved.
    let asked = office.call(&key, "bank__pay", pay(120)).await;
    assert_eq!(asked["status"], "waiting");
    assert_eq!(office.call(&key, "bank__pay", pay(120)).await["id"], asked["id"]);
    let (_, inbox) = office.api("GET", "/api/approvals", Value::Null).await;
    let shown = inbox.as_array().unwrap().iter().find(|a| a["id"] == asked["id"]).unwrap();
    assert_eq!((&shown["key"], &shown["workspace_id"], &shown["call"]), (&"laptop".into(), &Value::Null, &json!(["bank", "pay", pay(120)])));
    assert!(bank.paid.lock().unwrap().is_empty());
    let clicks = tokio::join!(office.decide(&asked["id"], true), office.decide(&asked["id"], true));
    assert!(clicks == (204, 404) || clicks == (404, 204), "{clicks:?}");
    assert_eq!(office.result(&key, &asked["id"]).await, json!({ "id": asked["id"], "status": "done", "output": "paid" }));
    assert_eq!(*bank.paid.lock().unwrap(), [pay(120)["body"].clone()]);
    // The approved call can become a rule, like an agent's.
    let rule = json!({ "service": "bank", "tool": "pay", "effect": "allow", "limits": [{ "argument": "body.amount", "most": "200" }], "approval_id": asked["id"] });
    assert_eq!(office.api("POST", "/api/rules", rule).await.0, 201);
    assert_eq!(office.call(&key, "bank__pay", pay(200)).await["status"], "done");
    let over = office.call(&key, "bank__pay", pay(201)).await;
    assert_eq!(over["status"], "waiting");
    assert_eq!(office.decide(&over["id"], false).await, 204);
    assert_eq!(office.result(&key, &over["id"]).await["status"], "rejected");

    // Another key cannot see these calls, and the log says which key made each.
    let (_, second) = office.key("phone", Value::Null).await;
    assert!(office.call(&second, "mycel_result", json!({ "id": asked["id"] })).await.as_str().unwrap().contains("no call"));
    assert!(office.mcp(&second, "tools/list", Value::Null).await.1.to_string().contains("other__pay"));
    let log = serde_json::to_string(&office.state.audit.read_all().unwrap()).unwrap();
    assert!(log.contains("/agents/ai-laptop") && log.contains("call.finished") && log.contains("admin.key_made") && !log.contains(SECRET) && !log.contains(&key));

    // A revoked key stops with its next call, and takes what it was waiting for with it.
    let last = office.call(&key, "bank__pay", pay(900)).await;
    assert_eq!(office.api("DELETE", &format!("/api/keys/{id}"), Value::Null).await.0, 204);
    assert_eq!(office.mcp(&key, "tools/list", Value::Null).await.0, 401);
    assert_eq!(office.decide(&last["id"], true).await, 404);
    assert_eq!(bank.paid.lock().unwrap().len(), 2);
    // Its name is not free for another key, since the log knows it by that.
    assert_eq!(office.api("POST", "/api/keys", json!({ "name": "laptop" })).await.0, 422);
}

#[tokio::test]
async fn what_a_person_approved_does_not_run_once_something_changed() {
    let (office, bank, site) = Office::with_bank(":memory:").await;
    let (_, key) = office.key("laptop", json!(["bank"])).await;
    let asked = office.call(&key, "bank__pay", pay(5)).await;
    bank.stricter.store(true, SeqCst);
    office.state.integrations.connect("bank", &format!("{site}/openapi.json"), Kind::Openapi).await.unwrap();
    assert_eq!(office.decide(&asked["id"], true).await, 204);
    let told = office.result(&key, &asked["id"]).await;
    assert!(told["status"] == "rejected" && told["output"].as_str().unwrap().contains("changed this tool"), "{told}");

    // A rule that refuses, made while the call waited, still wins.
    let asked = office.call(&key, "bank__pay", pay(6)).await;
    assert_eq!(office.api("POST", "/api/rules", json!({ "service": "bank", "tool": "pay", "effect": "refuse" })).await.0, 201);
    assert_eq!(office.decide(&asked["id"], true).await, 204);
    assert_eq!(office.result(&key, &asked["id"]).await["status"], "rejected");
    assert!(office.call(&key, "bank__pay", pay(7)).await.as_str().unwrap().contains("a rule of this organization refuses"));
    assert!(bank.paid.lock().unwrap().is_empty());

    // An answer that got lost is said to be unknown.
    let asked = office.call(&key, "bank__lose", pay(8)).await;
    assert_eq!(office.decide(&asked["id"], true).await, 204);
    let told = office.result(&key, &asked["id"]).await;
    assert!(told["status"] == "unknown" && told["output"].as_str().unwrap().contains("Check before"), "{told}");
}

#[tokio::test]
async fn a_restart_runs_an_approved_call_once_and_never_repeats_one_under_way() {
    let folder = std::env::temp_dir().join(format!("mycel-access-{}", uuid::Uuid::new_v4()));
    std::fs::create_dir(&folder).unwrap();
    let file = folder.join("db").to_str().unwrap().to_string();
    let (office, bank, _) = Office::with_bank(&file).await;
    let (_, key) = office.key("laptop", json!(["bank"])).await;
    let (approved, under_way, waiting) = (office.call(&key, "bank__pay", pay(1)).await, office.call(&key, "bank__pay", pay(2)).await, office.call(&key, "bank__pay", pay(3)).await);
    // As the server leaves them when it stops right after the click, and in the middle of a call.
    for (call, status) in [(&approved, "approved"), (&under_way, "running")] {
        let row = (call["id"].as_str().unwrap().to_string(), status);
        office.state.db.run(move |c| c.execute("UPDATE calls SET status = ?2, decided_at = 'now' WHERE id = ?1", row)).await.unwrap();
    }
    drop(office);
    for _ in 0..2 {
        let office = Office::open(&file).await;
        assert_eq!(office.result(&key, &approved["id"]).await["output"], "paid");
        assert_eq!(office.result(&key, &under_way["id"]).await["status"], "unknown");
        assert_eq!(office.result(&key, &waiting["id"]).await["status"], "waiting");
        assert_eq!(*bank.paid.lock().unwrap(), [pay(1)["body"].clone()]);
    }
    std::fs::remove_dir_all(&folder).unwrap();
}

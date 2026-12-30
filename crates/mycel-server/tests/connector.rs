//! The connector beside a made-up company's books, and the server it asks for work.

use std::path::PathBuf;
use std::sync::Arc;
use std::time::Duration;

use mycel_connector::made_up::MadeUp;
use mycel_connector::{Check, Job, Paired, Revoked};
use mycel_server::provider::EchoProvider;
use mycel_server::state::AppState;
use mycel_server::{Settings, build_with, open_db, routes};
use serde_json::{Value, json};

const TOKEN: &str = "the-operators-own-token-0123456789";

struct Office {
    state: Arc<AppState>,
    base: String,
    http: reqwest::Client,
    folder: PathBuf,
}

impl Drop for Office {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.folder);
    }
}

impl Office {
    async fn open() -> Self {
        let state = build_with(open_db(":memory:").unwrap(), Arc::new(EchoProvider), Settings::default()).await.unwrap();
        let app = mycel_server::auth::protect(routes::router(state.clone()), Some(TOKEN.into())).merge(routes::connector(state.clone()));
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let base = format!("http://{}", listener.local_addr().unwrap());
        tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
        let folder = std::env::temp_dir().join(format!("mycel-connector-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir(&folder).unwrap();
        Self { state, base, http: reqwest::Client::new(), folder }
    }

    async fn send(&self, token: &str, method: &str, path: &str, body: Value) -> (u16, Value) {
        let answer = self.http.request(method.parse().unwrap(), format!("{}{path}", self.base)).bearer_auth(token).json(&body).send().await.unwrap();
        (answer.status().as_u16(), answer.json().await.unwrap_or_default())
    }

    async fn api(&self, method: &str, path: &str, body: Value) -> (u16, Value) {
        self.send(TOKEN, method, path, body).await
    }

    async fn pair(&self) -> Paired {
        let (_, made) = self.api("POST", "/api/connectors", json!({ "service": "office" })).await;
        mycel_connector::pair(&self.base, made["code"].as_str().unwrap()).await.unwrap()
    }

    fn books(&self) -> Box<MadeUp> {
        Box::new(MadeUp::open(self.folder.join("books.json")).unwrap())
    }

    fn start(&self, paired: &Paired) -> tokio::task::JoinHandle<anyhow::Result<()>> {
        tokio::spawn(mycel_connector::run(paired.clone(), self.books()))
    }

    async fn online(&self, wanted: bool) {
        for _ in 0..600 {
            let (_, all) = self.api("GET", "/api/connectors", Value::Null).await;
            if all[0]["online"] == wanted && !self.state.integrations.list().is_empty() {
                return;
            }
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
        panic!("the computer never showed as online: {wanted}");
    }

    /// Has an outside AI call a tool, and returns what it is told.
    async fn call(&self, key: &str, name: &str, arguments: Value) -> Value {
        let (_, answer) = self.send(key, "POST", "/mcp", json!({ "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": { "name": name, "arguments": arguments } })).await;
        let text = answer["result"]["content"][0]["text"].as_str().unwrap();
        serde_json::from_str(text).unwrap_or_else(|_| text.into())
    }

    async fn approve(&self, key: &str, id: &Value) -> Value {
        assert_eq!(self.api("POST", &format!("/api/approvals/{}/decide", id.as_str().unwrap()), json!({ "approved": true })).await.0, 204);
        for _ in 0..2000 {
            let told = self.call(key, "mycel_result", json!({ "id": id })).await;
            if told["status"] != "running" {
                return told;
            }
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
        panic!("the call never ended");
    }

    async fn key(&self) -> String {
        self.api("POST", "/api/keys", json!({ "name": "laptop", "services": ["office"] })).await.1["key"].as_str().unwrap().into()
    }

    fn invoices(&self) -> String {
        std::fs::read_to_string(self.folder.join("books.json")).unwrap_or_default()
    }
}

fn invoice(number: &str) -> Value {
    json!({ "number": number, "customer_id": "C1", "date": "2026-12-02", "lines": [{ "item_id": "I1", "quantity": 2, "unit_price": 65 }], "total": 130 })
}

#[tokio::test]
async fn an_approved_call_runs_once_on_the_customers_computer_and_none_waits_for_one_that_is_off() {
    let office = Office::open().await;
    // A code works once and for ten minutes. The server keeps neither it nor the key.
    let (_, made) = office.api("POST", "/api/connectors", json!({ "service": "office" })).await;
    let code = made["code"].as_str().unwrap();
    assert!(mycel_connector::pair(&office.base, "AAAA-BBBB-CCCC").await.is_err());
    let paired = mycel_connector::pair(&office.base, &code.to_lowercase()).await.unwrap();
    assert!(mycel_connector::pair(&office.base, code).await.is_err());
    let stored: String = office.state.db.run(|c| c.query_row("SELECT service || hash || ifnull(code_hash, '') FROM connectors", [], |r| r.get(0))).await.unwrap();
    assert!(paired.key.starts_with("mcc_") && !stored.contains(&paired.key[4..]) && !format!("{paired:?}").contains(&paired.key));
    let (_, late) = office.api("POST", "/api/connectors", json!({ "service": "late" })).await;
    office.state.db.run(|c| c.execute("UPDATE connectors SET code_ends = 1 WHERE service = 'late'", [])).await.unwrap();
    assert!(mycel_connector::pair(&office.base, late["code"].as_str().unwrap()).await.is_err());
    assert_eq!(office.api("DELETE", "/api/connectors/late", Value::Null).await.0, 204);
    // This key opens nothing else.
    assert_eq!(office.send(&paired.key, "GET", "/api/connectors", Value::Null).await.0, 401);

    let running = office.start(&paired);
    office.online(true).await;
    let key = office.key().await;
    // It is a service like any other: rules, approvals and the log apply.
    assert_eq!(office.api("POST", "/api/rules", json!({ "service": "office", "tool": "find_customers", "effect": "allow" })).await.0, 201);
    let found = office.call(&key, "office__find_customers", json!({ "text": "bell" })).await;
    let output: Value = serde_json::from_str(found["output"].as_str().unwrap()).unwrap();
    assert_eq!((&output["found"][0]["name"], &output["more"]), (&"Bell Farm Co-op".into(), &false.into()));
    assert!(!found.to_string().contains("00-0000001") && !found.to_string().contains("salary"), "{found}");
    let asked = office.call(&key, "office__create_invoice", invoice("2001")).await;
    assert!(asked["status"] == "waiting" && office.invoices().is_empty());
    let done = office.approve(&key, &asked["id"]).await;
    assert!(done["status"] == "done" && office.invoices().matches("\"2001\"").count() == 1, "{done}");
    // The same invoice again is refused by the books, and arguments that do not fit by the connector.
    assert_eq!(office.api("POST", "/api/rules", json!({ "service": "office", "tool": "create_invoice", "effect": "allow", "limits": [{ "argument": "total", "most": "500" }] })).await.0, 201);
    let again = office.call(&key, "office__create_invoice", invoice("2001")).await;
    assert!(again["status"] == "failed" && again["output"].as_str().unwrap().contains("already"), "{again}");
    let mut wrong = invoice("2002");
    wrong["total"] = 1.into();
    let wrong = office.call(&key, "office__create_invoice", wrong).await;
    assert!(wrong["status"] == "failed" && wrong["output"].as_str().unwrap().contains("come to 130.00"), "{wrong}");
    // Several at once take turns.
    let all = tokio::join!(office.call(&key, "office__create_invoice", invoice("3001")), office.call(&key, "office__create_invoice", invoice("3002")), office.call(&key, "office__create_invoice", invoice("3003")));
    assert!([&all.0, &all.1, &all.2].iter().all(|c| c["status"] == "done"), "{all:?}");

    // Off: the call fails, says so, and is not carried out when the computer is back.
    running.abort();
    office.online(false).await;
    let missed = office.call(&key, "office__create_invoice", invoice("4001")).await;
    assert!(missed["status"] == "failed" && missed["output"].as_str().unwrap().contains("off or offline"), "{missed}");
    let running = office.start(&paired);
    office.online(true).await;
    assert_eq!(office.call(&key, "office__find_customers", json!({ "text": "" })).await["status"], "done");
    assert!(!office.invoices().contains("4001"));

    // Disconnected: the computer's key ends, and the program stops and says why.
    assert_eq!(office.api("DELETE", "/api/connectors/office", Value::Null).await.0, 204);
    let ended = tokio::time::timeout(Duration::from_secs(40), running).await.unwrap().unwrap().unwrap_err();
    assert!(ended.is::<Revoked>(), "{ended}");
    assert!(office.state.integrations.list().is_empty());
}

#[tokio::test]
async fn the_computer_checks_each_call_for_itself_and_acts_only_while_it_is_wanted() {
    let office = Office::open().await;
    let paired = office.pair().await;
    assert_eq!(office.send(&paired.key, "POST", "/connector/hello", json!({ "tools": mycel_connector::books::tools() })).await.0, 204);
    let key = office.key().await;
    assert_eq!(office.api("POST", "/api/rules", json!({ "service": "office", "tool": "create_invoice", "effect": "allow" })).await.0, 201);
    let poll = || async { serde_json::from_value::<Job>(office.send(&paired.key, "POST", "/connector/poll", json!({})).await.1).unwrap() };
    let id = |job: &Job| serde_json::from_str::<Value>(&job.call).unwrap()["id"].clone();
    let say = |what: &'static str, body: Value| { let (office, paired) = (&office, &paired); async move { office.send(&paired.key, "POST", what, body).await.0 } };

    // A call is good once, as it was signed, from the server that this computer was paired with.
    let (call, job) = tokio::join!(office.call(&key, "office__create_invoice", invoice("1")), async {
        let job = poll().await;
        let check = Check::new(&paired).unwrap();
        for changed in [Job { call: job.call.replace("130", "9130"), ..job.clone() }, Job { proof: String::new(), ..job.clone() }, Job { grants: vec![], ..job.clone() }] {
            assert!(check.admit(&changed).unwrap_err().contains("did not accept the grant"));
        }
        let stranger = Paired { trust_key: serde_json::to_value(mycel_grant::KeyPair::generate().public_jwk()).unwrap(), ..paired.clone() };
        assert!(Check::new(&stranger).unwrap().admit(&job).is_err());
        assert!(Check::new(&Paired { service: "bank".into(), ..paired.clone() }).unwrap().admit(&job).is_err());
        assert_eq!(check.admit(&job).unwrap().tool, "create_invoice");
        assert!(check.admit(&job).is_err());
        // The server says yes once.
        assert_eq!(say("/connector/take", json!({ "id": id(&job) })).await, 204);
        assert_eq!(say("/connector/take", json!({ "id": id(&job) })).await, 410);
        // Unsure is told as unknown, and only the first word counts.
        assert_eq!(say("/connector/result", json!({ "id": id(&job), "status": "unsure", "output": "the program closed" })).await, 204);
        assert_eq!(say("/connector/result", json!({ "id": id(&job), "status": "done", "output": "" })).await, 410);
        job
    });
    assert!(call["status"] == "unknown" && call["output"].as_str().unwrap().contains("Check before"), "{call}");
    assert_eq!(job.grants.len(), 1);

    // A call that is not taken in time is over, and cannot be taken after that.
    let (call, late) = tokio::join!(office.call(&key, "office__create_invoice", invoice("2")), poll());
    assert!(call["status"] == "failed" && call["output"].as_str().unwrap().contains("did not take the call"), "{call}");
    assert_eq!(say("/connector/take", json!({ "id": id(&late) })).await, 410);
}

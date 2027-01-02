//! People who share one server: links that work once, roles, and who did what.

use std::sync::Arc;

use mycel_server::provider::EchoProvider;
use mycel_server::{build_app, open_db};
use serde_json::{Value, json};

const TOKEN: &str = "the-owners-own-token-0123456789abcdef";

struct Office {
    base: String,
    http: reqwest::Client,
    state: Arc<mycel_server::state::AppState>,
}

impl Office {
    async fn open(db: &str) -> Self {
        let state = build_app(open_db(db).unwrap(), Arc::new(EchoProvider)).await.unwrap();
        let app = mycel_server::auth::protect_shared(mycel_server::routes::router(state.clone()), Some(TOKEN.into()), state.clone());
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let base = format!("http://{}", listener.local_addr().unwrap());
        tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
        Self { base, http: reqwest::Client::new(), state }
    }

    /// Asks as the holder of this cookie, or as the owner when it is the token.
    async fn ask(&self, who: &str, method: &str, path: &str, body: Value) -> (u16, Value) {
        let asked = self.http.request(method.parse().unwrap(), format!("{}{path}", self.base));
        let asked = if who == TOKEN { asked.bearer_auth(TOKEN) } else { asked.header("cookie", format!("mycel_session={who}")) };
        let answer = asked.json(&body).send().await.unwrap();
        let (status, text) = (answer.status().as_u16(), answer.text().await.unwrap());
        (status, serde_json::from_str(&text).unwrap_or(Value::String(text)))
    }

    /// Opens a link. Gives the session, or `None` when the link does not work.
    async fn join(&self, code: &str) -> Option<String> {
        let answer = self.http.post(format!("{}/api/session", self.base)).json(&json!({ "invitation": code })).send().await.unwrap();
        if answer.status() != 204 {
            assert_eq!(answer.status(), 401);
            return None;
        }
        let cookie = answer.headers()["set-cookie"].to_str().unwrap().to_string();
        assert!(cookie.contains("HttpOnly") && cookie.contains("SameSite=Strict"), "{cookie}");
        Some(cookie.split(['=', ';']).nth(1).unwrap().into())
    }

    async fn invite(&self, name: &str, role: &str) -> (String, String) {
        let (status, made) = self.ask(TOKEN, "POST", "/api/people", json!({ "name": name, "role": role })).await;
        assert_eq!(status, 201, "{made}");
        (made["person"]["id"].as_str().unwrap().into(), made["code"].as_str().unwrap().into())
    }
}

fn file() -> String {
    std::env::temp_dir().join(format!("mycel-people-{}.db", uuid::Uuid::new_v4())).to_str().unwrap().into()
}

#[tokio::test]
async fn a_link_works_once_and_an_access_ends_at_once() {
    let db = file();
    let office = Office::open(&db).await;
    let (id, code) = office.invite("Ana  Silva", "member").await;
    let ana = office.join(&code).await.unwrap();
    assert!(office.join(&code).await.is_none(), "a used link opens nothing");
    assert!(office.join("mci_made-up").await.is_none());
    let (_, session) = office.ask(&ana, "GET", "/api/session", Value::Null).await;
    assert_eq!(session, json!({ "required": true, "signed_in": true, "name": "Ana Silva", "role": "member" }));

    // Neither the code nor the session is in the database, and a link is no session.
    let kept = office.state.db.run(|c| c.prepare("SELECT hash FROM people_secrets")?.query_map([], |r| r.get::<_, String>(0))?.collect::<Result<Vec<_>, _>>()).await.unwrap();
    assert!(kept.len() == 1 && !kept.contains(&ana) && !kept.contains(&code));
    let (_, again) = office.ask(TOKEN, "POST", &format!("/api/people/{id}"), json!("invite")).await;
    let second = again["code"].as_str().unwrap();
    assert_eq!(office.ask(second, "GET", "/api/problems", Value::Null).await.0, 401);

    // Only the newest link works, and a new one leaves the signed-in browser alone.
    let (_, newest) = office.ask(TOKEN, "POST", &format!("/api/people/{id}"), json!("invite")).await;
    assert!(office.join(second).await.is_none());
    assert!(office.join(newest["code"].as_str().unwrap()).await.is_some());
    assert_eq!(office.ask(&ana, "GET", "/api/problems", Value::Null).await.0, 200);

    // Names stay taken, in any case, and some belong to the log.
    for name in ["ana silva", "You", "worker-3", "x", "a\u{7}b"] {
        assert_eq!(office.ask(TOKEN, "POST", "/api/people", json!({ "name": name, "role": "admin" })).await.0, 422, "{name}");
    }

    // An old link and an old session open nothing.
    let (_, late) = office.invite("Late", "reader").await;
    office.state.db.run(|c| c.execute("UPDATE people_secrets SET expires_at = '2020-01-01T00:00:00+00:00' WHERE kind = 'invitation'", [])).await.unwrap();
    assert!(office.join(&late).await.is_none());
    let (_, code) = office.invite("Gone", "reader").await;
    let gone = office.join(&code).await.unwrap();
    office.state.db.run(|c| c.execute("UPDATE people_secrets SET expires_at = '2020-01-01T00:00:00+00:00' WHERE person = (SELECT id FROM people WHERE name = 'Gone')", [])).await.unwrap();
    assert_eq!(office.ask(&gone, "GET", "/api/problems", Value::Null).await.0, 401);

    // It all holds after a restart.
    let office = Office::open(&db).await;
    assert_eq!(office.ask(&ana, "GET", "/api/problems", Value::Null).await.0, 200);
    assert_eq!(office.ask(TOKEN, "POST", &format!("/api/people/{id}"), json!("remove")).await.0, 200);
    assert_eq!(office.ask(&ana, "GET", "/api/problems", Value::Null).await.0, 401);
    assert_eq!(office.ask(TOKEN, "POST", &format!("/api/people/{id}"), json!("invite")).await.0, 422);
    assert_eq!(office.ask(TOKEN, "POST", "/api/people", json!({ "name": "Ana Silva", "role": "admin" })).await.0, 422);
    std::fs::remove_file(db).unwrap();
}

#[tokio::test]
async fn a_role_says_what_a_person_may_do_and_the_history_says_who_did_it() {
    let db = file();
    let office = Office::open(&db).await;
    let mut who = Vec::new();
    for (name, role) in [("Rita", "reader"), ("Mo", "member"), ("Max", "manager"), ("Ada", "admin")] {
        let (id, code) = office.invite(name, role).await;
        who.push((id, office.join(&code).await.unwrap()));
    }
    let [(_, rita), (mo_id, mo), (_, max), (_, ada)] = who.try_into().unwrap();
    let written = json!({ "title": "The dock door is broken", "severity": "high", "criterion": "The door closes." });

    assert_eq!(office.ask(&rita, "POST", "/api/problems", written.clone()).await.0, 403);
    let (status, made) = office.ask(&mo, "POST", "/api/problems", written).await;
    assert_eq!(status, 201, "{made}");
    let at = format!("/api/problems/{}", made["id"].as_str().unwrap());
    let (_, seen) = office.ask(&rita, "GET", &at, Value::Null).await;
    assert_eq!(seen["history"][0]["by"], "Mo");

    // A member works on it. Closing it takes a manager.
    let (status, moved) = office.ask(&mo, "POST", &at, json!({ "version": seen["version"], "do": { "act": "note", "text": "The hinge is rusty." } })).await;
    assert_eq!(status, 200, "{moved}");
    let dismiss = json!({ "version": moved["version"], "do": { "act": "dismiss", "why": "It is a duplicate." } });
    assert_eq!(office.ask(&mo, "POST", &at, dismiss.clone()).await.0, 403);
    assert_eq!(office.ask(&max, "POST", &at, dismiss).await.0, 200);
    let (_, seen) = office.ask(&rita, "GET", &at, Value::Null).await;
    assert_eq!(seen["history"].as_array().unwrap().last().unwrap()["by"], "Max");

    // Rules, keys, limits and people are for an admin. So is talking to `/mcp`.
    let levels = office.ask(&rita, "GET", "/api/autonomy", Value::Null).await.1;
    for (session, allowed) in [(&rita, false), (&mo, false), (&max, false), (&ada, true)] {
        for (method, path, body) in [("PUT", "/api/autonomy", levels.clone()), ("GET", "/api/people", Value::Null), ("PUT", "/api/system/stopped", json!({ "stopped": false }))] {
            let (status, said) = office.ask(session, method, path, body).await;
            assert_eq!(status == 200 || status == 204, allowed, "{method} {path}: {status} {said}");
            assert!(allowed || status == 403);
        }
        assert_eq!(office.ask(session, "POST", "/mcp", json!({ "jsonrpc": "2.0", "id": 1, "method": "tools/list" })).await.0 == 403, !allowed);
    }
    for session in [&rita, &mo] {
        assert_eq!(office.ask(session, "POST", "/api/approvals/none/decide", json!({ "approved": true })).await.0, 403);
    }
    assert_eq!(office.ask(&max, "POST", "/api/approvals/none/decide", json!({ "approved": true })).await.0, 404);

    // A changed role counts from the next request, and signing out ends the session itself.
    assert_eq!(office.ask(&ada, "POST", &format!("/api/people/{mo_id}"), json!({ "role": "reader" })).await.0, 200);
    assert_eq!(office.ask(&mo, "POST", &at, json!({ "version": 1, "do": { "act": "note", "text": "x" } })).await.0, 403);
    assert_eq!(office.ask(&max, "DELETE", "/api/session", Value::Null).await.0, 204);
    assert_eq!(office.ask(&max, "GET", "/api/problems", Value::Null).await.0, 401);

    // The log names the person, and holds no code.
    let (_, audit) = office.ask(&ada, "GET", "/api/audit", Value::Null).await;
    let text = audit.to_string();
    assert!(text.contains("person.acted") && text.contains("\"Ada\"") && !text.contains("mci_") && !text.contains("mcs_"), "{text}");
    std::fs::remove_file(db).unwrap();
}

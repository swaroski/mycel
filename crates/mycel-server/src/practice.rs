//! A made-up insurer's website on this machine, to try a policy change from
//! the first email to the confirmation without touching a real insurer. It
//! has a sign-in, a page per policy, change forms and confirmation numbers.
//! `MYCEL_PRACTICE=1` turns it on.

use std::collections::{BTreeMap, HashMap, HashSet};
use std::sync::{Arc, Mutex, MutexGuard};

use axum::extract::{Form, Path, State};
use axum::http::HeaderMap;
use axum::http::header::{CONTENT_LENGTH, COOKIE, SET_COOKIE};
use axum::response::{Html, IntoResponse, Redirect, Response};
use axum::routing::get;

use crate::changes::Policy;
use crate::insurer::{self, Insurer, SignIn, Step};

pub const NAME: &str = "Practice Mutual";
const USER: &str = "agency";
pub const PASSWORD: &str = "practice-password";

/// Ways the site can misbehave, for the tests.
#[derive(Debug, Default)]
pub struct Quirks {
    /// Sign-in ends with this one-time code.
    pub code: Option<String>,
    /// Takes the change, then drops the connection without an answer.
    pub hang_up: bool,
    /// The page sends its form as soon as something is typed.
    pub eager: bool,
}

#[derive(Debug, Default)]
pub struct Practice {
    /// Every change the site has taken, with the page it was sent from.
    pub taken: Mutex<Vec<BTreeMap<String, String>>>,
    pub quirks: Mutex<Quirks>,
    /// Cookies that are signed in, and those that still owe a code.
    signed_in: Mutex<HashSet<String>>,
    owing: Mutex<HashSet<String>>,
}

fn lock<T>(what: &Mutex<T>) -> MutexGuard<'_, T> {
    what.lock().unwrap_or_else(|e| e.into_inner())
}

/// Made-up clients to practise on.
pub fn policies() -> Vec<Policy> {
    [
        ("PA-1001", "Bell Farm Co-op", "office@bellfarm.example", "Auto"),
        ("PA-1002", "Rosa Quintero", "rosa@quintero.example", "Auto"),
        ("PA-1003", "Harbor Bakery", "hello@harborbakery.example", "Auto"),
        ("PP-2001", "Harbor Bakery", "hello@harborbakery.example", "Property"),
        ("PA-1004", "Harbor Bakery", "hello@harborbakery.example", "Commercial auto"),
    ]
    .map(|(number, client, email, line)| Policy { number: number.into(), insurer: NAME.into(), client: client.into(), email: email.into(), line: line.into() })
    .into()
}

impl Practice {
    /// Ends every session, as a site does overnight.
    pub fn sign_everyone_out(&self) {
        lock(&self.signed_in).clear();
    }

    /// Starts the site on a free port and returns the recipe for it.
    pub async fn open() -> anyhow::Result<(Arc<Self>, Insurer)> {
        let site = Arc::new(Self::default());
        let listener = tokio::net::TcpListener::bind(("127.0.0.1", 0)).await?;
        let address = format!("http://{}", listener.local_addr()?);
        let pages = axum::Router::new()
            .route("/sign-in", get(sign_in_page).post(sign_in))
            .route("/code", get(code_page).post(code))
            .route("/policies/{number}", get(policy_page))
            .route("/policies/{number}/{kind}", get(form_page).post(take))
            .with_state(site.clone());
        tokio::spawn(async move { axum::serve(listener, pages).await });
        Ok((site, recipe(address)))
    }

    fn who(&self, headers: &HeaderMap) -> Option<String> {
        let cookie = headers.get(COOKIE)?.to_str().ok()?.split(';').find_map(|c| c.trim().strip_prefix("practice="))?.to_string();
        Some(cookie)
    }

    fn is_in(&self, headers: &HeaderMap) -> bool {
        self.who(headers).is_some_and(|who| lock(&self.signed_in).contains(&who))
    }
}

fn recipe(site: String) -> Insurer {
    let form = |link: &str, fields: &[(&str, &str)]| insurer::Form {
        steps: vec![Step::Open("/policies/{policy}".into()), Step::Link(link.into())],
        fields: fields.iter().map(|(ours, theirs)| (ours.to_string(), theirs.to_string())).collect(),
        submit: "Submit change".into(),
        confirmation: "Confirmation number".into(),
        in_force: Some("Status: In force".into()),
    };
    Insurer {
        name: NAME.into(),
        site,
        sign_in: SignIn {
            page: "/sign-in".into(),
            user_field: "User name".into(),
            user: USER.into(),
            password_field: "Password".into(),
            secret: String::new(),
            button: "Sign in".into(),
            code_field: Some("One-time code".into()),
            code_button: Some("Continue".into()),
        },
        forms: [
            ("add_vehicle", form("Add a vehicle", &[("year", "Model year"), ("make", "Make"), ("model", "Model"), ("vin", "VIN"), ("body", "Vehicle class"), ("garage", "Garaging address"), ("collision", "Collision deductible"), ("effective", "Effective date")])),
            ("remove_vehicle", form("Remove a vehicle", &[("vin", "VIN"), ("effective", "Effective date")])),
            ("change_address", form("Change the address", &[("address", "New mailing address"), ("effective", "Effective date")])),
        ]
        .into_iter()
        .map(|(kind, form)| (kind.to_string(), form))
        .collect(),
        practice: true,
    }
}

fn escape(text: &str) -> String {
    text.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;").replace('"', "&quot;")
}

fn page(title: &str, body: String) -> Html<String> {
    Html(format!("<!doctype html><meta charset=utf-8><title>{title}</title><style>body{{font:16px system-ui;max-width:40rem;margin:2rem auto}}label{{display:block;margin:.6rem 0}}</style><p>{NAME} <small>(a made-up insurer)</small></p><h1>{title}</h1>{body}"))
}

async fn sign_in_page(State(site): State<Arc<Practice>>, headers: HeaderMap) -> Html<String> {
    if site.is_in(&headers) {
        return page("Welcome back", "<p>You are signed in.</p>".into());
    }
    page("Sign in", r#"<form method="post"><label>User name <input name="user"></label><label>Password <input name="password" type="password"></label><button>Sign in</button></form>"#.into())
}

async fn sign_in(State(site): State<Arc<Practice>>, Form(given): Form<HashMap<String, String>>) -> Response {
    let is = |key: &str, want: &str| given.get(key).is_some_and(|v| v == want);
    if !(is("user", USER) && is("password", PASSWORD)) {
        return Redirect::to("/sign-in").into_response();
    }
    let who = uuid::Uuid::new_v4().to_string();
    let next = match lock(&site.quirks).code.is_some() {
        true => {
            lock(&site.owing).insert(who.clone());
            "/code"
        }
        false => {
            lock(&site.signed_in).insert(who.clone());
            "/sign-in"
        }
    };
    ([(SET_COOKIE, format!("practice={who}; HttpOnly; Path=/"))], Redirect::to(next)).into_response()
}

async fn code_page() -> Html<String> {
    page("Check your phone", r#"<form method="post"><label>One-time code <input name="code"></label><button>Continue</button></form>"#.into())
}

async fn code(State(site): State<Arc<Practice>>, headers: HeaderMap, Form(given): Form<HashMap<String, String>>) -> Response {
    let right = given.get("code").is_some_and(|c| lock(&site.quirks).code.as_ref() == Some(c));
    let who = site.who(&headers).filter(|who| lock(&site.owing).contains(who));
    match who.filter(|_| right) {
        Some(who) => {
            lock(&site.signed_in).insert(who);
            Redirect::to("/sign-in").into_response()
        }
        None => Redirect::to("/code").into_response(),
    }
}

async fn policy_page(State(site): State<Arc<Practice>>, Path(number): Path<String>, headers: HeaderMap) -> Response {
    if !site.is_in(&headers) {
        return Redirect::to("/sign-in").into_response();
    }
    let Some(policy) = policies().into_iter().find(|p| p.number == number) else {
        return page("No such policy", String::new()).into_response();
    };
    let link = |kind: &str, text: &str| format!(r#"<p><a href="/policies/{}/{kind}">{text}</a></p>"#, policy.number);
    let links = [link("add_vehicle", "Add a vehicle"), link("remove_vehicle", "Remove a vehicle"), link("change_address", "Change the address")].concat();
    page(&format!("Policy {}", policy.number), format!("<p>{} · {}</p>{links}", escape(&policy.client), policy.line)).into_response()
}

async fn form_page(State(site): State<Arc<Practice>>, Path((number, kind)): Path<(String, String)>, headers: HeaderMap) -> Response {
    if !site.is_in(&headers) {
        return Redirect::to("/sign-in").into_response();
    }
    let input = |label: &str, name: &str, kind: &str| format!(r#"<label>{label} <input name="{name}" type="{kind}"></label>"#);
    let fields = match kind.as_str() {
        "add_vehicle" => [
            input("Model year", "year", "text"),
            input("Make", "make", "text"),
            input("Model", "model", "text"),
            input("VIN", "vin", "text"),
            r#"<label>Vehicle class <select name="class"><option value="">Choose</option><option>Private passenger</option><option>Light truck</option><option>Heavy truck</option><option>Trailer</option></select></label>"#.into(),
            input("Garaging address", "garage", "text"),
            r#"<label>Collision deductible <select name="collision"><option>None</option><option value="500">$500</option><option value="1000">$1,000</option></select></label>"#.into(),
            input("Effective date", "effective", "date"),
            r#"<label><input type="checkbox" name="lienholder"> Add a lienholder</label>"#.into(),
        ]
        .concat(),
        "remove_vehicle" => input("VIN", "vin", "text") + &input("Effective date", "effective", "text"),
        "change_address" => input("New mailing address", "address", "text") + &input("Effective date", "effective", "date"),
        _ => return page("No such form", String::new()).into_response(),
    };
    let script = if lock(&site.quirks).eager { "document.forms[0].addEventListener('input', () => document.forms[0].submit());" } else { "" };
    page(&format!("Change policy {number}"), format!(r#"<form method="post">{fields}<button>Submit change</button></form><script>{script}</script>"#)).into_response()
}

async fn take(State(site): State<Arc<Practice>>, Path((number, kind)): Path<(String, String)>, headers: HeaderMap, Form(given): Form<BTreeMap<String, String>>) -> Response {
    if !site.is_in(&headers) {
        return Redirect::to("/sign-in").into_response();
    }
    let count = {
        let mut taken = lock(&site.taken);
        taken.push(given.into_iter().chain([("policy".to_string(), number), ("kind".to_string(), kind)]).collect());
        taken.len()
    };
    if lock(&site.quirks).hang_up {
        let cut = futures::stream::iter([Err::<axum::body::Bytes, _>(std::io::Error::from(std::io::ErrorKind::ConnectionReset))]);
        return ([(CONTENT_LENGTH, "5000")], axum::body::Body::from_stream(cut)).into_response();
    }
    page("Change received", format!("<p>Confirmation number: PM-{}</p><p>Status: In force</p>", 20480 + count)).into_response()
}

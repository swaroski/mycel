use std::sync::Arc;

use axum::Json;
use axum::extract::{Path, State};
use axum::http::{StatusCode, header};
use axum::response::{IntoResponse, Response};
use base64::Engine as _;
use serde::Deserialize;
use serde_json::{Value, json};

use super::objectives::AttachmentBody;
use crate::solvers;
use crate::state::AppState;

#[derive(Deserialize)]
pub struct CreateSolve {
    pub solver: String,
    /// `objective`, `datasets` (role to file name, or to a list of them),
    /// `constraints`, `parameters` and `seed`, as in a problem file.
    pub problem: Value,
    #[serde(default)]
    pub files: Vec<AttachmentBody>,
}

pub async fn solvers(State(state): State<Arc<AppState>>) -> Response {
    let found = state.solvers.as_ref();
    Json(json!({ "installed": found.is_some(), "solvers": found.map(|s| s.list()).unwrap_or_default(), "packs": found.map(|s| s.packs()).unwrap_or_default() })).into_response()
}

/// The agents and tools that were installed. They hold no code.
pub async fn packages(State(state): State<Arc<AppState>>) -> Response {
    Json(state.solvers.as_ref().map(|s| s.packages()).unwrap_or_default()).into_response()
}

pub async fn create(State(state): State<Arc<AppState>>, Json(body): Json<CreateSolve>) -> Response {
    let mut files = Vec::new();
    for file in body.files {
        match base64::engine::general_purpose::STANDARD.decode(&file.content) {
            Ok(content) => files.push((file.name, content)),
            Err(_) => return (StatusCode::BAD_REQUEST, format!("{} is not base64", file.name)).into_response(),
        }
    }
    match solvers::start(&state, solvers::Request { solver: body.solver, problem: body.problem, files }).await {
        Ok(id) => (StatusCode::ACCEPTED, Json(json!({ "id": id, "status": "running" }))).into_response(),
        Err(why) => (StatusCode::BAD_REQUEST, why).into_response(),
    }
}

pub async fn list(State(state): State<Arc<AppState>>) -> Response {
    match solvers::recent(&state).await {
        Ok(rows) => Json(rows).into_response(),
        Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response(),
    }
}

pub async fn get_one(State(state): State<Arc<AppState>>, Path(id): Path<String>) -> Response {
    match solvers::get(&state, id).await {
        Ok(Some(solve)) => Json(solve).into_response(),
        Ok(None) => (StatusCode::NOT_FOUND, "no solve has that id").into_response(),
        Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response(),
    }
}

fn reply(done: Result<Value, String>) -> Response {
    match done {
        Ok(value) => Json(value).into_response(),
        Err(why) => (StatusCode::CONFLICT, why).into_response(),
    }
}

/// The solver's own example, in the shape `create` takes.
pub async fn example(State(state): State<Arc<AppState>>, Path(name): Path<String>) -> Response {
    reply(solvers::example(&state, &name).await)
}

/// What a solve was given, in the shape `create` takes.
pub async fn request(State(state): State<Arc<AppState>>, Path(id): Path<String>) -> Response {
    reply(solvers::request(&state, &id).await)
}

pub async fn verify(State(state): State<Arc<AppState>>, Path(id): Path<String>) -> Response {
    reply(solvers::again(&state, &id, "verify").await)
}

pub async fn replay(State(state): State<Arc<AppState>>, Path(id): Path<String>) -> Response {
    reply(solvers::again(&state, &id, "replay").await)
}

pub async fn sensitivity(State(state): State<Arc<AppState>>, Path(id): Path<String>) -> Response {
    reply(solvers::sensitivity(&state, &id).await)
}

pub async fn facts(State(state): State<Arc<AppState>>, Path(id): Path<String>) -> Response {
    reply(solvers::what_if(&state, &id, None).await)
}

pub async fn what_if(State(state): State<Arc<AppState>>, Path(id): Path<String>, Json(scenarios): Json<solvers::Scenarios>) -> Response {
    let long = |text: &String| text.chars().count() > 300;
    if scenarios.is_empty() || scenarios.len() > 200 || scenarios.iter().any(|(name, changes)| long(name) || changes.is_empty() || changes.len() > 20 || changes.iter().any(long)) {
        return (StatusCode::BAD_REQUEST, "send 1 to 200 scenarios with 1 to 20 changes each").into_response();
    }
    reply(solvers::what_if(&state, &id, Some(&scenarios)).await)
}

pub async fn lessons(State(state): State<Arc<AppState>>) -> Response {
    reply(solvers::lessons(&state).await)
}

#[derive(Deserialize)]
pub struct Described {
    pub text: String,
}

/// Names the solvers and limits for a problem described in plain words.
pub async fn draft(State(state): State<Arc<AppState>>, Json(body): Json<Described>) -> Response {
    let text = body.text.trim();
    if text.is_empty() || text.chars().count() > 2000 {
        return (StatusCode::BAD_REQUEST, "a description is 1 to 2,000 characters").into_response();
    }
    match solvers::draft(&state, text).await {
        Ok(draft) => Json(draft).into_response(),
        Err(why) => (StatusCode::CONFLICT, why).into_response(),
    }
}

#[derive(Deserialize)]
pub struct Watched {
    pub solve: String,
    pub name: String,
}

pub async fn watch(State(state): State<Arc<AppState>>, Json(body): Json<Watched>) -> Response {
    if body.name.trim().is_empty() || body.name.chars().count() > 100 {
        return (StatusCode::BAD_REQUEST, "a name is 1 to 100 characters").into_response();
    }
    reply(crate::watch::create(&state, &body.solve, body.name.trim()).await)
}

pub async fn watches(State(state): State<Arc<AppState>>) -> Response {
    reply(crate::watch::list(&state).await.map(Value::from).map_err(|e| e.to_string()))
}

pub async fn watch_history(State(state): State<Arc<AppState>>, Path(id): Path<String>) -> Response {
    reply(crate::watch::history(&state, &id).await)
}

pub async fn unwatch(State(state): State<Arc<AppState>>, Path(id): Path<String>) -> Response {
    reply(crate::watch::delete(&state, &id).await.map(|()| Value::Null))
}

#[derive(Deserialize)]
pub struct Seen {
    pub plan: String,
}

/// Puts the plan a person looked at in force.
pub async fn accept(State(state): State<Arc<AppState>>, Path(id): Path<String>, Json(body): Json<Seen>) -> Response {
    reply(crate::watch::accept(&state, &id, &body.plan).await.map(|()| Value::Null))
}

/// New facts for a watched plan, from another system. It carries no access
/// token: the watch's own token is what lets it in, and it opens nothing else.
pub async fn event(State(state): State<Arc<AppState>>, Path(id): Path<String>, headers: axum::http::HeaderMap, raw: axum::body::Bytes) -> Response {
    let token = headers.get(header::AUTHORIZATION).and_then(|v| v.to_str().ok()).and_then(|v| v.strip_prefix("Bearer ")).unwrap_or_default();
    match crate::watch::opens(&state, &id, token).await {
        Ok(true) => {}
        Ok(false) => return (StatusCode::UNAUTHORIZED, "send this watch's token as Authorization: Bearer").into_response(),
        Err(e) => return (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response(),
    }
    let Some(event) = serde_json::from_slice::<Value>(&raw).ok().filter(Value::is_object) else {
        return (StatusCode::BAD_REQUEST, "send a JSON object with tables, add, changes or constraints").into_response();
    };
    match crate::watch::event(&state, &id, event).await {
        Ok(solve) => (StatusCode::ACCEPTED, Json(json!({ "id": solve }))).into_response(),
        Err(why) if why.starts_with("busy") => (StatusCode::TOO_MANY_REQUESTS, why).into_response(),
        Err(why) => (StatusCode::CONFLICT, why).into_response(),
    }
}

/// Starts the search for a solver that does not exist yet.
pub async fn discover(State(state): State<Arc<AppState>>, Json(body): Json<crate::discover::Asked>) -> Response {
    let said: usize = body.answers.iter().flatten().map(|a| a.question.len() + a.answer.len()).sum();
    if body.text.trim().is_empty() || body.text.chars().count() > 4000 || said > 16 * 1024 {
        return (StatusCode::BAD_REQUEST, "a question is 1 to 4,000 characters, and the answers at most 16 KB").into_response();
    }
    match solvers::discover(&state, body).await {
        Ok(id) => (StatusCode::ACCEPTED, Json(json!({ "id": id, "status": "running" }))).into_response(),
        Err(why) => (StatusCode::CONFLICT, why).into_response(),
    }
}

/// Lets solvers compete on changed versions of a problem that was solved.
pub async fn challenge(State(state): State<Arc<AppState>>, Json(body): Json<crate::challenge::Asked>) -> Response {
    let title = body.title.trim().chars().count();
    if title == 0 || title > 200 || body.goal.is_empty() || body.goal.len() > 100 || !["lower", "higher"].contains(&body.better.as_str()) {
        return (StatusCode::BAD_REQUEST, "a challenge needs a title of 1 to 200 characters, a goal, and lower or higher").into_response();
    }
    reply(crate::challenge::create(&state, &body).await.map(|id| json!({ "id": id })))
}

pub async fn public_problem(State(state): State<Arc<AppState>>, Path(id): Path<String>) -> Response {
    file(crate::challenge::public(&state, &id).await, "application/gzip", "challenge.tar.gz")
}

pub async fn challenges(State(state): State<Arc<AppState>>) -> Response {
    reply(crate::challenge::list(&state).await.map(Value::from))
}

pub async fn end_challenge(State(state): State<Arc<AppState>>, Path(id): Path<String>) -> Response {
    reply(crate::challenge::delete(&state, &id).await.map(|()| Value::Null))
}

#[derive(Deserialize)]
pub struct Entrant {
    pub solver: String,
}

pub async fn enter(State(state): State<Arc<AppState>>, Path(id): Path<String>, Json(body): Json<Entrant>) -> Response {
    reply(crate::challenge::enter(&state, &id, &body.solver).await)
}

/// Has the language model invent a method for a challenge.
pub async fn evolve(State(state): State<Arc<AppState>>, Path(id): Path<String>) -> Response {
    match crate::challenge::evolve(&state, &id).await {
        Ok(id) => (StatusCode::ACCEPTED, Json(json!({ "id": id, "status": "running" }))).into_response(),
        Err(why) => (StatusCode::CONFLICT, why).into_response(),
    }
}

/// Starts a solve that reads what the agents here have done.
pub async fn review_agents(State(state): State<Arc<AppState>>) -> Response {
    match solvers::review_agents(&state).await {
        Ok(id) => (StatusCode::ACCEPTED, Json(json!({ "id": id, "status": "running" }))).into_response(),
        Err(why) => (StatusCode::CONFLICT, why).into_response(),
    }
}

/// Always as a file to save, so that nothing in it runs on this server's address.
fn file(made: Result<Vec<u8>, String>, kind: &str, name: &str) -> Response {
    match made {
        Ok(bytes) => ([(header::CONTENT_TYPE, kind.to_string()), (header::CONTENT_DISPOSITION, format!("attachment; filename=\"{name}\""))], bytes).into_response(),
        Err(why) => (StatusCode::CONFLICT, why).into_response(),
    }
}

pub async fn bundle(State(state): State<Arc<AppState>>, Path(id): Path<String>) -> Response {
    file(solvers::bundle(&state, &id).await, "application/gzip", &format!("solve-{id}.tar.gz"))
}

pub async fn report(State(state): State<Arc<AppState>>, Path(id): Path<String>) -> Response {
    file(solvers::report(&state, &id).await, "text/html; charset=utf-8", &format!("solve-{id}.html"))
}

pub async fn notebook(State(state): State<Arc<AppState>>, Path(id): Path<String>) -> Response {
    file(solvers::notebook(&state, &id).await, "application/x-ipynb+json", &format!("solve-{id}.ipynb"))
}

pub async fn cancel(State(state): State<Arc<AppState>>, Path(id): Path<String>) -> Response {
    match solvers::cancel(&state, &id).await {
        Ok(true) => StatusCode::NO_CONTENT.into_response(),
        Ok(false) => (StatusCode::NOT_FOUND, "that solve is not running").into_response(),
        Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response(),
    }
}

pub async fn remove(State(state): State<Arc<AppState>>, Path(id): Path<String>) -> Response {
    match solvers::delete(&state, &id).await {
        Ok(()) => StatusCode::NO_CONTENT.into_response(),
        Err(why) => (StatusCode::CONFLICT, why).into_response(),
    }
}

/// Saves a solver made of other solvers. `mycel flow` takes the same definition.
pub async fn save_flow(State(state): State<Arc<AppState>>, Path(name): Path<String>, Json(definition): Json<serde_json::Value>) -> Response {
    changed(solvers::change(&state, &name, solvers::Change::Flow(&definition)).await)
}

pub async fn remove_saved(State(state): State<Arc<AppState>>, Path(name): Path<String>) -> Response {
    changed(solvers::change(&state, &name, solvers::Change::Removed).await)
}

/// Saves a solver with its code, in the shape `source` gives.
pub async fn save_written(State(state): State<Arc<AppState>>, Path(name): Path<String>, Json(definition): Json<serde_json::Value>) -> Response {
    changed(solvers::change(&state, &name, solvers::Change::Written(&definition)).await)
}

pub async fn source(State(state): State<Arc<AppState>>, Path(name): Path<String>) -> Response {
    reply(solvers::source(&state, &name).await)
}

fn changed(done: Result<(), String>) -> Response {
    match done {
        Ok(()) => StatusCode::NO_CONTENT.into_response(),
        Err(why) => (StatusCode::BAD_REQUEST, why).into_response(),
    }
}

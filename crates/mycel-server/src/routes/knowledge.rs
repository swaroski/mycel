use std::sync::Arc;

use axum::Json;
use axum::extract::{Path, Query, State};
use axum::http::StatusCode;
use axum::response::IntoResponse;
use chrono::Utc;
use serde::{Deserialize, Serialize};
use uuid::Uuid;

use crate::state::AppState;

#[derive(Deserialize)]
pub struct CreateNote {
    pub title: String,
    pub content: String,
    /// The only project whose objectives get this note. None: all of them.
    #[serde(default)]
    pub project: Option<String>,
}

#[derive(Serialize)]
pub struct Note {
    pub id: String,
    pub title: String,
    pub content: String,
    pub created_at: String,
    pub project: Option<String>,
}

#[derive(Deserialize)]
pub struct SearchQuery {
    #[serde(default)]
    pub q: String,
}

pub async fn create(
    State(state): State<Arc<AppState>>,
    Json(body): Json<CreateNote>,
) -> impl IntoResponse {
    if body.title.trim().is_empty() {
        return (StatusCode::BAD_REQUEST, "title must not be empty").into_response();
    }
    let project = match super::objectives::project_name(body.project) {
        Ok(project) => project,
        Err(why) => return (StatusCode::BAD_REQUEST, why).into_response(),
    };
    let id = Uuid::now_v7().to_string();
    let created_at = Utc::now().to_rfc3339();
    let (id2, title2, content2, created_at2) = (id.clone(), body.title, body.content, created_at);
    let result = state
        .db
        .run(move |conn| {
            conn.execute(
                "INSERT INTO knowledge (id, title, content, created_at, project) VALUES (?1, ?2, ?3, ?4, ?5)",
                rusqlite::params![id2, title2, content2, created_at2, project],
            )
        })
        .await;
    match result {
        Ok(_) => Json(serde_json::json!({ "id": id })).into_response(),
        Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response(),
    }
}

pub async fn list(
    State(state): State<Arc<AppState>>,
    Query(query): Query<SearchQuery>,
) -> impl IntoResponse {
    let pattern = format!("%{}%", query.q);
    let rows = state
        .db
        .run(move |conn| {
            let mut stmt = conn.prepare(
                "SELECT id, title, content, created_at, project FROM knowledge \
                 WHERE title LIKE ?1 OR content LIKE ?1 ORDER BY created_at DESC",
            )?;
            let rows = stmt
                .query_map([&pattern], |r| {
                    Ok(Note {
                        id: r.get(0)?,
                        title: r.get(1)?,
                        content: r.get(2)?,
                        created_at: r.get(3)?,
                        project: r.get(4)?,
                    })
                })?
                .collect::<Result<Vec<_>, _>>()?;
            Ok(rows)
        })
        .await;
    match rows {
        Ok(rows) => Json(rows).into_response(),
        Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response(),
    }
}

pub async fn delete(State(state): State<Arc<AppState>>, Path(id): Path<String>) -> impl IntoResponse {
    let id2 = id.clone();
    let result = state
        .db
        .run(move |conn| conn.execute("DELETE FROM knowledge WHERE id = ?1", [&id2]))
        .await;
    match result {
        Ok(1) => StatusCode::NO_CONTENT.into_response(),
        Ok(_) => (StatusCode::NOT_FOUND, "no such note").into_response(),
        Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()).into_response(),
    }
}

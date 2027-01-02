use std::sync::Arc;

use mycel_server::provider::{self, EchoProvider, ModelProvider};
use mycel_server::{auth, build_app, open_db, routes, scheduler};
use tower_http::services::{ServeDir, ServeFile};
use tower_http::trace::TraceLayer;

#[tokio::main]
async fn main() -> anyhow::Result<()> {
    tracing_subscriber::fmt::init();

    // `mycel-server runner` is the small program that gives one machine to agents' terminals.
    if std::env::args().nth(1).as_deref() == Some("runner") {
        return mycel_server::runner::serve().await;
    }

    // Checked before anything opens: an API without a token never leaves loopback.
    let addr = std::env::var("MYCEL_ADDR").unwrap_or_else(|_| "127.0.0.1:4000".into());
    let token = std::env::var("MYCEL_TOKEN").ok().filter(|t| !t.is_empty());
    auth::check_exposure(&addr, token.as_deref())?;

    let db_path = std::env::var("MYCEL_DB").unwrap_or_else(|_| "mycel.db".into());
    let db = open_db(&db_path)?;

    // An explicitly chosen model that cannot be configured is an error. Only
    // an unconfigured server falls back to the echo provider.
    let provider: Arc<dyn ModelProvider> = match provider::from_env()? {
        Some(p) => p,
        None => {
            tracing::warn!("no model configured; using the echo provider (no real model calls)");
            Arc::new(EchoProvider)
        }
    };
    tracing::info!("model provider: {}", provider.name());

    let state = build_app(db, provider).await?;
    match &state.sandbox {
        mycel_server::tool::Sandbox::Bubblewrap => tracing::info!("agent commands run in a bubblewrap sandbox"),
        mycel_server::tool::Sandbox::None => tracing::warn!("MYCEL_SANDBOX=none: agent commands run as this user, without isolation, and each one waits for approval"),
        mycel_server::tool::Sandbox::Unavailable(why) => tracing::warn!("the terminal tool is off: {why}"),
    }
    match &state.solvers {
        Some(solvers) => tracing::info!("{} solvers are installed", solvers.list().len()),
        None => tracing::info!("no solvers: python3 does not have the mycel package. Set MYCEL_PYTHON to one that does"),
    }
    scheduler::spawn(state.clone());
    tracing::info!("grants are signed with this public key (a runner's MYCEL_TRUST_KEY): {}", state.authority.public_key());
    let web_dir = std::env::var("MYCEL_WEB_DIR").unwrap_or_else(|_| "web/dist".into());

    tracing::info!("this organization is {} to its partners", mycel_server::state::org());
    let returning = routes::returning(state.clone());
    let app = auth::protect_shared(routes::router(state.clone()), token, state.clone())
        .merge(routes::connector(state.clone()))
        .merge(routes::federation(state))
        // The web app routes in the browser, so unknown paths get index.html.
        .fallback_service(
            ServeDir::new(&web_dir).fallback(ServeFile::new(format!("{web_dir}/index.html"))),
        )
        // No CORS layer: the web app is served from this origin, and without one a
        // page on another site cannot call this API from the user's browser.
        .layer(TraceLayer::new_for_http())
        // Added after the log, because this address carries a one-time code.
        .merge(returning);

    let listener = tokio::net::TcpListener::bind(&addr).await?;
    tracing::info!("mycel-server listening on {addr}");
    axum::serve(listener, app).await?;
    Ok(())
}

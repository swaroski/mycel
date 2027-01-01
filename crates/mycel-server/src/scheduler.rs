//! Polls `automations` on a fixed tick and submits an objective through the
//! same `orchestrate::submit` path the HTTP API uses when one is due.

use std::sync::Arc;
use std::time::Duration;

use chrono::{DateTime, Utc};

use crate::orchestrate;
use crate::state::AppState;

const TICK: Duration = Duration::from_secs(5);
/// How many ticks lie between two looks at the dates of open problems: ten minutes.
const DATES: u32 = 120;

pub fn spawn(state: Arc<AppState>) {
    tokio::spawn(async move {
        for n in 0u32.. {
            if n % DATES == 0
                && let Err(e) = crate::problems::remind(&state).await
            {
                tracing::warn!(error = %e, "could not look at the dates of problems");
            }
            if let Err(e) = tick(&state).await {
                tracing::warn!(error = %e, "automation tick failed");
            }
            tokio::time::sleep(TICK).await;
        }
    });
}

async fn tick(state: &Arc<AppState>) -> anyhow::Result<()> {
    // Stopped: leave last_run_at alone so due automations run after a resume.
    if state.is_stopped() {
        return Ok(());
    }
    let rows: Vec<(String, String, i64, Option<String>)> = state
        .db
        .run(|conn| {
            let mut stmt = conn.prepare(
                "SELECT id, objective, interval_seconds, last_run_at FROM automations WHERE enabled = 1",
            )?;
            stmt.query_map([], |r| {
                Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?))
            })?
            .collect::<Result<Vec<_>, _>>()
        })
        .await?;

    let now = Utc::now();
    for (id, objective, interval_seconds, last_run_at) in rows {
        let due = match &last_run_at {
            None => true,
            Some(ts) => {
                let last: DateTime<Utc> = DateTime::parse_from_rfc3339(ts)?.with_timezone(&Utc);
                (now - last).num_seconds() >= interval_seconds
            }
        };
        if !due {
            continue;
        }

        // Submit first: a run refused here (the stop switch can land
        // mid-tick) stays due instead of being marked as done and skipped.
        orchestrate::submit(state, objective, false, false, false).await?;

        let now_str = now.to_rfc3339();
        let id_for_update = id.clone();
        state
            .db
            .run(move |conn| {
                conn.execute(
                    "UPDATE automations SET last_run_at = ?1 WHERE id = ?2",
                    rusqlite::params![now_str, id_for_update],
                )
            })
            .await?;
    }
    Ok(())
}

//! A tiny async wrapper around a synchronous `rusqlite::Connection`: every
//! call runs on the blocking pool so SQLite I/O never stalls the async
//! runtime. One connection is enough at this scale (single-process,
//! low-concurrency vertical slice); a busier deployment would use a pool.

use std::sync::{Arc, Mutex};
use std::time::Duration;

use rusqlite::Connection;

#[derive(Debug, Clone)]
pub struct Db {
    conn: Arc<Mutex<Connection>>,
    file: Option<String>,
}

/// Applied in order, once each; `_schema_applied.id` is the 1-based index.
const MIGRATIONS: [&str; 22] = [
    include_str!("../migrations/0001_init.sql"),
    include_str!("../migrations/0002_approval_command.sql"),
    include_str!("../migrations/0003_backfill_tables.sql"),
    include_str!("../migrations/0004_durable_runtime.sql"),
    include_str!("../migrations/0005_mail.sql"),
    include_str!("../migrations/0006_projects.sql"),
    include_str!("../migrations/0007_integrations.sql"),
    include_str!("../migrations/0008_integration_kinds.sql"),
    include_str!("../migrations/0009_partners.sql"),
    include_str!("../migrations/0010_integration_tools.sql"),
    include_str!("../migrations/0011_solves.sql"),
    include_str!("../migrations/0012_changes.sql"),
    include_str!("../migrations/0013_rules.sql"),
    include_str!("../migrations/0014_access_keys.sql"),
    include_str!("../migrations/0015_sign_ins.sql"),
    include_str!("../migrations/0016_connectors.sql"),
    include_str!("../migrations/0017_continue.sql"),
    include_str!("../migrations/0018_watches.sql"),
    include_str!("../migrations/0019_watch_events.sql"),
    include_str!("../migrations/0020_problems.sql"),
    include_str!("../migrations/0021_business_map.sql"),
    include_str!("../migrations/0022_people.sql"),
];

impl Db {
    pub fn open(path: &str) -> anyhow::Result<Self> {
        let mut conn = Connection::open(path)?;
        conn.pragma_update(None, "journal_mode", "WAL")?;
        // The audit log writes to this file on its own connection, so a
        // write here may have to wait for it instead of failing at once.
        conn.busy_timeout(Duration::from_secs(5))?;
        // A transaction that reads first and writes later fails at once, without
        // that wait, if the audit log wrote in between. So each takes its turn to
        // write at the start.
        conn.set_transaction_behavior(rusqlite::TransactionBehavior::Immediate);
        conn.execute_batch(
            "CREATE TABLE IF NOT EXISTS _schema_applied (id INTEGER PRIMARY KEY);",
        )?;
        for (id, sql) in (1i64..).zip(MIGRATIONS) {
            let applied: i64 = conn.query_row(
                "SELECT COUNT(*) FROM _schema_applied WHERE id = ?1",
                [id],
                |r| r.get(0),
            )?;
            if applied == 0 {
                conn.execute_batch(sql)?;
                conn.execute("INSERT INTO _schema_applied (id) VALUES (?1)", [id])?;
            }
        }
        Ok(Self {
            conn: Arc::new(Mutex::new(conn)),
            file: (path != ":memory:").then(|| path.to_string()),
        })
    }

    /// The database file, or `None` for an in-memory database.
    pub fn file(&self) -> Option<&str> {
        self.file.as_deref()
    }

    /// Runs `f` against the connection on the blocking pool.
    pub async fn run<T, F>(&self, f: F) -> anyhow::Result<T>
    where
        T: Send + 'static,
        F: FnOnce(&Connection) -> rusqlite::Result<T> + Send + 'static,
    {
        let conn = self.conn.clone();
        tokio::task::spawn_blocking(move || {
            let conn = conn.lock().expect("sqlite connection mutex poisoned");
            f(&conn)
        })
        .await?
        .map_err(anyhow::Error::from)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn a_write_from_elsewhere_cannot_break_a_transaction_that_read_first() {
        let path = std::env::temp_dir().join(format!("mycel-db-{}.db", uuid::Uuid::new_v4()));
        let db = Db::open(path.to_str().unwrap()).unwrap();
        let other = Connection::open(&path).unwrap();
        other.busy_timeout(Duration::ZERO).unwrap();
        other.execute_batch("CREATE TABLE t (n INTEGER); INSERT INTO t VALUES (1);").unwrap();
        db.run(move |conn| {
            let tx = conn.unchecked_transaction()?;
            let n: i64 = tx.query_row("SELECT n FROM t", [], |r| r.get(0))?;
            assert!(other.execute("UPDATE t SET n = 5", []).is_err(), "the other one waits for its turn");
            tx.execute("UPDATE t SET n = ?1", [n + 1])?;
            tx.commit()
        })
        .await
        .unwrap();
        std::fs::remove_file(path).unwrap();
    }
}

//! Durable task state.
//!
//! This is the authoritative record of a task's progress — not an LLM's
//! context window, which can be truncated, summarized or lost on restart.
//! A runtime persists `TaskState` after every state-relevant event and
//! restores it on crash recovery.

use chrono::{DateTime, Utc};
use mycel_core::AgentId;
use serde::{Deserialize, Serialize};
use uuid::Uuid;

use crate::lifecycle::AgentState;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(transparent)]
pub struct TaskId(pub Uuid);

impl TaskId {
    pub fn new() -> Self {
        Self(Uuid::new_v4())
    }
}

impl Default for TaskId {
    fn default() -> Self {
        Self::new()
    }
}

/// A checkpoint captures everything needed to resume a task after a crash
/// without re-running already-completed side effects. `data` is an opaque,
/// caller-defined payload (e.g. completed step IDs, partial results) — this
/// crate does not interpret it.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Checkpoint {
    pub sequence: u64,
    pub created_at: DateTime<Utc>,
    pub data: serde_json::Value,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TaskState {
    pub id: TaskId,
    pub owning_agent: AgentId,
    pub objective: String,
    pub status: AgentState,
    pub created_at: DateTime<Utc>,
    pub updated_at: DateTime<Utc>,
    pub last_checkpoint: Option<Checkpoint>,
}

impl TaskState {
    pub fn new(owning_agent: AgentId, objective: String, now: DateTime<Utc>) -> Self {
        Self {
            id: TaskId::new(),
            owning_agent,
            objective,
            status: AgentState::Created,
            created_at: now,
            updated_at: now,
            last_checkpoint: None,
        }
    }

    pub fn checkpoint(&mut self, data: serde_json::Value, now: DateTime<Utc>) {
        let sequence = self.last_checkpoint.as_ref().map_or(0, |c| c.sequence + 1);
        self.last_checkpoint = Some(Checkpoint {
            sequence,
            created_at: now,
            data,
        });
        self.updated_at = now;
    }

    /// Restores from the most recent checkpoint, if any. Idempotent: calling
    /// this twice in a row (e.g. after a duplicate recovery trigger) is safe
    /// since it only reads `last_checkpoint`, never mutates based on it.
    pub fn resume_data(&self) -> Option<&serde_json::Value> {
        self.last_checkpoint.as_ref().map(|c| &c.data)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn agent() -> AgentId {
        AgentId::parse("spiffe://xyz.com/agents/founder-1").unwrap()
    }

    #[test]
    fn checkpoint_sequence_increments_and_resume_data_round_trips() {
        let now = Utc::now();
        let mut task = TaskState::new(agent(), "discover a profitable niche".into(), now);
        assert!(task.resume_data().is_none());

        task.checkpoint(json!({"step": "researched_market"}), now);
        assert_eq!(task.last_checkpoint.as_ref().unwrap().sequence, 0);

        task.checkpoint(json!({"step": "validated_demand"}), now);
        assert_eq!(task.last_checkpoint.as_ref().unwrap().sequence, 1);
        assert_eq!(
            task.resume_data().unwrap(),
            &json!({"step": "validated_demand"})
        );
    }

    #[test]
    fn survives_serde_round_trip_for_crash_recovery() {
        let now = Utc::now();
        let mut task = TaskState::new(agent(), "obj".into(), now);
        task.checkpoint(json!({"k": "v"}), now);

        let encoded = serde_json::to_string(&task).unwrap();
        let decoded: TaskState = serde_json::from_str(&encoded).unwrap();
        assert_eq!(decoded.id, task.id);
        assert_eq!(decoded.resume_data(), task.resume_data());
    }
}

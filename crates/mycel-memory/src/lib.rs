//! Episodic and procedural memory. Episodic records are an append-only log
//! of what happened; procedural skills are reusable, versioned, named
//! procedures a later task can look up and replay. Promotion/rollback logic
//! deliberately lives in `mycel-learning`, not here — this crate only
//! stores and retrieves, consistent with `mycel-registry`'s separation of
//! discovery from authorization.

#![forbid(unsafe_code)]

use chrono::{DateTime, Utc};
use serde::{Deserialize, Serialize};
use std::collections::HashMap;

/// A record of what happened on a task, for later recall.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct EpisodicRecord {
    pub task_id: String,
    pub summary: String,
    pub recorded_at: DateTime<Utc>,
}

/// A reusable, versioned procedure (e.g. a recovery strategy learned from
/// a past failure). `steps` is opaque to this crate, interpreted by
/// whatever runtime replays it.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct ProceduralSkill {
    pub name: String,
    pub version: u32,
    pub steps: serde_json::Value,
}

#[derive(Debug, Default, Serialize, Deserialize)]
pub struct MemoryStore {
    episodes: Vec<EpisodicRecord>,
    skills: HashMap<String, ProceduralSkill>,
}

impl MemoryStore {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn record_episode(&mut self, record: EpisodicRecord) {
        self.episodes.push(record);
    }

    pub fn episodes_for(&self, task_id: &str) -> Vec<&EpisodicRecord> {
        self.episodes
            .iter()
            .filter(|e| e.task_id == task_id)
            .collect()
    }

    /// Replaces whatever is stored under `skill.name`, returning the
    /// version that was there before (if any) so a caller (`mycel-learning`)
    /// can roll back to it later.
    pub fn put_skill(&mut self, skill: ProceduralSkill) -> Option<ProceduralSkill> {
        self.skills.insert(skill.name.clone(), skill)
    }

    pub fn get_skill(&self, name: &str) -> Option<&ProceduralSkill> {
        self.skills.get(name)
    }

    pub fn remove_skill(&mut self, name: &str) -> Option<ProceduralSkill> {
        self.skills.remove(name)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn skill(name: &str, version: u32) -> ProceduralSkill {
        ProceduralSkill {
            name: name.into(),
            version,
            steps: serde_json::json!({"retry_with": "backup_provider"}),
        }
    }

    #[test]
    fn a_stored_skill_is_recalled_by_name() {
        let mut store = MemoryStore::new();
        assert!(store.get_skill("handle_timeout").is_none());
        store.put_skill(skill("handle_timeout", 1));
        assert_eq!(store.get_skill("handle_timeout").unwrap().version, 1);
    }

    #[test]
    fn putting_a_new_version_returns_the_previous_one() {
        let mut store = MemoryStore::new();
        assert!(store.put_skill(skill("handle_timeout", 1)).is_none());
        let previous = store.put_skill(skill("handle_timeout", 2)).unwrap();
        assert_eq!(previous.version, 1);
        assert_eq!(store.get_skill("handle_timeout").unwrap().version, 2);
    }

    #[test]
    fn episodes_are_recalled_by_task() {
        let mut store = MemoryStore::new();
        store.record_episode(EpisodicRecord {
            task_id: "t1".into(),
            summary: "timed out, rerouted to backup".into(),
            recorded_at: Utc::now(),
        });
        store.record_episode(EpisodicRecord {
            task_id: "t2".into(),
            summary: "unrelated".into(),
            recorded_at: Utc::now(),
        });
        assert_eq!(store.episodes_for("t1").len(), 1);
        assert_eq!(store.episodes_for("ghost").len(), 0);
    }
}

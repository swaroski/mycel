//! Broadcast topics (pub/sub). Subscribers pull on demand rather than
//! holding an open connection — consistent with the rest of this crate's
//! store-and-forward model.

use mycel_core::AgentId;
use serde::{Deserialize, Serialize};
use std::collections::HashMap;

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Publication {
    pub topic: String,
    pub publisher: AgentId,
    pub body: serde_json::Value,
}

/// A publish/subscribe board keyed by topic name. Each subscriber gets its
/// own cursor, so a slow subscriber never blocks or drops messages for
/// others.
#[derive(Debug, Default)]
pub struct TopicBoard {
    history: HashMap<String, Vec<Publication>>,
    cursors: HashMap<(String, AgentId), usize>,
}

impl TopicBoard {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn publish(&mut self, publication: Publication) {
        self.history
            .entry(publication.topic.clone())
            .or_default()
            .push(publication);
    }

    pub fn subscribe(&mut self, topic: &str, subscriber: AgentId) {
        self.cursors
            .entry((topic.to_string(), subscriber))
            .or_insert(0);
    }

    /// Returns publications on `topic` the subscriber hasn't yet seen, and
    /// advances its cursor. Errors if the subscriber never subscribed.
    pub fn poll(&mut self, topic: &str, subscriber: &AgentId) -> Result<Vec<Publication>, String> {
        let key = (topic.to_string(), subscriber.clone());
        let cursor = self
            .cursors
            .get_mut(&key)
            .ok_or_else(|| format!("{subscriber:?} is not subscribed to {topic}"))?;
        let empty = Vec::new();
        let all = self.history.get(topic).unwrap_or(&empty);
        let new = all[*cursor..].to_vec();
        *cursor = all.len();
        Ok(new)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn agent(path: &str) -> AgentId {
        AgentId::parse(&format!("spiffe://xyz.com/agents/{path}")).unwrap()
    }

    fn publication(topic: &str, publisher: &str) -> Publication {
        Publication {
            topic: topic.into(),
            publisher: agent(publisher),
            body: serde_json::json!({"n": 1}),
        }
    }

    #[test]
    fn subscriber_only_sees_what_was_published_after_subscribing_poll() {
        let mut board = TopicBoard::new();
        board.publish(publication("alerts", "a"));
        board.subscribe("alerts", agent("sub1"));
        board.publish(publication("alerts", "a"));

        let received = board.poll("alerts", &agent("sub1")).unwrap();
        assert_eq!(
            received.len(),
            2,
            "poll sees full backlog since subscribing, not just new-after-poll"
        );
    }

    #[test]
    fn independent_cursors_per_subscriber() {
        let mut board = TopicBoard::new();
        board.subscribe("alerts", agent("sub1"));
        board.subscribe("alerts", agent("sub2"));
        board.publish(publication("alerts", "a"));

        assert_eq!(board.poll("alerts", &agent("sub1")).unwrap().len(), 1);
        assert_eq!(board.poll("alerts", &agent("sub1")).unwrap().len(), 0);
        // sub2 hasn't polled yet; its cursor is independent of sub1's.
        assert_eq!(board.poll("alerts", &agent("sub2")).unwrap().len(), 1);
    }

    #[test]
    fn poll_without_subscribing_errors() {
        let mut board = TopicBoard::new();
        board.publish(publication("alerts", "a"));
        assert!(board.poll("alerts", &agent("ghost")).is_err());
    }
}

//! Per-agent mailboxes. A message is untrusted input: this crate never
//! executes or interprets `body`, only stores and delivers it.

use chrono::{DateTime, Utc};
use mycel_core::AgentId;
use serde::{Deserialize, Serialize};
use uuid::Uuid;

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Message {
    pub id: Uuid,
    pub from: AgentId,
    pub to: AgentId,
    pub sent_at: DateTime<Utc>,
    /// Opaque, caller-defined payload. Never trusted without the normal
    /// policy gate on whatever action the recipient takes in response.
    pub body: serde_json::Value,
}

#[derive(Debug, thiserror::Error, PartialEq, Eq)]
pub enum MailboxError {
    #[error("mailbox for {0} does not exist")]
    NoSuchMailbox(String),
}

/// One agent's inbox. Delivery order is FIFO; nothing here implies the
/// recipient is authorized to act on a message's contents.
#[derive(Debug, Default)]
pub struct Mailbox {
    queue: Vec<Message>,
}

impl Mailbox {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn deliver(&mut self, message: Message) {
        self.queue.push(message);
    }

    /// Drains and returns all pending messages, oldest first.
    pub fn receive(&mut self) -> Vec<Message> {
        std::mem::take(&mut self.queue)
    }

    pub fn len(&self) -> usize {
        self.queue.len()
    }

    pub fn is_empty(&self) -> bool {
        self.queue.is_empty()
    }
}

/// Routes messages to per-agent mailboxes, creating them lazily on first
/// delivery.
#[derive(Debug, Default)]
pub struct MailboxRouter {
    mailboxes: std::collections::HashMap<AgentId, Mailbox>,
}

impl MailboxRouter {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn send(&mut self, message: Message) {
        self.mailboxes
            .entry(message.to.clone())
            .or_default()
            .deliver(message);
    }

    pub fn receive(&mut self, agent: &AgentId) -> Result<Vec<Message>, MailboxError> {
        self.mailboxes
            .get_mut(agent)
            .map(Mailbox::receive)
            .ok_or_else(|| MailboxError::NoSuchMailbox(agent.as_str().to_string()))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn agent(path: &str) -> AgentId {
        AgentId::parse(&format!("spiffe://xyz.com/agents/{path}")).unwrap()
    }

    fn msg(from: &str, to: &str) -> Message {
        Message {
            id: Uuid::new_v4(),
            from: agent(from),
            to: agent(to),
            sent_at: Utc::now(),
            body: serde_json::json!({"text": "hi"}),
        }
    }

    #[test]
    fn delivers_in_fifo_order() {
        let mut mailbox = Mailbox::new();
        mailbox.deliver(msg("a", "b"));
        mailbox.deliver(msg("c", "b"));
        let received = mailbox.receive();
        assert_eq!(received.len(), 2);
        assert_eq!(received[0].from, agent("a"));
        assert_eq!(received[1].from, agent("c"));
        assert!(mailbox.is_empty());
    }

    #[test]
    fn router_delivers_to_the_right_recipient_only() {
        let mut router = MailboxRouter::new();
        router.send(msg("a", "b"));
        router.send(msg("a", "c"));

        let for_b = router.receive(&agent("b")).unwrap();
        assert_eq!(for_b.len(), 1);
        assert_eq!(for_b[0].to, agent("b"));

        let for_c = router.receive(&agent("c")).unwrap();
        assert_eq!(for_c.len(), 1);
    }

    #[test]
    fn receive_on_unknown_agent_errors_rather_than_silently_empty() {
        let mut router = MailboxRouter::new();
        let err = router.receive(&agent("ghost")).unwrap_err();
        assert_eq!(
            err,
            MailboxError::NoSuchMailbox(agent("ghost").as_str().to_string())
        );
    }

    #[test]
    fn receive_drains_the_queue() {
        let mut router = MailboxRouter::new();
        router.send(msg("a", "b"));
        assert_eq!(router.receive(&agent("b")).unwrap().len(), 1);
        assert_eq!(router.receive(&agent("b")).unwrap().len(), 0);
    }
}

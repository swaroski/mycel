//! Peer-to-peer messaging for Mycel swarms: mailboxes, broadcast topics and
//! a shared task board. All message bodies are untrusted input — this crate
//! stores and routes them but never interprets or executes them; whatever
//! an agent does in response still goes through `mycel-policy`.

#![forbid(unsafe_code)]

mod board;
mod mailbox;
mod topic;

pub use board::{BoardError, BoardTask, TaskBoard, TaskStatus};
pub use mailbox::{Mailbox, MailboxError, MailboxRouter, Message};
pub use topic::{Publication, TopicBoard};

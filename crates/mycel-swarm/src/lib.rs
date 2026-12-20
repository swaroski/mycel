//! Agent lifecycle, durable task state and budget-bounded spawning for
//! Mycel swarms. No scheduling policy, no I/O — a runtime wires this to
//! actual process management and persistence.

#![forbid(unsafe_code)]

mod lifecycle;
mod spawn;
mod task;

pub use lifecycle::{AgentLifecycle, AgentState, IllegalTransition};
pub use spawn::{SpawnError, SpawnLedger, SpawnRequest, SwarmBudget};
pub use task::{Checkpoint, TaskId, TaskState};

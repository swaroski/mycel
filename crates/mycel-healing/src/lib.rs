//! Self-healing for Mycel swarms, split into two deliberately separate
//! concerns: [`recovery`] works around a momentary failure automatically
//! and within a hard attempt budget; [`repair`] is the slower, gated path
//! that actually changes what the swarm can do, and never runs without a
//! passing regression suite and an independent approver.

#![forbid(unsafe_code)]

mod recovery;
mod repair;

pub use recovery::{BoundedRecovery, FailureKind, RecoveryError, classify};
pub use repair::{PatchCandidate, RegressionReport, RepairError, RepairPipeline, RepairStatus};

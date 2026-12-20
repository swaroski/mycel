//! Budget- and depth-bounded dynamic agent spawning.
//!
//! Enforcement only — who may request a spawn is a `mycel-policy` question,
//! not this module's.

use mycel_core::AgentId;
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Copy, PartialEq, Eq, thiserror::Error)]
pub enum SpawnError {
    #[error("max concurrent agents ({limit}) reached")]
    ConcurrencyLimitReached { limit: u32 },
    #[error("max spawn depth ({limit}) exceeded at depth {depth}")]
    DepthLimitExceeded { depth: u32, limit: u32 },
    #[error("spawn budget exhausted: requested {requested}, remaining {remaining}")]
    BudgetExhausted { requested: u64, remaining: u64 },
}

/// Limits a swarm as a whole must never exceed, regardless of how many
/// agents request spawns.
#[derive(Debug, Clone, Copy, Serialize, Deserialize)]
pub struct SwarmBudget {
    pub max_concurrent_agents: u32,
    pub max_depth: u32,
    pub max_total_cost: u64,
}

#[derive(Debug, Clone)]
pub struct SpawnRequest {
    pub parent: Option<AgentId>,
    pub depth: u32,
    pub estimated_cost: u64,
}

/// Tracks live consumption against a [`SwarmBudget`]. One ledger per swarm
/// instance; the runtime is responsible for persisting it alongside task
/// state so a crash doesn't reset enforcement.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SpawnLedger {
    budget: SwarmBudget,
    active_agents: u32,
    spent_cost: u64,
}

impl SpawnLedger {
    pub fn new(budget: SwarmBudget) -> Self {
        Self {
            budget,
            active_agents: 0,
            spent_cost: 0,
        }
    }

    /// Checks `request` against remaining budget and, if permitted, reserves
    /// the cost and counts the agent as active. Does not create the agent —
    /// callers roll back via [`Self::release`] if the spawn itself then
    /// fails.
    pub fn try_reserve(&mut self, request: &SpawnRequest) -> Result<(), SpawnError> {
        if self.active_agents >= self.budget.max_concurrent_agents {
            return Err(SpawnError::ConcurrencyLimitReached {
                limit: self.budget.max_concurrent_agents,
            });
        }
        if request.depth > self.budget.max_depth {
            return Err(SpawnError::DepthLimitExceeded {
                depth: request.depth,
                limit: self.budget.max_depth,
            });
        }
        let remaining = self.budget.max_total_cost - self.spent_cost;
        if request.estimated_cost > remaining {
            return Err(SpawnError::BudgetExhausted {
                requested: request.estimated_cost,
                remaining,
            });
        }
        self.active_agents += 1;
        self.spent_cost += request.estimated_cost;
        Ok(())
    }

    /// Releases a previously reserved agent slot (on completion, failure or
    /// termination). Cost already spent is not refunded.
    pub fn release(&mut self) {
        self.active_agents = self.active_agents.saturating_sub(1);
    }

    pub fn active_agents(&self) -> u32 {
        self.active_agents
    }

    pub fn spent_cost(&self) -> u64 {
        self.spent_cost
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn budget() -> SwarmBudget {
        SwarmBudget {
            max_concurrent_agents: 2,
            max_depth: 1,
            max_total_cost: 100,
        }
    }

    fn request(depth: u32, cost: u64) -> SpawnRequest {
        SpawnRequest {
            parent: None,
            depth,
            estimated_cost: cost,
        }
    }

    #[test]
    fn allows_spawns_within_budget() {
        let mut ledger = SpawnLedger::new(budget());
        ledger.try_reserve(&request(0, 10)).unwrap();
        ledger.try_reserve(&request(1, 10)).unwrap();
        assert_eq!(ledger.active_agents(), 2);
        assert_eq!(ledger.spent_cost(), 20);
    }

    #[test]
    fn rejects_beyond_concurrency_limit() {
        let mut ledger = SpawnLedger::new(budget());
        ledger.try_reserve(&request(0, 1)).unwrap();
        ledger.try_reserve(&request(0, 1)).unwrap();
        let err = ledger.try_reserve(&request(0, 1)).unwrap_err();
        assert_eq!(err, SpawnError::ConcurrencyLimitReached { limit: 2 });
    }

    #[test]
    fn rejects_beyond_depth_limit_preventing_unbounded_recursion() {
        let mut ledger = SpawnLedger::new(budget());
        let err = ledger.try_reserve(&request(2, 1)).unwrap_err();
        assert_eq!(err, SpawnError::DepthLimitExceeded { depth: 2, limit: 1 });
    }

    #[test]
    fn rejects_when_cost_would_exceed_total_budget() {
        let mut ledger = SpawnLedger::new(budget());
        ledger.try_reserve(&request(0, 90)).unwrap();
        let err = ledger.try_reserve(&request(0, 20)).unwrap_err();
        assert_eq!(
            err,
            SpawnError::BudgetExhausted {
                requested: 20,
                remaining: 10
            }
        );
    }

    #[test]
    fn release_frees_a_concurrency_slot_but_not_spent_cost() {
        let mut ledger = SpawnLedger::new(budget());
        ledger.try_reserve(&request(0, 10)).unwrap();
        ledger.release();
        assert_eq!(ledger.active_agents(), 0);
        assert_eq!(ledger.spent_cost(), 10);
        ledger.try_reserve(&request(0, 10)).unwrap();
        assert_eq!(ledger.active_agents(), 1);
    }
}

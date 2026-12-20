//! Agent lifecycle state machine.
//!
//! States and legal transitions only — no I/O, no scheduling policy. A
//! runtime wires this to actual process spawn/suspend/resume/terminate.

use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub enum AgentState {
    Created,
    Ready,
    Running,
    Sleeping,
    Suspended,
    Completed,
    Failed,
    Terminated,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, thiserror::Error)]
#[error("illegal agent lifecycle transition: {from:?} -> {to:?}")]
pub struct IllegalTransition {
    pub from: AgentState,
    pub to: AgentState,
}

impl AgentState {
    /// Whether `self -> next` is a legal transition.
    ///
    /// `Terminated` is absorbing: once terminated, an agent never resumes.
    /// `Completed`/`Failed` are likewise terminal outcomes, not resumable
    /// states — a retry means spawning a new agent, not reviving this one.
    pub fn can_transition_to(self, next: AgentState) -> bool {
        use AgentState::*;
        matches!(
            (self, next),
            (Created, Ready)
                | (Ready, Running)
                | (Running, Sleeping)
                | (Running, Suspended)
                | (Running, Completed)
                | (Running, Failed)
                | (Sleeping, Running)
                | (Sleeping, Suspended)
                | (Suspended, Running)
                | (Created | Ready | Running | Sleeping | Suspended, Terminated)
        )
    }

    pub fn is_terminal(self) -> bool {
        matches!(
            self,
            AgentState::Completed | AgentState::Failed | AgentState::Terminated
        )
    }
}

/// Tracks one agent's current lifecycle state and enforces legal transitions.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AgentLifecycle {
    state: AgentState,
}

impl AgentLifecycle {
    pub fn new() -> Self {
        Self {
            state: AgentState::Created,
        }
    }

    pub fn state(&self) -> AgentState {
        self.state
    }

    pub fn transition(&mut self, next: AgentState) -> Result<(), IllegalTransition> {
        if !self.state.can_transition_to(next) {
            return Err(IllegalTransition {
                from: self.state,
                to: next,
            });
        }
        self.state = next;
        Ok(())
    }
}

impl Default for AgentLifecycle {
    fn default() -> Self {
        Self::new()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use AgentState::*;

    #[test]
    fn happy_path_runs_to_completion() {
        let mut lc = AgentLifecycle::new();
        assert_eq!(lc.state(), Created);
        lc.transition(Ready).unwrap();
        lc.transition(Running).unwrap();
        lc.transition(Completed).unwrap();
        assert!(lc.state().is_terminal());
    }

    #[test]
    fn sleep_and_resume_round_trip() {
        let mut lc = AgentLifecycle::new();
        lc.transition(Ready).unwrap();
        lc.transition(Running).unwrap();
        lc.transition(Sleeping).unwrap();
        lc.transition(Running).unwrap();
        lc.transition(Suspended).unwrap();
        lc.transition(Running).unwrap();
        assert_eq!(lc.state(), Running);
    }

    #[test]
    fn terminal_states_never_resume() {
        for terminal in [Completed, Failed, Terminated] {
            assert!(!terminal.can_transition_to(Running));
            assert!(!terminal.can_transition_to(Ready));
            assert!(terminal.is_terminal());
        }
    }

    #[test]
    fn terminated_is_reachable_from_any_non_terminal_state_but_not_terminal_states() {
        for s in [Created, Ready, Running, Sleeping, Suspended] {
            assert!(s.can_transition_to(Terminated), "{s:?} -> Terminated");
        }
        for s in [Completed, Failed, Terminated] {
            assert!(!s.can_transition_to(Terminated), "{s:?} -> Terminated");
        }
    }

    #[test]
    fn rejects_illegal_transition_with_both_states_in_error() {
        let mut lc = AgentLifecycle::new();
        let err = lc.transition(Running).unwrap_err();
        assert_eq!(err.from, Created);
        assert_eq!(err.to, Running);
        assert_eq!(
            lc.state(),
            Created,
            "failed transition leaves state unchanged"
        );
    }
}

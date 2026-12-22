//! A shared task board. Any agent can claim an open task — there is no
//! central orchestrator assigning work — but a claim is atomic: exactly one
//! agent wins a given task, enforced by state transition, not by trusting
//! claimants to coordinate among themselves.

use mycel_core::AgentId;
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum TaskStatus {
    Open,
    Claimed,
    Completed,
    Verified,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct BoardTask {
    pub id: String,
    pub description: String,
    pub status: TaskStatus,
    pub claimed_by: Option<AgentId>,
    pub verified_by: Option<AgentId>,
}

#[derive(Debug, thiserror::Error, PartialEq, Eq)]
pub enum BoardError {
    #[error("no task {0} on the board")]
    NoSuchTask(String),
    #[error("task {0} is already claimed")]
    AlreadyClaimed(String),
    #[error("task {0} is not claimed by {1}")]
    NotClaimedByCaller(String, String),
    #[error("task {0} is not completed, nothing to verify")]
    NotCompleted(String),
    #[error("task {0} cannot be verified by its own claimant")]
    SelfVerification(String),
}

#[derive(Debug, Clone, Default)]
pub struct TaskBoard {
    tasks: Vec<BoardTask>,
}

impl TaskBoard {
    /// Every task in posting order, whatever its status.
    pub fn tasks(&self) -> &[BoardTask] {
        &self.tasks
    }

    pub fn new() -> Self {
        Self::default()
    }

    pub fn post(&mut self, id: impl Into<String>, description: impl Into<String>) {
        self.tasks.push(BoardTask {
            id: id.into(),
            description: description.into(),
            status: TaskStatus::Open,
            claimed_by: None,
            verified_by: None,
        });
    }

    pub fn open_tasks(&self) -> Vec<&BoardTask> {
        self.tasks
            .iter()
            .filter(|t| t.status == TaskStatus::Open)
            .collect()
    }

    /// Atomically claims an open task. If two agents race, exactly one call
    /// succeeds; the loser gets `AlreadyClaimed`, never a silent overwrite.
    pub fn claim(&mut self, task_id: &str, claimant: AgentId) -> Result<(), BoardError> {
        let task = self
            .find_mut(task_id)
            .ok_or_else(|| BoardError::NoSuchTask(task_id.to_string()))?;
        if task.status != TaskStatus::Open {
            return Err(BoardError::AlreadyClaimed(task_id.to_string()));
        }
        task.status = TaskStatus::Claimed;
        task.claimed_by = Some(claimant);
        Ok(())
    }

    /// Marks a claimed task complete. Only the claimant may do so.
    pub fn complete(&mut self, task_id: &str, caller: &AgentId) -> Result<(), BoardError> {
        let task = self
            .find_mut(task_id)
            .ok_or_else(|| BoardError::NoSuchTask(task_id.to_string()))?;
        if task.claimed_by.as_ref() != Some(caller) {
            return Err(BoardError::NotClaimedByCaller(
                task_id.to_string(),
                caller.as_str().to_string(),
            ));
        }
        task.status = TaskStatus::Completed;
        Ok(())
    }

    /// Releases a claim without completing it (e.g. the claimant crashed),
    /// returning the task to `Open` so another agent can pick it up.
    pub fn release(&mut self, task_id: &str, caller: &AgentId) -> Result<(), BoardError> {
        let task = self
            .find_mut(task_id)
            .ok_or_else(|| BoardError::NoSuchTask(task_id.to_string()))?;
        if task.claimed_by.as_ref() != Some(caller) {
            return Err(BoardError::NotClaimedByCaller(
                task_id.to_string(),
                caller.as_str().to_string(),
            ));
        }
        task.status = TaskStatus::Open;
        task.claimed_by = None;
        Ok(())
    }

    /// An independent peer checks a completed task's result. Unlike
    /// majority voting, exactly one verifier's judgment decides the
    /// outcome — but it can never be the agent that did the work. A pass
    /// marks the task `Verified`; a fail reopens it, clearing the claim, so
    /// a different agent redoes it rather than silently keeping bad work.
    pub fn verify(
        &mut self,
        task_id: &str,
        verifier: &AgentId,
        passed: bool,
    ) -> Result<(), BoardError> {
        let task = self
            .find_mut(task_id)
            .ok_or_else(|| BoardError::NoSuchTask(task_id.to_string()))?;
        if task.status != TaskStatus::Completed {
            return Err(BoardError::NotCompleted(task_id.to_string()));
        }
        if task.claimed_by.as_ref() == Some(verifier) {
            return Err(BoardError::SelfVerification(task_id.to_string()));
        }
        if passed {
            task.status = TaskStatus::Verified;
            task.verified_by = Some(verifier.clone());
        } else {
            task.status = TaskStatus::Open;
            task.claimed_by = None;
            task.verified_by = None;
        }
        Ok(())
    }

    fn find_mut(&mut self, task_id: &str) -> Option<&mut BoardTask> {
        self.tasks.iter_mut().find(|t| t.id == task_id)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn agent(path: &str) -> AgentId {
        AgentId::parse(&format!("spiffe://xyz.com/agents/{path}")).unwrap()
    }

    #[test]
    fn first_claimant_wins_the_race() {
        let mut board = TaskBoard::new();
        board.post("t1", "summarize report");
        assert_eq!(board.open_tasks().len(), 1);

        board.claim("t1", agent("worker-a")).unwrap();
        let err = board.claim("t1", agent("worker-b")).unwrap_err();
        assert_eq!(err, BoardError::AlreadyClaimed("t1".into()));
        assert_eq!(board.open_tasks().len(), 0);
    }

    #[test]
    fn only_the_claimant_can_complete_it() {
        let mut board = TaskBoard::new();
        board.post("t1", "summarize report");
        board.claim("t1", agent("worker-a")).unwrap();

        let err = board.complete("t1", &agent("worker-b")).unwrap_err();
        assert_eq!(
            err,
            BoardError::NotClaimedByCaller("t1".into(), agent("worker-b").as_str().to_string())
        );
        board.complete("t1", &agent("worker-a")).unwrap();
    }

    #[test]
    fn release_returns_a_task_to_the_open_pool_for_another_claimant() {
        let mut board = TaskBoard::new();
        board.post("t1", "summarize report");
        board.claim("t1", agent("worker-a")).unwrap();
        board.release("t1", &agent("worker-a")).unwrap();

        assert_eq!(board.open_tasks().len(), 1);
        board.claim("t1", agent("worker-b")).unwrap();
    }

    #[test]
    fn claiming_a_nonexistent_task_errors() {
        let mut board = TaskBoard::new();
        assert_eq!(
            board.claim("ghost", agent("worker-a")).unwrap_err(),
            BoardError::NoSuchTask("ghost".into())
        );
    }

    #[test]
    fn independent_verifier_passes_a_completed_task() {
        let mut board = TaskBoard::new();
        board.post("t1", "summarize report");
        board.claim("t1", agent("worker-a")).unwrap();
        board.complete("t1", &agent("worker-a")).unwrap();

        board.verify("t1", &agent("worker-b"), true).unwrap();
        let task = board.find_mut("t1").unwrap();
        assert_eq!(task.status, TaskStatus::Verified);
        assert_eq!(task.verified_by, Some(agent("worker-b")));
    }

    #[test]
    fn the_claimant_cannot_verify_its_own_work() {
        let mut board = TaskBoard::new();
        board.post("t1", "summarize report");
        board.claim("t1", agent("worker-a")).unwrap();
        board.complete("t1", &agent("worker-a")).unwrap();

        let err = board.verify("t1", &agent("worker-a"), true).unwrap_err();
        assert_eq!(err, BoardError::SelfVerification("t1".into()));
    }

    #[test]
    fn a_failed_verification_reopens_the_task_for_a_different_claimant() {
        let mut board = TaskBoard::new();
        board.post("t1", "summarize report");
        board.claim("t1", agent("worker-a")).unwrap();
        board.complete("t1", &agent("worker-a")).unwrap();

        board.verify("t1", &agent("worker-b"), false).unwrap();
        assert_eq!(board.open_tasks().len(), 1);

        board.claim("t1", agent("worker-c")).unwrap();
        board.complete("t1", &agent("worker-c")).unwrap();
        board.verify("t1", &agent("worker-b"), true).unwrap();
    }

    #[test]
    fn verifying_an_unclaimed_or_incomplete_task_errors() {
        let mut board = TaskBoard::new();
        board.post("t1", "summarize report");
        assert_eq!(
            board.verify("t1", &agent("worker-b"), true).unwrap_err(),
            BoardError::NotCompleted("t1".into())
        );
    }
}

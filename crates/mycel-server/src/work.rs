//! The shared work of one objective: a task board plus who has tried what.
//! Workers take tasks themselves; the coordinator's verdict either settles a
//! task or reopens it for a different agent. Every decision here is made
//! under one lock by the caller, so each method is one atomic step. The
//! test at the bottom plays every ordering of those steps.

use std::collections::BTreeMap;

use mycel_core::AgentId;
use mycel_messaging::{BoardError, BoardTask, TaskBoard, TaskStatus};

/// Times one task may be tried before the objective fails.
pub const MAX_ATTEMPTS: usize = 2;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Step {
    /// The task is now claimed by the caller.
    Claim { id: String, description: String },
    /// Nothing to take, but work in flight may still reopen.
    Wait,
    /// Every task is verified.
    Done,
    /// Tasks remain, the caller has tried each of them, and nothing is in
    /// flight: the caller can add nothing more.
    Retire,
}

#[derive(Debug, thiserror::Error, PartialEq, Eq)]
pub enum WorkError {
    #[error(transparent)]
    Board(#[from] BoardError),
    #[error("task {0:?} was rejected by the verifier {MAX_ATTEMPTS} times")]
    GaveUp(String),
}

#[derive(Debug, Clone, Default)]
pub struct Work {
    board: TaskBoard,
    tried: BTreeMap<String, Vec<AgentId>>,
}

impl Work {
    pub fn post(&mut self, id: impl Into<String>, description: impl Into<String>) {
        self.board.post(id, description);
    }

    /// Decides what `me` does next and, for [`Step::Claim`], takes the task.
    /// An agent never retries a task it was rejected on.
    pub fn next(&mut self, me: &AgentId) -> Result<Step, WorkError> {
        let tasks = self.board.tasks();
        if tasks.iter().all(|t| t.status == TaskStatus::Verified) {
            return Ok(Step::Done);
        }
        let open = tasks.iter().find(|t| {
            t.status == TaskStatus::Open && !self.tried.get(&t.id).is_some_and(|by| by.contains(me))
        });
        let Some(task) = open else {
            let in_flight = tasks.iter().any(|t| matches!(t.status, TaskStatus::Claimed | TaskStatus::Completed));
            return Ok(if in_flight { Step::Wait } else { Step::Retire });
        };
        let (id, description) = (task.id.clone(), task.description.clone());
        self.board.claim(&id, me.clone())?;
        self.tried.entry(id.clone()).or_default().push(me.clone());
        Ok(Step::Claim { id, description })
    }

    pub fn complete(&mut self, id: &str, me: &AgentId) -> Result<(), WorkError> {
        Ok(self.board.complete(id, me)?)
    }

    /// The verifier's verdict on a completed task. A rejection reopens it
    /// for an agent that has not tried it, until [`MAX_ATTEMPTS`].
    pub fn settle(&mut self, id: &str, verifier: &AgentId, passed: bool) -> Result<(), WorkError> {
        self.board.verify(id, verifier, passed)?;
        if !passed && self.tried.get(id).is_some_and(|by| by.len() >= MAX_ATTEMPTS) {
            return Err(WorkError::GaveUp(id.to_string()));
        }
        Ok(())
    }

    /// The first task that did not end verified, if any.
    pub fn unfinished(&self) -> Option<&BoardTask> {
        self.board.tasks().iter().find(|t| t.status != TaskStatus::Verified)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashSet;

    fn agent(name: &str) -> AgentId {
        AgentId::parse(&format!("spiffe://mycel.workspace/agents/{name}")).unwrap()
    }

    #[derive(Debug, Clone, PartialEq, Eq)]
    enum Worker {
        Idle,
        Working(String),
        AwaitingVerdict(String),
        Left,
    }

    #[derive(Debug, Clone)]
    struct World {
        work: Work,
        workers: Vec<Worker>,
        gave_up: bool,
    }

    /// Every state reachable from `start` under every ordering of worker
    /// steps and every verdict. The checks hold in all of them.
    fn explore(start: World, names: &[AgentId], verifier: &AgentId) -> usize {
        let mut seen = HashSet::new();
        let mut stack = vec![start];
        while let Some(world) = stack.pop() {
            if !seen.insert(format!("{world:?}")) {
                continue;
            }
            for task in world.work.board.tasks() {
                let by = world.work.tried.get(&task.id).map_or(&[][..], Vec::as_slice);
                let tried = by.len();
                assert!(tried <= MAX_ATTEMPTS, "{} tried {tried} times", task.id);
                assert!(by.iter().all(|a| by.iter().filter(|b| *b == a).count() == 1), "{} was retried by the same agent: {by:?}", task.id);
                assert!(task.verified_by.is_none() || task.verified_by != task.claimed_by, "self-verified: {task:?}");
                let holders = world.workers.iter().filter(|w| matches!(w, Worker::Working(id) | Worker::AwaitingVerdict(id) if *id == task.id)).count();
                assert!(holders <= 1, "{} is held by {holders} agents", task.id);
            }
            if world.gave_up {
                continue; // the objective failed; the run stops here
            }

            let mut moved = false;
            for (i, me) in names.iter().enumerate() {
                let mut next = world.clone();
                match &world.workers[i] {
                    Worker::Left => continue,
                    Worker::Idle => match next.work.next(me).unwrap() {
                        Step::Claim { id, .. } => next.workers[i] = Worker::Working(id),
                        Step::Done | Step::Retire => next.workers[i] = Worker::Left,
                        Step::Wait => continue, // no change; another agent has to move
                    },
                    Worker::Working(id) => {
                        next.work.complete(id, me).unwrap();
                        next.workers[i] = Worker::AwaitingVerdict(id.clone());
                    }
                    Worker::AwaitingVerdict(id) => {
                        for passed in [true, false] {
                            let mut verdict = next.clone();
                            match verdict.work.settle(id, verifier, passed) {
                                Ok(()) => {}
                                Err(WorkError::GaveUp(_)) => verdict.gave_up = true,
                                Err(e) => panic!("{e}"),
                            }
                            verdict.workers[i] = Worker::Idle;
                            stack.push(verdict);
                        }
                        moved = true;
                        continue;
                    }
                }
                moved = true;
                stack.push(next);
            }

            if !moved {
                // Nobody can move: either everyone left, or the run is stuck.
                assert!(world.workers.iter().all(|w| *w == Worker::Left), "deadlock: {world:?}");
                // Work left unfinished without a failure would be a silent
                // loss, unless no agent was left that had not tried it.
                if let Some(task) = world.work.unfinished() {
                    let tried = world.work.tried.get(&task.id).map_or(0, Vec::len);
                    assert_eq!(tried, names.len(), "{} was abandoned with agents to spare: {world:?}", task.id);
                }
            }
        }
        seen.len()
    }

    #[test]
    fn every_ordering_of_workers_and_verdicts_ends_cleanly() {
        let verifier = agent("coordinator-1");
        for (workers, tasks) in [(1, 1), (1, 3), (2, 2), (3, 2), (2, 3), (3, 3)] {
            let names: Vec<AgentId> = (1..=workers).map(|n| agent(&format!("worker-{n}"))).collect();
            let mut work = Work::default();
            for t in 1..=tasks {
                work.post(format!("task-{t}"), "x");
            }
            let states = explore(World { work, workers: vec![Worker::Idle; workers], gave_up: false }, &names, &verifier);
            assert!(states > tasks, "{workers} workers, {tasks} tasks explored only {states} states");
        }
    }

    #[test]
    fn a_rejected_task_goes_to_a_different_agent_and_then_fails_the_run() {
        let (a, b, verifier) = (agent("worker-1"), agent("worker-2"), agent("coordinator-1"));
        let mut work = Work::default();
        work.post("task-1", "x");
        assert!(matches!(work.next(&a).unwrap(), Step::Claim { .. }));
        assert_eq!(work.next(&b).unwrap(), Step::Wait);
        work.complete("task-1", &a).unwrap();
        assert!(work.settle("task-1", &a, true).is_err(), "the claimant cannot verify its own work");
        work.settle("task-1", &verifier, false).unwrap();
        assert_eq!(work.next(&a).unwrap(), Step::Retire);
        assert!(matches!(work.next(&b).unwrap(), Step::Claim { .. }));
        work.complete("task-1", &b).unwrap();
        assert_eq!(work.settle("task-1", &verifier, false), Err(WorkError::GaveUp("task-1".into())));
    }
}

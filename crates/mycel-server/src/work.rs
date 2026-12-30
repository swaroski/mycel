//! The shared work of one objective: a task board plus who has tried what.
//! Workers take tasks themselves; the coordinator's verdict either settles a
//! task or reopens it for a different agent. Every decision here is made
//! under one lock by the caller, so each method is one atomic step. A task may
//! need the results of others, and one that failed may be replaced by new ones. The
//! test at the bottom plays every ordering of those steps.

use std::collections::{BTreeMap, HashSet};

use mycel_core::AgentId;
use mycel_messaging::{BoardError, BoardTask, TaskBoard, TaskStatus};

/// Times one task may be tried before the objective fails.
pub const MAX_ATTEMPTS: usize = 2;

/// One task of the plan.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Planned {
    pub id: String,
    pub task: String,
    /// The tasks whose results it needs.
    pub after: Vec<String>,
    /// What came of the task it takes the place of.
    pub instead: Option<String>,
}

/// Reads a plan, one task a line. A line may begin with `after 1, 2:`, the
/// numbers of the lines whose results it needs, wherever they stand. Ids count
/// the lines from `first`, and every task comes after the ones it needs.
pub fn plan(lines: &[String], first: usize, instead: Option<&str>) -> Vec<Planned> {
    let read = |line: &str| -> Option<(Vec<usize>, String)> {
        let (head, task) = line.split_once(':')?;
        let numbers = head.trim().to_ascii_lowercase().strip_prefix("after ")?.replace("and", ",");
        let numbers = numbers.split(',').map(str::trim).filter(|n| !n.is_empty()).map(|n| n.parse::<usize>().ok()).collect::<Option<Vec<_>>>()?;
        (!task.trim().is_empty()).then(|| (numbers.into_iter().filter(|n| (1..=lines.len()).contains(n)).map(|n| n - 1).collect(), task.trim().to_string()))
    };
    let mut left: Vec<(usize, Vec<usize>, String)> = lines
        .iter()
        .enumerate()
        .map(|(i, line)| {
            let (after, task) = if lines.len() > 1 { read(line) } else { None }.unwrap_or_else(|| (Vec::new(), line.clone()));
            (i, after, task)
        })
        .collect();
    let mut out: Vec<Planned> = Vec::new();
    while !left.is_empty() {
        let waits = |after: &[usize]| after.iter().any(|a| left.iter().any(|(i, ..)| i == a));
        // Where lines wait for each other in a circle, the first of them does not wait.
        let next = left.iter().position(|(_, after, _)| !waits(after)).unwrap_or(0);
        let (i, after, task) = left.remove(next);
        let id = |n: usize| format!("task-{}", first + n);
        let after = after.into_iter().map(id).filter(|a| out.iter().any(|p| p.id == *a)).collect();
        out.push(Planned { id: id(i), task, after, instead: instead.map(str::to_string) });
    }
    out
}

/// Puts `new` where the task `id` was: they need what it needed, and what
/// needed it now needs all of them.
pub fn replace(plan: &mut Vec<Planned>, id: &str, mut new: Vec<Planned>) {
    let Some(at) = plan.iter().position(|p| p.id == id) else { return };
    let old = plan.remove(at);
    let ids: Vec<String> = new.iter().map(|p| p.id.clone()).collect();
    for p in plan.iter_mut().filter(|p| p.after.iter().any(|a| a == id)) {
        p.after.retain(|a| a != id);
        p.after.extend(ids.iter().cloned());
    }
    for p in &mut new {
        p.after.extend(old.after.iter().cloned());
    }
    plan.splice(at..at, new);
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Step {
    /// The task is now claimed by the caller.
    Claim(Planned),
    /// Nothing to take, but work in flight may still reopen.
    Wait,
    /// Every task is verified.
    Done,
    /// Tasks remain that every worker left has tried, or that wait for one of
    /// those, and nothing is in flight.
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
    plan: Vec<Planned>,
    tried: BTreeMap<String, Vec<AgentId>>,
    /// The workers that have not left.
    crew: Vec<AgentId>,
}

impl Work {
    /// A task it needs that is not on the board was finished before.
    pub fn post(&mut self, task: Planned) {
        self.board.post(&task.id, &task.task);
        self.plan.push(task);
    }

    pub fn join(&mut self, worker: AgentId) {
        self.crew.push(worker);
    }

    /// The tasks of the plan that are not verified, in order.
    fn left(&self) -> Vec<(&Planned, &BoardTask)> {
        self.plan.iter().filter_map(|p| Some((p, self.board.tasks().iter().find(|t| t.id == p.id && t.status != TaskStatus::Verified)?))).collect()
    }

    fn has_tried(&self, id: &str, who: &AgentId) -> bool {
        self.tried.get(id).is_some_and(|by| by.contains(who))
    }

    /// Decides what `me` does next and, for [`Step::Claim`], takes the task.
    /// An agent never retries a task it was rejected on.
    pub fn next(&mut self, me: &AgentId) -> Result<Step, WorkError> {
        let left = self.left();
        if left.is_empty() {
            return Ok(Step::Done);
        }
        let unfinished: HashSet<&str> = left.iter().map(|(p, _)| p.id.as_str()).collect();
        let open = left.iter().find(|(p, t)| t.status == TaskStatus::Open && !self.has_tried(&p.id, me) && !p.after.iter().any(|a| unfinished.contains(a.as_str())));
        let Some(task) = open.map(|(p, _)| (*p).clone()) else {
            let blocked = |p: &Planned| p.after.iter().any(|a| unfinished.contains(a.as_str()));
            let in_flight = left.iter().any(|(_, t)| matches!(t.status, TaskStatus::Claimed | TaskStatus::Completed));
            // What another still does may open a task this one has not tried, or lead to a new plan.
            let another_can = left.iter().any(|(p, _)| !blocked(p) && self.crew.iter().any(|a| a != me && !self.has_tried(&p.id, a)));
            if in_flight || another_can {
                return Ok(Step::Wait);
            }
            self.crew.retain(|a| a != me);
            return Ok(Step::Retire);
        };
        self.board.claim(&task.id, me.clone())?;
        self.tried.entry(task.id.clone()).or_default().push(me.clone());
        Ok(Step::Claim(task))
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

    /// Whether nobody would be left to redo this task once it is rejected.
    pub fn last_chance(&self, id: &str) -> bool {
        self.tried.get(id).is_some_and(|by| by.len() >= MAX_ATTEMPTS) || self.crew.iter().all(|a| self.has_tried(id, a))
    }

    /// Rejects a completed task and puts new ones in its place. Until then it
    /// counts as in flight, so no worker leaves while the new plan is made.
    pub fn replace(&mut self, id: &str, verifier: &AgentId, new: Vec<Planned>) -> Result<(), WorkError> {
        self.board.verify(id, verifier, false)?;
        for p in &new {
            self.board.post(&p.id, &p.task);
        }
        replace(&mut self.plan, id, new);
        Ok(())
    }

    /// The first task that did not end verified, if any.
    pub fn unfinished(&self) -> Option<&BoardTask> {
        self.left().first().map(|(_, t)| *t)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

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
        /// Whether a new plan may still be made.
        may_replan: bool,
    }

    fn task(line: &str) -> Planned {
        Planned { id: line.into(), task: "x".into(), ..Default::default() }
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
                        Step::Claim(task) => {
                            let done = |id: &String| !next.work.left().iter().any(|(p, _)| p.id == *id);
                            assert!(task.after.iter().all(done), "{task:?} was begun too early");
                            next.workers[i] = Worker::Working(task.id);
                        }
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
                            if !passed && verdict.may_replan && verdict.work.last_chance(id) {
                                verdict.work.replace(id, verifier, plan(&["y".into(), "after 1: z".into()], 90, Some("it did not work"))).unwrap();
                                verdict.may_replan = false;
                                verdict.workers[i] = Worker::Idle;
                                stack.push(verdict);
                                continue;
                            }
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
        let plans: [&[&str]; 5] = [&["x"], &["x", "x"], &["x", "x", "x"], &["x", "after 1: x"], &["x", "x", "after 1 and 2: x"]];
        for (workers, lines, may_replan) in (1..=3).flat_map(|w| plans.map(|p| (w, p, false))).chain((1..=2).flat_map(|w| [(w, plans[1], true), (w, plans[3], true)])) {
            let names: Vec<AgentId> = (1..=workers).map(|n| agent(&format!("worker-{n}"))).collect();
            let mut work = Work::default();
            names.iter().for_each(|n| work.join(n.clone()));
            plan(&lines.iter().map(|l| l.to_string()).collect::<Vec<_>>(), 1, None).into_iter().for_each(|p| work.post(p));
            let states = explore(World { work, workers: vec![Worker::Idle; workers], gave_up: false, may_replan }, &names, &verifier);
            assert!(states > lines.len(), "{workers} workers, {lines:?} explored only {states} states");
        }
    }

    #[test]
    fn a_plan_says_which_results_a_task_needs() {
        let read = |lines: &[&str]| plan(&lines.iter().map(|l| l.to_string()).collect::<Vec<_>>(), 1, None).into_iter().map(|p| (p.task, p.after.join(" "))).collect::<Vec<_>>();
        let row = |task: &str, after: &str| (task.to_string(), after.to_string());
        assert_eq!(read(&["add up a", "add up b", "After 1 and 2: compare them"]), [row("add up a", ""), row("add up b", ""), row("compare them", "task-1 task-2")]);
        // One that stands above what it needs is done after it all the same.
        assert_eq!(read(&["after 2, 3: compare", "a", "b"]), [row("a", ""), row("b", ""), row("compare", "task-2 task-3")]);
        // A circle, itself, a line that is not there, and words that are no plan.
        assert_eq!(read(&["after 2: a", "after 1, 9: b", "after 3, 2: c", "after lunch: d"]), [row("after lunch: d", ""), row("a", ""), row("b", "task-1"), row("c", "task-2")]);
        assert_eq!(read(&["after 1:", "x"]), [row("after 1:", ""), row("x", "")]);
        assert_eq!(read(&["after 1: a"]), [row("after 1: a", "")]);

        let mut all = plan(&["a".into(), "after 1: b".into(), "after 1, 2: c".into()], 1, None);
        replace(&mut all, "task-2", plan(&["d".into(), "after 1: e".into()], 4, Some("no")));
        let now: Vec<_> = all.iter().map(|p| format!("{} {} [{}]", p.id, p.task, p.after.join(" "))).collect();
        assert_eq!(now, ["task-1 a []", "task-4 d [task-1]", "task-5 e [task-4 task-1]", "task-3 c [task-1 task-4 task-5]"]);
    }

    #[test]
    fn a_rejected_task_goes_to_a_different_agent_and_then_fails_the_run() {
        let (a, b, verifier) = (agent("worker-1"), agent("worker-2"), agent("coordinator-1"));
        let mut work = Work::default();
        work.post(task("task-1"));
        (work.join(a.clone()), work.join(b.clone()));
        assert!(matches!(work.next(&a).unwrap(), Step::Claim(_)));
        assert!(!work.last_chance("task-1"));
        assert_eq!(work.next(&b).unwrap(), Step::Wait);
        work.complete("task-1", &a).unwrap();
        assert!(work.settle("task-1", &a, true).is_err(), "the claimant cannot verify its own work");
        work.settle("task-1", &verifier, false).unwrap();
        assert_eq!(work.next(&a).unwrap(), Step::Wait);
        assert!(matches!(work.next(&b).unwrap(), Step::Claim(_)));
        assert!(work.last_chance("task-1"));
        work.complete("task-1", &b).unwrap();
        assert_eq!(work.settle("task-1", &verifier, false), Err(WorkError::GaveUp("task-1".into())));
    }
}

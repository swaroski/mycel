//! Phase 2 acceptance test: a task posted to a shared board is completed by
//! one of several competing agents, coordinating only through the board and
//! a broadcast topic — no central orchestrator assigns the work.

use mycel_core::AgentId;
use mycel_messaging::{BoardError, Publication, TaskBoard, TaskStatus, TopicBoard};

fn agent(path: &str) -> AgentId {
    AgentId::parse(&format!("spiffe://xyz.com/agents/{path}")).unwrap()
}

#[test]
fn task_completes_via_peer_claiming_without_an_orchestrator() {
    let mut board = TaskBoard::new();
    board.post("t1", "research competitor pricing");

    let mut results = TopicBoard::new();
    let coordinator = agent("coordinator"); // observes only, assigns nothing
    results.subscribe("t1.results", coordinator.clone());

    // Three peer workers race for the same task; nothing external decides
    // who gets it.
    let workers = [agent("worker-a"), agent("worker-b"), agent("worker-c")];
    let mut winner = None;
    for worker in &workers {
        match board.claim("t1", worker.clone()) {
            Ok(()) => winner = Some(worker.clone()),
            Err(BoardError::AlreadyClaimed(_)) => {}
            Err(other) => panic!("unexpected error: {other}"),
        }
    }
    let winner = winner.expect("exactly one worker should have claimed the task");
    assert_eq!(board.open_tasks().len(), 0);

    // The winner does the work and completes it, then broadcasts the
    // result for anyone (including the losing workers) to pick up.
    board.complete("t1", &winner).unwrap();
    results.publish(Publication {
        topic: "t1.results".into(),
        publisher: winner.clone(),
        body: serde_json::json!({"task": "t1", "status": "done"}),
    });

    let seen = results.poll("t1.results", &coordinator).unwrap();
    assert_eq!(seen.len(), 1);
    assert_eq!(seen[0].publisher, winner);

    // A losing worker cannot retroactively complete a task it never won.
    let loser = workers.iter().find(|w| **w != winner).unwrap();
    let err = board.complete("t1", loser).unwrap_err();
    assert!(matches!(err, BoardError::NotClaimedByCaller(_, _)));

    // A peer other than the winner independently verifies the result —
    // one verifier's check, not a majority vote among the workers.
    board.verify("t1", loser, true).unwrap();
}

#[test]
fn a_rejected_result_is_redone_by_a_different_peer_not_outvoted() {
    let mut board = TaskBoard::new();
    board.post("t1", "verify a filing");
    let first = agent("worker-a");
    board.claim("t1", first.clone()).unwrap();
    board.complete("t1", &first).unwrap();

    // A single independent verifier rejects the result; there is no vote
    // among other workers to override it.
    let verifier = agent("worker-b");
    board.verify("t1", &verifier, false).unwrap();
    assert_eq!(board.open_tasks().len(), 1);

    let second = agent("worker-c");
    board.claim("t1", second.clone()).unwrap();
    board.complete("t1", &second).unwrap();
    board.verify("t1", &verifier, true).unwrap();
}

#[test]
fn a_crashed_claimant_releases_the_task_for_another_peer() {
    let mut board = TaskBoard::new();
    board.post("t1", "verify a filing");
    let claimant = agent("worker-a");
    board.claim("t1", claimant.clone()).unwrap();

    // Simulate the claimant crashing before completion: another process
    // (a watchdog, not a central orchestrator) releases the stale claim.
    board.release("t1", &claimant).unwrap();
    assert_eq!(board.open_tasks().len(), 1);
    assert_eq!(board.open_tasks()[0].status, TaskStatus::Open);

    let replacement = agent("worker-b");
    board.claim("t1", replacement.clone()).unwrap();
    board.complete("t1", &replacement).unwrap();
}

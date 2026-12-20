use mycel_learning::{EvaluationReport, PromotionPipeline};
use mycel_memory::{EpisodicRecord, MemoryStore, ProceduralSkill};

#[test]
fn a_learned_recovery_procedure_is_reused_in_a_later_task() {
    let mut store = MemoryStore::new();

    // A task fails and an agent diagnoses a recovery procedure for it.
    store.record_episode(EpisodicRecord {
        task_id: "task-1".into(),
        summary: "provider timeout; recovered by rerouting to backup".into(),
        recorded_at: chrono::Utc::now(),
    });
    let recovery = ProceduralSkill {
        name: "handle_provider_timeout".into(),
        version: 1,
        steps: serde_json::json!({"action": "reroute_to_backup_provider"}),
    };
    let mut pipeline = PromotionPipeline::propose(recovery, "diagnostic-agent");
    pipeline.record_evaluation(EvaluationReport {
        passed: true,
        detail: "replayed successfully against task-1's recorded context".into(),
    });
    pipeline
        .promote(&mut store, "evaluator-agent")
        .expect("independent evaluator approved a passing candidate");

    // A later, unrelated task looks the procedure up and reuses it rather
    // than re-deriving a recovery strategy from scratch.
    store.record_episode(EpisodicRecord {
        task_id: "task-2".into(),
        summary: "same provider timed out again".into(),
        recorded_at: chrono::Utc::now(),
    });
    let reused = store
        .get_skill("handle_provider_timeout")
        .expect("procedure learned from task-1 is available to task-2");
    assert_eq!(
        reused.steps,
        serde_json::json!({"action": "reroute_to_backup_provider"})
    );
}

#[test]
fn a_regressing_candidate_is_rejected_and_the_known_good_version_keeps_serving() {
    let mut store = MemoryStore::new();

    let mut v1 = PromotionPipeline::propose(
        ProceduralSkill {
            name: "handle_provider_timeout".into(),
            version: 1,
            steps: serde_json::json!({"action": "reroute_to_backup_provider"}),
        },
        "diagnostic-agent",
    );
    v1.record_evaluation(EvaluationReport {
        passed: true,
        detail: "known good".into(),
    });
    v1.promote(&mut store, "evaluator-agent").unwrap();

    // A second candidate regresses during evaluation and must never reach
    // the store.
    let mut v2 = PromotionPipeline::propose(
        ProceduralSkill {
            name: "handle_provider_timeout".into(),
            version: 2,
            steps: serde_json::json!({"action": "retry_same_provider_forever"}),
        },
        "diagnostic-agent-2",
    );
    v2.record_evaluation(EvaluationReport {
        passed: false,
        detail: "looped indefinitely against the replayed timeout scenario".into(),
    });
    let err = v2.promote(&mut store, "evaluator-agent").unwrap_err();
    assert!(matches!(
        err,
        mycel_learning::LearningError::PromotionRequiresPassingEvaluation(_)
    ));

    let still_served = store.get_skill("handle_provider_timeout").unwrap();
    assert_eq!(still_served.version, 1);
}

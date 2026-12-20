//! Phase 4 acceptance test: a failed tool is routed around automatically
//! within a bounded attempt budget, and a candidate patch requires passing
//! regression tests plus independent approval before it is promoted.

use mycel_core::{AgentId, Capability};
use mycel_healing::{
    BoundedRecovery, FailureKind, PatchCandidate, RegressionReport, RepairPipeline, RepairStatus,
    classify,
};
use mycel_registry::{CapabilityEntry, Registry};

fn agent(path: &str) -> AgentId {
    AgentId::parse(&format!("spiffe://xyz.com/agents/{path}")).unwrap()
}

#[test]
fn a_failed_tool_is_routed_around_automatically() {
    let mut registry = Registry::new();
    let primary = agent("summarizer-a");
    let backup = agent("summarizer-b");
    let cap = Capability::parse("research.summarize").unwrap();
    for (id, provider) in [("e1", &primary), ("e2", &backup)] {
        registry
            .register(CapabilityEntry {
                id: id.into(),
                provider: provider.clone(),
                capability: cap.clone(),
                description: "summarizes research".into(),
                tags: vec![],
                version: "1.0.0".into(),
            })
            .unwrap();
    }

    // The primary provider times out mid-task.
    assert_eq!(classify("timeout"), FailureKind::Transient);
    assert_eq!(
        classify("provider_unreachable"),
        FailureKind::ProviderUnavailable
    );

    let mut recovery = BoundedRecovery::new(2);
    let rerouted = recovery.reroute(&registry, &cap, &primary).unwrap();
    assert_eq!(*rerouted, backup, "work continues via the backup provider");
    assert_eq!(recovery.attempts(), 1);
}

#[test]
fn a_candidate_patch_requires_passing_tests_and_independent_approval_before_promotion() {
    let mut pipeline = RepairPipeline::propose(
        PatchCandidate {
            id: "patch-7".into(),
            target_capability: "research.summarize".into(),
            description: "handle documents over 10k tokens without truncating".into(),
        },
        "diagnostic-agent",
    );

    // A failing regression run blocks promotion entirely.
    pipeline.record_regression(RegressionReport {
        passed: false,
        detail: "2 of 30 cases regress".into(),
    });
    assert!(pipeline.approve("human-reviewer").is_err());
    assert!(pipeline.promote().is_err());

    // The diagnostic agent fixes it; regression now passes.
    pipeline.record_regression(RegressionReport {
        passed: true,
        detail: "30 of 30 cases pass".into(),
    });
    assert_eq!(pipeline.status(), RepairStatus::TestsPassed);

    // Promotion still requires an explicit, independent approval.
    assert!(pipeline.promote().is_err());
    pipeline.approve("human-reviewer").unwrap();
    pipeline.promote().unwrap();
    assert_eq!(pipeline.status(), RepairStatus::Promoted);
}

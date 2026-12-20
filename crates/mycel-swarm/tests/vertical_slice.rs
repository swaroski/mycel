//! Phase 1 acceptance tests: dynamic discovery, on-demand spawning, budget
//! protection, and crash recovery from checkpoint, wired end-to-end through
//! registry + policy + swarm + audit rather than as isolated unit tests.

use mycel_audit::{AuditLog, AuditRecord, MemoryAudit};
use mycel_core::{
    AgentId, AuthorizationRequest, Capability, DelegationLink, GrantedAuthority, Outcome,
    RequestContext, ResourcePattern, TrustDomain,
};
use mycel_policy::PolicySet;
use mycel_registry::{CapabilityEntry, DiscoveryQuery, Registry};
use mycel_swarm::{AgentLifecycle, AgentState, SpawnLedger, SpawnRequest, SwarmBudget, TaskState};

const POLICY: &str = r#"
apiVersion: mycel.dev/v1alpha1
kind: Policy
id: vertical-slice-v1
subjects:
  - organization: xyz.com
rules:
  - { action: research.summarize, effect: allow, conditions: { max_value: 100 } }
  - { action: payment.execute, effect: deny }
"#;

fn agent(path: &str) -> AgentId {
    AgentId::parse(&format!("spiffe://xyz.com/agents/{path}")).unwrap()
}

fn request(subject: AgentId, action: &str, value: Option<u64>) -> AuthorizationRequest {
    let link = DelegationLink {
        grant_id: "g1".into(),
        issuer: "orchestrator".into(),
        subject: subject.clone(),
        capabilities: vec![],
        expires_at: chrono::Utc::now(),
    };
    AuthorizationRequest {
        request_id: uuid::Uuid::new_v4(),
        timestamp: chrono::Utc::now(),
        subject,
        actor: None,
        organization: TrustDomain::parse("xyz.com").unwrap(),
        action: Capability::parse(action).unwrap(),
        resource: ResourcePattern::parse("research://web/*").unwrap(),
        purpose: None,
        delegation_chain: vec![link],
        authority: GrantedAuthority {
            capabilities: vec![],
            resources: vec![],
            max_value: None,
            expires_at: chrono::Utc::now(),
        },
        context: RequestContext {
            value,
            ..Default::default()
        },
    }
}

/// Discovery -> policy gate -> budget-bounded spawn -> lifecycle -> audit,
/// all on the happy path.
#[test]
fn discovers_authorizes_and_spawns_within_budget() {
    let mut registry = Registry::new();
    let provider = agent("research-worker");
    registry
        .register(CapabilityEntry {
            id: "xyz.com/research-summarize/v1".into(),
            provider: provider.clone(),
            capability: Capability::parse("research.summarize").unwrap(),
            description: "summarizes web research".into(),
            tags: vec![],
            version: "1.0.0".into(),
        })
        .unwrap();

    // 1. Dynamic discovery.
    let found = registry.discover(&DiscoveryQuery {
        capability: Some(Capability::parse("research.*").unwrap()),
        ..Default::default()
    });
    assert_eq!(found.len(), 1);
    assert_eq!(found[0].provider, provider);

    // 2. Discovery alone does not authorize; policy is the gate.
    let policy = PolicySet::from_yaml(POLICY).unwrap();
    let decision = policy.evaluate(&request(provider.clone(), "research.summarize", Some(10)));
    assert_eq!(decision.outcome, Outcome::Allow);

    let audit = MemoryAudit::new();
    let mut record = AuditRecord::new("policy.decision");
    record.agent = Some(provider.as_str().to_string());
    record.action = Some("research.summarize".into());
    record.decision = Some(decision.outcome);
    audit.append(record).unwrap();

    // 3. On-demand spawn, budget-bounded.
    let mut ledger = SpawnLedger::new(SwarmBudget {
        max_concurrent_agents: 2,
        max_depth: 2,
        max_total_cost: 100,
    });
    ledger
        .try_reserve(&SpawnRequest {
            parent: None,
            depth: 0,
            estimated_cost: 10,
        })
        .unwrap();

    let mut lifecycle = AgentLifecycle::new();
    lifecycle.transition(AgentState::Ready).unwrap();
    lifecycle.transition(AgentState::Running).unwrap();
    assert_eq!(lifecycle.state(), AgentState::Running);

    let mut audit_record = AuditRecord::new("agent.spawned");
    audit_record.agent = Some(provider.as_str().to_string());
    audit.append(audit_record).unwrap();

    // 4. Hash-chained audit trail is tamper-evident end to end.
    assert_eq!(audit.verify().unwrap(), 2);
}

/// Budget protection: a spawn beyond the ledger's limits is rejected, not
/// silently throttled.
#[test]
fn budget_rejects_spawn_beyond_limits() {
    let mut ledger = SpawnLedger::new(SwarmBudget {
        max_concurrent_agents: 1,
        max_depth: 1,
        max_total_cost: 50,
    });
    ledger
        .try_reserve(&SpawnRequest {
            parent: None,
            depth: 0,
            estimated_cost: 50,
        })
        .unwrap();

    // Second concurrent agent exceeds max_concurrent_agents.
    let err = ledger
        .try_reserve(&SpawnRequest {
            parent: None,
            depth: 0,
            estimated_cost: 1,
        })
        .unwrap_err();
    assert_eq!(ledger.active_agents(), 1);
    assert_eq!(ledger.spent_cost(), 50);
    let _ = err;
}

/// Crash recovery: a task's progress is durable across a serialize/
/// deserialize round trip (simulating a process crash and restart), not
/// dependent on any in-memory LLM context.
#[test]
fn task_resumes_from_checkpoint_after_simulated_crash() {
    let now = chrono::Utc::now();
    let owner = agent("research-worker");
    let mut task = TaskState::new(owner, "summarize quarterly filings".into(), now);
    task.checkpoint(
        serde_json::json!({"step": "fetched 3 of 10 documents"}),
        now,
    );
    task.checkpoint(
        serde_json::json!({"step": "summarized 3 of 10 documents"}),
        now,
    );

    // Simulate a crash: serialize to bytes, drop the original, reload.
    let bytes = serde_json::to_vec(&task).unwrap();
    drop(task);
    let recovered: TaskState = serde_json::from_slice(&bytes).unwrap();

    assert_eq!(
        recovered.resume_data().unwrap(),
        &serde_json::json!({"step": "summarized 3 of 10 documents"})
    );
}

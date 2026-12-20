//! Phase 6 acceptance test: a single reference swarm scenario wiring every
//! crate built so far into one coherent flow, end to end, against the real
//! crates (no mocks). This is the platform's proof that anybody can build
//! a swarm on it — Genesis/trading-style specs are one future consumer of
//! this same flow, not a separate build.
//!
//! Flow: discovery -> policy -> delegation -> budget-bounded spawn ->
//! peer task claiming + independent verification -> outbound federation
//! to a partner domain -> simulated provider failure + bounded reroute ->
//! a learned recovery procedure promoted and reused by a later task.

use mycel_core::{
    AgentId, AuthorizationRequest, Capability, DelegationLink, GrantedAuthority, Outcome,
    RequestContext, ResourcePattern, TrustDomain,
};
use mycel_federation::{OutboundPolicy, OutboundRule, delegate_to_external, export_discoverable};
use mycel_grant::{Confirmation, DelegationSpec, GrantClaims, KeyPair};
use mycel_healing::{BoundedRecovery, FailureKind, classify};
use mycel_learning::{EvaluationReport, PromotionPipeline};
use mycel_memory::{EpisodicRecord, MemoryStore, ProceduralSkill};
use mycel_messaging::{Publication, TaskBoard, TopicBoard};
use mycel_policy::PolicySet;
use mycel_registry::{CapabilityEntry, DiscoveryQuery, Registry};
use mycel_swarm::{AgentLifecycle, AgentState, SpawnLedger, SpawnRequest, SwarmBudget};

const POLICY: &str = r#"
apiVersion: mycel.dev/v1alpha1
kind: Policy
id: reference-swarm-v1
subjects:
  - organization: xyz.com
rules:
  - { action: research.summarize, effect: allow, conditions: { max_value: 100 } }
  - { action: payment.execute, effect: deny }
"#;

fn agent(path: &str) -> AgentId {
    AgentId::parse(&format!("spiffe://xyz.com/agents/{path}")).unwrap()
}

fn domain(s: &str) -> TrustDomain {
    TrustDomain::parse(s).unwrap()
}

#[test]
fn a_reference_swarm_runs_the_full_platform_end_to_end() {
    // 1. Discovery: an internal worker's capability is findable before any
    //    authorization decision is made.
    let mut registry = Registry::new();
    let worker_a = agent("summarizer-a");
    let worker_b = agent("summarizer-b");
    let cap = Capability::parse("research.summarize").unwrap();
    for (id, provider) in [("e1", &worker_a), ("e2", &worker_b)] {
        registry
            .register(CapabilityEntry {
                id: id.into(),
                provider: provider.clone(),
                capability: cap.clone(),
                description: "summarizes web research".into(),
                tags: vec![],
                version: "1.0.0".into(),
            })
            .unwrap();
    }
    let found = registry.discover(&DiscoveryQuery {
        capability: Some(Capability::parse("research.*").unwrap()),
        ..Default::default()
    });
    assert_eq!(found.len(), 2);

    // 2. Policy: discovery alone doesn't authorize; the deterministic
    //    policy engine is the actual gate.
    let policy = PolicySet::from_yaml(POLICY).unwrap();
    let link = DelegationLink {
        grant_id: "g1".into(),
        issuer: "orchestrator".into(),
        subject: worker_a.clone(),
        capabilities: vec![],
        expires_at: chrono::Utc::now(),
    };
    let request = AuthorizationRequest {
        request_id: uuid::Uuid::new_v4(),
        timestamp: chrono::Utc::now(),
        subject: worker_a.clone(),
        actor: None,
        organization: domain("xyz.com"),
        action: cap.clone(),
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
            value: Some(10),
            ..Default::default()
        },
    };
    assert_eq!(policy.evaluate(&request).outcome, Outcome::Allow);

    // 3. Budget-bounded spawn.
    let mut ledger = SpawnLedger::new(SwarmBudget {
        max_concurrent_agents: 3,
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

    // 4. Peer collaboration: the spawned worker and a peer race for a
    //    shared task; a different peer independently verifies it.
    let mut board = TaskBoard::new();
    board.post("t1", "summarize competitor filings");
    board.claim("t1", worker_a.clone()).unwrap();
    board.complete("t1", &worker_a).unwrap();
    board.verify("t1", &worker_b, true).unwrap();

    let mut topics = TopicBoard::new();
    let coordinator = agent("coordinator");
    topics.subscribe("t1.results", coordinator.clone());
    topics.publish(Publication {
        topic: "t1.results".into(),
        publisher: worker_a.clone(),
        body: serde_json::json!({"task": "t1", "status": "verified"}),
    });
    assert_eq!(topics.poll("t1.results", &coordinator).unwrap().len(), 1);

    // 5. Federation: the verified capability is delegated to a partner
    //    domain without exposing the internal worker's identity.
    let outbound = OutboundPolicy::new(vec![OutboundRule {
        capability: cap.clone(),
        domains: vec![domain("partner.com")],
    }]);
    let exported = export_discoverable(&registry, &outbound, &domain("partner.com"));
    assert_eq!(exported.len(), 2);
    assert!(exported.iter().all(|c| c.capability == cap));

    let root_key = KeyPair::generate();
    let root = GrantClaims {
        jti: "root".into(),
        iss: "xyz.com".into(),
        sub: agent("orchestrator"),
        act: None,
        org: domain("xyz.com"),
        aud: vec!["xyz.com".into(), "partner.com".into()],
        cap: vec![cap.clone()],
        res: vec![ResourcePattern::parse("research://*").unwrap()],
        dcap: vec![cap.clone()],
        purpose: None,
        iat: 0,
        nbf: 0,
        exp: 1_000_000,
        mdd: 2,
        prt: None,
        max_value: None,
        cnf: Confirmation {
            jwk: root_key.public_jwk(),
        },
    };
    let root_token = mycel_grant::sign_grant(&root, &root_key).unwrap();
    let bridge_key = KeyPair::generate();
    let spec = DelegationSpec {
        sub: agent("partner-com-bridge"),
        holder: bridge_key.public_jwk(),
        cap: vec![cap.clone()],
        res: None,
        dcap: vec![],
        mdd: 0,
        ttl_seconds: 300,
        aud: None,
        max_value: None,
    };
    let child = delegate_to_external(
        &root,
        &root_token,
        &domain("partner.com"),
        spec,
        &outbound,
        50,
    )
    .unwrap();
    assert_eq!(child.aud, vec!["partner.com".to_string()]);
    assert_ne!(child.sub, worker_a);

    // 6. Self-healing: worker_a fails mid-task; recovery reroutes to
    //    worker_b within budget rather than retrying the dead provider.
    assert_eq!(
        classify("provider_unreachable"),
        FailureKind::ProviderUnavailable
    );
    let mut recovery = BoundedRecovery::new(2);
    let alternate = recovery.reroute(&registry, &cap, &worker_a).unwrap();
    assert_eq!(*alternate, worker_b);

    // 7. Continual learning: the recovery procedure just used is proposed,
    //    independently evaluated, promoted, and reused by a later task.
    let mut memory = MemoryStore::new();
    memory.record_episode(EpisodicRecord {
        task_id: "t1".into(),
        summary: "summarizer-a unreachable; rerouted to summarizer-b".into(),
        recorded_at: chrono::Utc::now(),
    });
    let skill = ProceduralSkill {
        name: "handle_provider_unreachable".into(),
        version: 1,
        steps: serde_json::json!({"action": "reroute_to_alternate_provider"}),
    };
    let mut pipeline = PromotionPipeline::propose(skill, "diagnostic-agent");
    pipeline.record_evaluation(EvaluationReport {
        passed: true,
        detail: "replayed successfully against t1's recorded context".into(),
    });
    pipeline.promote(&mut memory, "evaluator-agent").unwrap();

    let reused = memory
        .get_skill("handle_provider_unreachable")
        .expect("a later task reuses the procedure learned from this swarm's own recovery");
    assert_eq!(
        reused.steps,
        serde_json::json!({"action": "reroute_to_alternate_provider"})
    );
}

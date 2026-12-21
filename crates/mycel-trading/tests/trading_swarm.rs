//! Genesis acceptance test: the same platform proven generic by
//! `mycel-examples`'s reference swarm, applied to a trading domain instead
//! of a research-summarizer one. Mirrors that test's stage order —
//! discovery -> policy -> delegation -> budget-bounded spawn -> peer task
//! claiming + independent verification -> outbound federation to a
//! counterparty -> simulated provider failure + bounded reroute -> a
//! learned recovery procedure promoted and reused — with one addition:
//! an explicit assertion that `payment.execute` is never self-authorizable
//! by a trading agent, however the quote it priced turned out.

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

// Exactly the trading policy already published in README.md §05.
const POLICY: &str = r#"
apiVersion: mycel.dev/v1alpha1
kind: Policy
id: abc-supplier-v1
subjects:
  - organization: xyz.com
rules:
  - { id: read-inventory, action: inventory.read, resource: "supplier://abc/*", effect: allow }
  - { action: quote.create, effect: allow, conditions: { max_value: 100000 } }
  - { action: quote.create, effect: approval, conditions: { value_above: 100000 } }
  - { action: payment.execute, effect: deny }
"#;

fn agent(path: &str) -> AgentId {
    AgentId::parse(&format!("spiffe://xyz.com/agents/{path}")).unwrap()
}

fn domain(s: &str) -> TrustDomain {
    TrustDomain::parse(s).unwrap()
}

fn quote_request(cap: &Capability, subject: &AgentId, value: u64) -> AuthorizationRequest {
    AuthorizationRequest {
        request_id: uuid::Uuid::new_v4(),
        timestamp: chrono::Utc::now(),
        subject: subject.clone(),
        actor: None,
        organization: domain("xyz.com"),
        action: cap.clone(),
        resource: ResourcePattern::parse("supplier://abc/quotes/*").unwrap(),
        purpose: None,
        delegation_chain: vec![DelegationLink {
            grant_id: "g1".into(),
            issuer: "orchestrator".into(),
            subject: subject.clone(),
            capabilities: vec![],
            expires_at: chrono::Utc::now(),
        }],
        authority: GrantedAuthority {
            capabilities: vec![],
            resources: vec![],
            max_value: None,
            expires_at: chrono::Utc::now(),
        },
        context: RequestContext {
            value: Some(value),
            ..Default::default()
        },
    }
}

#[test]
fn a_trading_swarm_runs_the_full_platform_end_to_end() {
    // 1. Discovery: two pricing engines advertise the same quoting capability.
    let mut registry = Registry::new();
    let pricing_a = agent("pricing-engine-a");
    let pricing_b = agent("pricing-engine-b");
    let cap = Capability::parse("quote.create").unwrap();
    for (id, provider) in [("e1", &pricing_a), ("e2", &pricing_b)] {
        registry
            .register(CapabilityEntry {
                id: id.into(),
                provider: provider.clone(),
                capability: cap.clone(),
                description: "prices a quote against live market data".into(),
                tags: vec![],
                version: "1.0.0".into(),
            })
            .unwrap();
    }
    let found = registry.discover(&DiscoveryQuery {
        capability: Some(Capability::parse("quote.*").unwrap()),
        ..Default::default()
    });
    assert_eq!(found.len(), 2);

    // 2. Policy: a quote within the limit is allowed; above it, requires
    //    approval; payment execution is never self-authorizable, no matter
    //    the quote's value.
    let policy = PolicySet::from_yaml(POLICY).unwrap();
    assert_eq!(
        policy
            .evaluate(&quote_request(&cap, &pricing_a, 500))
            .outcome,
        Outcome::Allow
    );
    assert_eq!(
        policy
            .evaluate(&quote_request(&cap, &pricing_a, 250_000))
            .outcome,
        Outcome::RequireApproval
    );
    let payment_cap = Capability::parse("payment.execute").unwrap();
    assert_eq!(
        policy
            .evaluate(&quote_request(&payment_cap, &pricing_a, 500))
            .outcome,
        Outcome::Deny
    );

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

    // 4. Peer collaboration: pricing-engine-a prices a quote; risk-desk — a
    //    different agent — independently verifies it before it counts as done.
    let mut board = TaskBoard::new();
    board.post("q1", "price a quote for 10,000 units of abc widgets");
    board.claim("q1", pricing_a.clone()).unwrap();
    board.complete("q1", &pricing_a).unwrap();
    let risk_desk = agent("risk-desk");
    board.verify("q1", &risk_desk, true).unwrap();

    let mut topics = TopicBoard::new();
    let coordinator = agent("coordinator");
    topics.subscribe("q1.results", coordinator.clone());
    topics.publish(Publication {
        topic: "q1.results".into(),
        publisher: pricing_a.clone(),
        body: serde_json::json!({"task": "q1", "status": "verified"}),
    });
    assert_eq!(topics.poll("q1.results", &coordinator).unwrap().len(), 1);

    // 5. Federation: the verified quoting capability is delegated to a
    //    counterparty domain without exposing the internal pricing engine's
    //    identity.
    let outbound = OutboundPolicy::new(vec![OutboundRule {
        capability: cap.clone(),
        domains: vec![domain("counterparty.com")],
    }]);
    let exported = export_discoverable(&registry, &outbound, &domain("counterparty.com"));
    assert_eq!(exported.len(), 2);
    assert!(exported.iter().all(|c| c.capability == cap));

    let root_key = KeyPair::generate();
    let root = GrantClaims {
        jti: "root".into(),
        iss: "xyz.com".into(),
        sub: agent("orchestrator"),
        act: None,
        org: domain("xyz.com"),
        aud: vec!["xyz.com".into(), "counterparty.com".into()],
        cap: vec![cap.clone()],
        res: vec![ResourcePattern::parse("supplier://abc/*").unwrap()],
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
        sub: agent("counterparty-com-bridge"),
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
        &domain("counterparty.com"),
        spec,
        &outbound,
        50,
    )
    .unwrap();
    assert_eq!(child.aud, vec!["counterparty.com".to_string()]);
    assert_ne!(child.sub, pricing_a);

    // 6. Self-healing: pricing-engine-a's market-data feed goes unreachable
    //    mid-quote; recovery reroutes to pricing-engine-b within budget
    //    rather than retrying the dead feed.
    assert_eq!(
        classify("provider_unreachable"),
        FailureKind::ProviderUnavailable
    );
    let mut recovery = BoundedRecovery::new(2);
    let alternate = recovery.reroute(&registry, &cap, &pricing_a).unwrap();
    assert_eq!(*alternate, pricing_b);

    // 7. Continual learning: the recovery procedure just used is proposed,
    //    independently evaluated, promoted, and reused by a later quote.
    let mut memory = MemoryStore::new();
    memory.record_episode(EpisodicRecord {
        task_id: "q1".into(),
        summary: "pricing-engine-a's market-data feed unreachable; rerouted to pricing-engine-b"
            .into(),
        recorded_at: chrono::Utc::now(),
    });
    let skill = ProceduralSkill {
        name: "handle_market_data_outage".into(),
        version: 1,
        steps: serde_json::json!({"action": "reroute_to_alternate_provider"}),
    };
    let mut pipeline = PromotionPipeline::propose(skill, "diagnostic-agent");
    pipeline.record_evaluation(EvaluationReport {
        passed: true,
        detail: "replayed successfully against q1's recorded context".into(),
    });
    pipeline.promote(&mut memory, "evaluator-agent").unwrap();

    let reused = memory
        .get_skill("handle_market_data_outage")
        .expect("a later quote reuses the procedure learned from this swarm's own recovery");
    assert_eq!(
        reused.steps,
        serde_json::json!({"action": "reroute_to_alternate_provider"})
    );
}

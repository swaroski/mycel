//! Phase 3 acceptance test: an internal agent delegates narrowed authority
//! to an authorized external agent without exposing internal
//! infrastructure — the partner never learns the internal provider's
//! identity, and the resulting grant cannot be replayed inside our own
//! organization.

use mycel_core::{AgentId, Capability, ResourcePattern, TrustDomain};
use mycel_federation::{OutboundPolicy, OutboundRule, delegate_to_external, export_discoverable};
use mycel_grant::{Confirmation, DelegationSpec, GrantClaims, KeyPair};
use mycel_registry::{CapabilityEntry, Registry};

fn domain(s: &str) -> TrustDomain {
    TrustDomain::parse(s).unwrap()
}

fn agent(path: &str) -> AgentId {
    AgentId::parse(&format!("spiffe://xyz.com/agents/{path}")).unwrap()
}

#[test]
fn external_partner_discovers_and_is_delegated_a_capability_without_seeing_internals() {
    // Internal state: a registry entry naming a real internal provider, and
    // a root grant our own organization issued to its orchestrator.
    let mut registry = Registry::new();
    let internal_provider = agent("internal-research-worker");
    registry
        .register(CapabilityEntry {
            id: "xyz.com/research-summarize/v1".into(),
            provider: internal_provider.clone(),
            capability: Capability::parse("research.summarize").unwrap(),
            description: "summarizes web research".into(),
            tags: vec![],
            version: "1.0.0".into(),
        })
        .unwrap();
    registry
        .register(CapabilityEntry {
            id: "xyz.com/payment-execute/v1".into(),
            provider: agent("internal-payment-worker"),
            capability: Capability::parse("payment.execute").unwrap(),
            description: "executes payments".into(),
            tags: vec![],
            version: "1.0.0".into(),
        })
        .unwrap();

    let policy = OutboundPolicy::new(vec![OutboundRule {
        capability: Capability::parse("research.summarize").unwrap(),
        domains: vec![domain("partner.com")],
    }]);

    // 1. The external partner discovers only what's permitted, and never
    // sees who inside our organization actually provides it.
    let discovered = export_discoverable(&registry, &policy, &domain("partner.com"));
    assert_eq!(discovered.len(), 1);
    assert_eq!(discovered[0].capability.as_str(), "research.summarize");
    // `payment.execute` never crosses the boundary at all.
    assert!(
        discovered
            .iter()
            .all(|c| c.capability.as_str() != "payment.execute")
    );

    // 2. An internal orchestrator delegates exactly the discovered
    // capability to a federation bridge scoped to the partner's domain.
    let root_key = KeyPair::generate();
    let root = GrantClaims {
        jti: "root".into(),
        iss: "xyz.com".into(),
        sub: agent("orchestrator"),
        act: None,
        org: domain("xyz.com"),
        aud: vec!["xyz.com".into(), "partner.com".into()],
        cap: vec![Capability::parse("research.*").unwrap()],
        res: vec![ResourcePattern::parse("research://*").unwrap()],
        dcap: vec![Capability::parse("research.*").unwrap()],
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
        cap: vec![discovered[0].capability.clone()],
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
        &policy,
        50,
    )
    .unwrap();

    // The external agent receives only the narrowed capability and an
    // audience pinned to its own domain — never the internal provider's
    // identity, and never an audience that would let our own gateways
    // accept this grant as if it were internal.
    assert_eq!(
        child.cap,
        vec![Capability::parse("research.summarize").unwrap()]
    );
    assert_eq!(child.aud, vec!["partner.com".to_string()]);
    assert_ne!(child.sub, internal_provider);
}

#[test]
fn a_capability_withheld_from_discovery_cannot_be_delegated_either() {
    let policy = OutboundPolicy::new(vec![OutboundRule {
        capability: Capability::parse("research.summarize").unwrap(),
        domains: vec![domain("partner.com")],
    }]);

    let root_key = KeyPair::generate();
    let root = GrantClaims {
        jti: "root".into(),
        iss: "xyz.com".into(),
        sub: agent("orchestrator"),
        act: None,
        org: domain("xyz.com"),
        aud: vec!["xyz.com".into(), "partner.com".into()],
        cap: vec![Capability::parse("payment.*").unwrap()],
        res: vec![],
        dcap: vec![Capability::parse("payment.*").unwrap()],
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
        cap: vec![Capability::parse("payment.execute").unwrap()],
        res: None,
        dcap: vec![],
        mdd: 0,
        ttl_seconds: 300,
        aud: None,
        max_value: None,
    };

    assert!(
        delegate_to_external(
            &root,
            &root_token,
            &domain("partner.com"),
            spec,
            &policy,
            50
        )
        .is_err()
    );
}

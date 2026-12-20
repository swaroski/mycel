//! Delegating narrowed authority to a federation bridge for an external
//! trust domain. This never invents new authorization logic — it is the
//! same `child_claims` attenuation `mycel-grant` already enforces for
//! internal delegation, plus one more gate: the outbound policy decides
//! whether a capability may leave the organization at all, and the
//! delegation's audience is pinned to exactly the external domain so the
//! resulting grant can never be replayed at an internal gateway.
//!
//! `mycel-grant`'s chain model requires a grant's subject to stay within
//! the issuing organization's trust domain (`GrantClaims::org`), matching
//! SPIFFE federation practice: an organization mints a domain-local
//! representative identity (e.g. `partner-com-bridge`) for crossing into a
//! specific external domain, rather than issuing a grant whose subject is
//! literally an identity in someone else's trust domain.

use mycel_core::{Capability, TrustDomain};
use mycel_grant::{DelegationSpec, GrantClaims};

use crate::outbound::OutboundPolicy;

#[derive(Debug, thiserror::Error, PartialEq, Eq)]
pub enum FederationError {
    #[error("capability {0} may not be shared with {1}")]
    NotPermittedForDomain(String, String),
    #[error("delegation rejected: {0:?}")]
    Grant(mycel_core::ReasonCode),
}

/// Builds and attenuates a child grant for a federation bridge scoped to
/// `target_domain`. Every capability in `spec.cap` must be allowed outbound
/// to that domain, or this fails closed before `mycel-grant` is even
/// consulted. The caller's `spec.aud` is ignored and replaced with
/// `[target_domain]` — an external delegation is never also valid for an
/// internal audience. `target_domain` must already be in the parent
/// grant's `aud`, since a child's audience can only narrow, never add one.
pub fn delegate_to_external(
    parent: &GrantClaims,
    parent_token: &str,
    target_domain: &TrustDomain,
    mut spec: DelegationSpec,
    policy: &OutboundPolicy,
    now: i64,
) -> Result<GrantClaims, FederationError> {
    for cap in &spec.cap {
        if !policy.permits(target_domain, cap) {
            return Err(FederationError::NotPermittedForDomain(
                capability_str(cap),
                target_domain.as_str().to_string(),
            ));
        }
    }
    spec.aud = Some(vec![target_domain.as_str().to_string()]);
    mycel_grant::child_claims(parent, parent_token, spec, now).map_err(FederationError::Grant)
}

fn capability_str(cap: &Capability) -> String {
    cap.as_str().to_string()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::outbound::OutboundRule;
    use mycel_core::{AgentId, ResourcePattern};
    use mycel_grant::{Confirmation, KeyPair};

    fn domain(s: &str) -> TrustDomain {
        TrustDomain::parse(s).unwrap()
    }

    fn agent(path: &str) -> AgentId {
        AgentId::parse(&format!("spiffe://xyz.com/agents/{path}")).unwrap()
    }

    fn root_claims(holder: mycel_grant::Jwk) -> GrantClaims {
        GrantClaims {
            jti: "root".into(),
            iss: "xyz.com".into(),
            sub: agent("internal-orchestrator"),
            act: None,
            org: domain("xyz.com"),
            // The root grant pre-declares every domain it may ever be
            // presented to; federation narrows down to exactly one of them.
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
            cnf: Confirmation { jwk: holder },
        }
    }

    fn policy() -> OutboundPolicy {
        OutboundPolicy::new(vec![OutboundRule {
            capability: Capability::parse("research.summarize").unwrap(),
            domains: vec![domain("partner.com")],
        }])
    }

    #[test]
    fn delegates_an_allowed_capability_scoped_to_the_external_domain_only() {
        let parent_key = KeyPair::generate();
        let child_key = KeyPair::generate();
        let parent = root_claims(parent_key.public_jwk());
        let parent_token = mycel_grant::sign_grant(&parent, &parent_key).unwrap();

        let spec = DelegationSpec {
            sub: agent("partner-com-bridge"),
            holder: child_key.public_jwk(),
            cap: vec![Capability::parse("research.summarize").unwrap()],
            res: None,
            dcap: vec![],
            mdd: 0,
            ttl_seconds: 300,
            aud: Some(vec!["xyz.com".into()]), // deliberately wrong; must be overridden
            max_value: None,
        };

        let child = delegate_to_external(
            &parent,
            &parent_token,
            &domain("partner.com"),
            spec,
            &policy(),
            100,
        )
        .unwrap();

        // The internal-infrastructure identity never appears in the
        // delegation handed to the external agent.
        assert_eq!(child.aud, vec!["partner.com".to_string()]);
        assert_ne!(child.aud, vec!["xyz.com".to_string()]);
    }

    #[test]
    fn a_capability_not_permitted_outbound_is_refused_before_grant_logic_runs() {
        let parent_key = KeyPair::generate();
        let child_key = KeyPair::generate();
        let parent = root_claims(parent_key.public_jwk());
        let parent_token = mycel_grant::sign_grant(&parent, &parent_key).unwrap();

        let spec = DelegationSpec {
            sub: agent("partner-com-bridge"),
            holder: child_key.public_jwk(),
            cap: vec![Capability::parse("research.internal_only").unwrap()],
            res: None,
            dcap: vec![],
            mdd: 0,
            ttl_seconds: 300,
            aud: None,
            max_value: None,
        };

        let err = delegate_to_external(
            &parent,
            &parent_token,
            &domain("partner.com"),
            spec,
            &policy(),
            100,
        )
        .unwrap_err();
        assert_eq!(
            err,
            FederationError::NotPermittedForDomain(
                "research.internal_only".into(),
                "partner.com".into()
            )
        );
    }
}

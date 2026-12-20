//! Outbound data-sharing policy: what this organization is willing to
//! advertise to a given external trust domain. This is a separate, narrower
//! gate than `mycel-policy` — it decides what crosses the organization
//! boundary at all, before any invocation-time authorization question even
//! arises.

use mycel_core::{Capability, TrustDomain};
use mycel_registry::Registry;
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone)]
pub struct OutboundRule {
    /// Capability pattern permitted to be shared (e.g. `research.*`).
    pub capability: Capability,
    /// External domains this rule applies to.
    pub domains: Vec<TrustDomain>,
}

/// Which capabilities may be advertised to which external trust domains.
/// Anything not matched by a rule is never shared, by default.
#[derive(Debug, Clone, Default)]
pub struct OutboundPolicy {
    rules: Vec<OutboundRule>,
}

impl OutboundPolicy {
    pub fn new(rules: Vec<OutboundRule>) -> Self {
        Self { rules }
    }

    pub fn permits(&self, domain: &TrustDomain, capability: &Capability) -> bool {
        self.rules
            .iter()
            .any(|r| r.domains.contains(domain) && r.capability.covers(capability))
    }
}

/// A capability advertised to an external domain. Deliberately omits the
/// internal provider's `AgentId`, its resource patterns and any other
/// internal-infrastructure detail — an external caller learns only that a
/// capability exists, never who inside the organization serves it.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct PublicCapability {
    pub capability: Capability,
    pub description: String,
}

/// Filters the internal registry down to what's permitted to cross into
/// `requester_domain`, stripping all internal identity.
pub fn export_discoverable(
    registry: &Registry,
    policy: &OutboundPolicy,
    requester_domain: &TrustDomain,
) -> Vec<PublicCapability> {
    registry
        .discover(&mycel_registry::DiscoveryQuery::default())
        .into_iter()
        .filter(|entry| policy.permits(requester_domain, &entry.capability))
        .map(|entry| PublicCapability {
            capability: entry.capability.clone(),
            description: entry.description.clone(),
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use mycel_core::AgentId;
    use mycel_registry::CapabilityEntry;

    fn domain(s: &str) -> TrustDomain {
        TrustDomain::parse(s).unwrap()
    }

    fn registry_with(cap: &str) -> Registry {
        let mut reg = Registry::new();
        reg.register(CapabilityEntry {
            id: "xyz.com/e1".into(),
            provider: AgentId::parse("spiffe://xyz.com/agents/internal-worker").unwrap(),
            capability: Capability::parse(cap).unwrap(),
            description: "a capability".into(),
            tags: vec![],
            version: "1.0.0".into(),
        })
        .unwrap();
        reg
    }

    #[test]
    fn only_permitted_capabilities_cross_the_boundary() {
        let reg = registry_with("research.summarize");
        let policy = OutboundPolicy::new(vec![OutboundRule {
            capability: Capability::parse("research.*").unwrap(),
            domains: vec![domain("partner.com")],
        }]);

        let exported = export_discoverable(&reg, &policy, &domain("partner.com"));
        assert_eq!(exported.len(), 1);
        assert_eq!(exported[0].capability.as_str(), "research.summarize");

        // A domain with no rule sees nothing at all.
        assert!(export_discoverable(&reg, &policy, &domain("other.com")).is_empty());
    }

    #[test]
    fn exported_entries_never_carry_the_internal_provider_identity() {
        let reg = registry_with("research.summarize");
        let policy = OutboundPolicy::new(vec![OutboundRule {
            capability: Capability::parse("research.*").unwrap(),
            domains: vec![domain("partner.com")],
        }]);
        let exported = export_discoverable(&reg, &policy, &domain("partner.com"));
        // PublicCapability has no `provider` field at all -- this is a
        // compile-time guarantee, not just a runtime check, but we assert
        // the shape explicitly here as documentation.
        assert_eq!(
            exported[0],
            PublicCapability {
                capability: Capability::parse("research.summarize").unwrap(),
                description: "a capability".into(),
            }
        );
    }

    #[test]
    fn an_unlisted_capability_is_withheld_even_for_a_known_partner() {
        let reg = registry_with("payment.execute");
        let policy = OutboundPolicy::new(vec![OutboundRule {
            capability: Capability::parse("research.*").unwrap(),
            domains: vec![domain("partner.com")],
        }]);
        assert!(export_discoverable(&reg, &policy, &domain("partner.com")).is_empty());
    }
}

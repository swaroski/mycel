//! Capability discovery registry.
//!
//! Discovery is deliberately separate from authorization: an agent may find
//! a `CapabilityEntry` here and still be denied it by `mycel-policy`. This
//! crate never grants anything — it only answers "what exists and who
//! provides it."

#![forbid(unsafe_code)]

use mycel_core::{AgentId, Capability, TrustDomain};
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Copy, PartialEq, Eq, thiserror::Error)]
pub enum RegistryError {
    #[error("capability entry id already registered by a different provider")]
    ProviderMismatch,
}

/// One discoverable capability, advertised by exactly one provider agent.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CapabilityEntry {
    /// Stable identifier for this advertisement, e.g. `"abc.com/inventory-read/v1"`.
    pub id: String,
    pub provider: AgentId,
    pub capability: Capability,
    pub description: String,
    #[serde(default)]
    pub tags: Vec<String>,
    pub version: String,
}

#[derive(Debug, Clone, Default)]
pub struct DiscoveryQuery {
    /// Matches entries whose capability is covered by this pattern.
    pub capability: Option<Capability>,
    pub tag: Option<String>,
    pub provider: Option<AgentId>,
}

/// In-memory capability registry. A persistent/networked registry wraps the
/// same `register`/`discover` contract.
#[derive(Debug, Default)]
pub struct Registry {
    entries: Vec<CapabilityEntry>,
}

impl Registry {
    pub fn new() -> Self {
        Self::default()
    }

    /// Registers or re-registers (by `id`) a capability advertisement.
    /// Re-registering under the same id by a different provider is rejected
    /// rather than silently reassigning ownership.
    pub fn register(&mut self, entry: CapabilityEntry) -> Result<(), RegistryError> {
        if let Some(existing) = self.entries.iter_mut().find(|e| e.id == entry.id) {
            if existing.provider != entry.provider {
                return Err(RegistryError::ProviderMismatch);
            }
            *existing = entry;
            return Ok(());
        }
        self.entries.push(entry);
        Ok(())
    }

    pub fn deregister(&mut self, id: &str) {
        self.entries.retain(|e| e.id != id);
    }

    /// Returns matching entries. Discovery alone never grants the caller
    /// permission to invoke what it finds.
    pub fn discover(&self, query: &DiscoveryQuery) -> Vec<&CapabilityEntry> {
        self.entries
            .iter()
            .filter(|e| {
                query
                    .capability
                    .as_ref()
                    .is_none_or(|c| c.covers(&e.capability))
                    && query.tag.as_ref().is_none_or(|t| e.tags.contains(t))
                    && query.provider.as_ref().is_none_or(|p| &e.provider == p)
            })
            .collect()
    }

    /// Like `discover`, but additionally scoped to one tenant's own trust
    /// domain — a tenant can never see another tenant's entries this way,
    /// even with an otherwise-unrestricted query. Cross-tenant visibility
    /// is only ever intentional and explicit, via `mycel-federation`.
    pub fn discover_within<'a>(
        &'a self,
        tenant: &TrustDomain,
        query: &DiscoveryQuery,
    ) -> Vec<&'a CapabilityEntry> {
        self.discover(query)
            .into_iter()
            .filter(|e| e.provider.trust_domain() == *tenant)
            .collect()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn agent(path: &str) -> AgentId {
        AgentId::parse(&format!("spiffe://xyz.com/agents/{path}")).unwrap()
    }

    fn entry(id: &str, provider: AgentId, cap: &str) -> CapabilityEntry {
        CapabilityEntry {
            id: id.into(),
            provider,
            capability: Capability::parse(cap).unwrap(),
            description: "test capability".into(),
            tags: vec!["research".into()],
            version: "1.0.0".into(),
        }
    }

    #[test]
    fn discovers_by_capability_pattern() {
        let mut reg = Registry::new();
        reg.register(entry("e1", agent("a"), "inventory.read"))
            .unwrap();
        reg.register(entry("e2", agent("b"), "payment.execute"))
            .unwrap();

        let found = reg.discover(&DiscoveryQuery {
            capability: Some(Capability::parse("inventory.*").unwrap()),
            ..Default::default()
        });
        assert_eq!(found.len(), 1);
        assert_eq!(found[0].id, "e1");
    }

    #[test]
    fn discovers_by_tag_and_provider() {
        let mut reg = Registry::new();
        reg.register(entry("e1", agent("a"), "inventory.read"))
            .unwrap();

        assert_eq!(
            reg.discover(&DiscoveryQuery {
                tag: Some("research".into()),
                ..Default::default()
            })
            .len(),
            1
        );
        assert_eq!(
            reg.discover(&DiscoveryQuery {
                tag: Some("missing".into()),
                ..Default::default()
            })
            .len(),
            0
        );
        assert_eq!(
            reg.discover(&DiscoveryQuery {
                provider: Some(agent("a")),
                ..Default::default()
            })
            .len(),
            1
        );
        assert_eq!(
            reg.discover(&DiscoveryQuery {
                provider: Some(agent("other")),
                ..Default::default()
            })
            .len(),
            0
        );
    }

    #[test]
    fn empty_query_returns_everything() {
        let mut reg = Registry::new();
        reg.register(entry("e1", agent("a"), "inventory.read"))
            .unwrap();
        reg.register(entry("e2", agent("b"), "payment.execute"))
            .unwrap();
        assert_eq!(reg.discover(&DiscoveryQuery::default()).len(), 2);
    }

    #[test]
    fn same_provider_can_update_its_own_entry() {
        let mut reg = Registry::new();
        let a = agent("a");
        reg.register(entry("e1", a.clone(), "inventory.read"))
            .unwrap();
        reg.register(entry("e1", a, "inventory.*")).unwrap();
        let found = reg.discover(&DiscoveryQuery::default());
        assert_eq!(found.len(), 1);
        assert_eq!(found[0].capability.as_str(), "inventory.*");
    }

    #[test]
    fn a_different_provider_cannot_hijack_an_existing_id() {
        let mut reg = Registry::new();
        reg.register(entry("e1", agent("a"), "inventory.read"))
            .unwrap();
        let err = reg
            .register(entry("e1", agent("b"), "inventory.read"))
            .unwrap_err();
        assert_eq!(err, RegistryError::ProviderMismatch);
    }

    #[test]
    fn deregister_removes_an_entry() {
        let mut reg = Registry::new();
        reg.register(entry("e1", agent("a"), "inventory.read"))
            .unwrap();
        reg.deregister("e1");
        assert_eq!(reg.discover(&DiscoveryQuery::default()).len(), 0);
    }

    #[test]
    fn discover_within_hides_other_tenants_even_on_a_wildcard_query() {
        let mut reg = Registry::new();
        let tenant_a = AgentId::parse("spiffe://tenant-a.com/agents/worker").unwrap();
        let tenant_b = AgentId::parse("spiffe://tenant-b.com/agents/worker").unwrap();
        reg.register(entry("e1", tenant_a.clone(), "inventory.read"))
            .unwrap();
        reg.register(entry("e2", tenant_b, "inventory.read"))
            .unwrap();

        let found = reg.discover_within(
            &mycel_core::TrustDomain::parse("tenant-a.com").unwrap(),
            &DiscoveryQuery::default(),
        );
        assert_eq!(found.len(), 1);
        assert_eq!(found[0].provider, tenant_a);
    }
}

//! Bounded, automatic recovery from a failed capability invocation: reroute
//! to an alternate provider of the same capability, or restore a task from
//! its last checkpoint. Bounded means a hard attempt limit — this never
//! retries forever hoping a permanent defect goes away on its own.

use mycel_core::{AgentId, Capability};
use mycel_registry::{DiscoveryQuery, Registry};
use std::collections::HashSet;

/// What kind of failure this was, which decides whether automatic recovery
/// is even appropriate.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FailureKind {
    /// Likely to succeed on retry with no change (network blip, timeout).
    Transient,
    /// This specific provider is down; another provider might still work.
    ProviderUnavailable,
    /// Not a one-off: the capability itself is misbehaving regardless of
    /// provider. Automatic recovery should not attempt this — it belongs
    /// in the permanent-repair pipeline instead.
    LikelyPermanentDefect,
}

/// A small, explicit heuristic rather than a hidden classifier: callers can
/// see exactly which failure codes route to automatic recovery versus the
/// repair pipeline, and extend the list deliberately.
pub fn classify(error_code: &str) -> FailureKind {
    match error_code {
        "timeout" | "connection_reset" => FailureKind::Transient,
        "provider_unreachable" | "provider_overloaded" => FailureKind::ProviderUnavailable,
        _ => FailureKind::LikelyPermanentDefect,
    }
}

#[derive(Debug, thiserror::Error, PartialEq, Eq)]
pub enum RecoveryError {
    #[error("attempt budget ({0}) exhausted recovering {1}")]
    AttemptsExhausted(u32, String),
    #[error("no alternate provider of {0} available")]
    NoAlternateProvider(String),
}

/// Tracks recovery attempts for one failed invocation so retries are
/// bounded and never repeat the same failed provider.
#[derive(Debug)]
pub struct BoundedRecovery {
    max_attempts: u32,
    attempts: u32,
    tried_providers: HashSet<AgentId>,
}

impl BoundedRecovery {
    pub fn new(max_attempts: u32) -> Self {
        Self {
            max_attempts,
            attempts: 0,
            tried_providers: HashSet::new(),
        }
    }

    pub fn attempts(&self) -> u32 {
        self.attempts
    }

    /// Finds a provider of `capability` this recovery attempt hasn't tried
    /// yet (starting with `failed_provider`, which is marked as tried
    /// up front), within the attempt budget.
    pub fn reroute<'a>(
        &mut self,
        registry: &'a Registry,
        capability: &Capability,
        failed_provider: &AgentId,
    ) -> Result<&'a AgentId, RecoveryError> {
        self.tried_providers.insert(failed_provider.clone());
        self.attempts += 1;
        if self.attempts > self.max_attempts {
            return Err(RecoveryError::AttemptsExhausted(
                self.max_attempts,
                capability.as_str().to_string(),
            ));
        }
        registry
            .discover(&DiscoveryQuery {
                capability: Some(capability.clone()),
                ..Default::default()
            })
            .into_iter()
            .map(|entry| &entry.provider)
            .find(|provider| !self.tried_providers.contains(*provider))
            .ok_or_else(|| RecoveryError::NoAlternateProvider(capability.as_str().to_string()))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use mycel_registry::CapabilityEntry;

    fn agent(path: &str) -> AgentId {
        AgentId::parse(&format!("spiffe://xyz.com/agents/{path}")).unwrap()
    }

    fn registry_with_two_providers() -> Registry {
        let mut reg = Registry::new();
        reg.register(CapabilityEntry {
            id: "e1".into(),
            provider: agent("worker-a"),
            capability: Capability::parse("research.summarize").unwrap(),
            description: "d".into(),
            tags: vec![],
            version: "1.0.0".into(),
        })
        .unwrap();
        reg.register(CapabilityEntry {
            id: "e2".into(),
            provider: agent("worker-b"),
            capability: Capability::parse("research.summarize").unwrap(),
            description: "d".into(),
            tags: vec![],
            version: "1.0.0".into(),
        })
        .unwrap();
        reg
    }

    #[test]
    fn classifies_known_transient_and_provider_failures() {
        assert_eq!(classify("timeout"), FailureKind::Transient);
        assert_eq!(
            classify("provider_unreachable"),
            FailureKind::ProviderUnavailable
        );
        assert_eq!(
            classify("schema_mismatch"),
            FailureKind::LikelyPermanentDefect
        );
    }

    #[test]
    fn reroutes_to_an_untried_alternate_provider() {
        let reg = registry_with_two_providers();
        let mut recovery = BoundedRecovery::new(3);
        let cap = Capability::parse("research.summarize").unwrap();

        let alternate = recovery.reroute(&reg, &cap, &agent("worker-a")).unwrap();
        assert_eq!(*alternate, agent("worker-b"));
    }

    #[test]
    fn exhausting_the_attempt_budget_stops_automatic_recovery() {
        let reg = registry_with_two_providers();
        let mut recovery = BoundedRecovery::new(1);
        let cap = Capability::parse("research.summarize").unwrap();

        recovery.reroute(&reg, &cap, &agent("worker-a")).unwrap();
        let err = recovery
            .reroute(&reg, &cap, &agent("worker-b"))
            .unwrap_err();
        assert_eq!(
            err,
            RecoveryError::AttemptsExhausted(1, "research.summarize".into())
        );
    }

    #[test]
    fn no_alternate_errors_rather_than_looping_forever() {
        let mut reg = Registry::new();
        reg.register(CapabilityEntry {
            id: "e1".into(),
            provider: agent("worker-a"),
            capability: Capability::parse("research.summarize").unwrap(),
            description: "d".into(),
            tags: vec![],
            version: "1.0.0".into(),
        })
        .unwrap();
        let mut recovery = BoundedRecovery::new(5);
        let cap = Capability::parse("research.summarize").unwrap();

        let err = recovery
            .reroute(&reg, &cap, &agent("worker-a"))
            .unwrap_err();
        assert_eq!(
            err,
            RecoveryError::NoAlternateProvider("research.summarize".into())
        );
    }
}

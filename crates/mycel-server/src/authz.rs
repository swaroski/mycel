//! Signed grants for every agent in a run, and the check each tool call has
//! to pass before policy is even asked: the chain's signatures and
//! attenuation, the holder's proof bound to the exact call, and the leaf
//! grant covering the action and the resource.

use chrono::Utc;
use mycel_core::{
    AgentId, AuthorizationRequest, Capability, ReasonCode, RequestContext, ResourcePattern,
    RevocationList, RevocationTarget, TrustDomain, resources_cover, set_covers,
};
use mycel_grant::{
    Clock, Confirmation, DelegationSpec, GrantClaims, KeyPair, MemoryReplayGuard, TrustStore,
    Verifier, child_claims, create_proof, sign_grant,
};
use uuid::Uuid;

/// Long enough for a run that waits on a person, short enough that a leaked
/// grant is soon useless.
const GRANT_TTL_SECONDS: i64 = 1800;
const PROOF_MAX_AGE_SECONDS: i64 = 60;

/// Agents an operator has retired. A grant naming one stops verifying at
/// once, wherever it sits in a chain.
// MINIMAL: agents only, held in memory. That is sound while grants die with
// the process and a retired agent is never woken; add grants and keys, and
// a table, when grants outlive it.
#[derive(Default)]
struct Revoked(std::sync::RwLock<std::collections::BTreeSet<String>>);

impl RevocationList for Revoked {
    fn is_revoked(&self, target: &RevocationTarget) -> Result<bool, Box<dyn std::error::Error + Send + Sync>> {
        Ok(match target {
            // A poisoned lock is an error, which the verifier treats as a denial.
            RevocationTarget::Agent(id) => self.0.read().map_err(|_| "revocation list is unreadable")?.contains(id),
            _ => false,
        })
    }
}

/// What one agent holds: its key and its grant chain, root first.
pub struct Held {
    key: KeyPair,
    pub claims: GrantClaims,
    pub chain: Vec<String>,
}

impl std::fmt::Debug for Held {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("Held").field("sub", &self.claims.sub).finish_non_exhaustive()
    }
}

impl Held {
    /// The holder's proof for one call. This is the agent's half of the
    /// check, kept apart from [`Authority::authorize`] so an agent running
    /// on its own machine can produce it there.
    pub fn prove(&self, audience: &str, body: &[u8]) -> Result<String, ReasonCode> {
        let leaf = self.chain.last().ok_or(ReasonCode::GrantMissing)?;
        create_proof(&self.key, leaf, audience, body, Utc::now().timestamp(), None)
            .map_err(|_| ReasonCode::ProofInvalid)
    }
}

/// The organization's grant issuer and verifier.
// MINIMAL: the signing key lives in memory and is new on every start, which
// is sound while grants never outlive the process. Move it to a KMS when
// grants are handed to agents on other machines.
pub struct Authority {
    org: TrustDomain,
    issuer: String,
    key: KeyPair,
    trust: TrustStore,
    replay: MemoryReplayGuard,
    revoked: Revoked,
}

impl std::fmt::Debug for Authority {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("Authority").field("org", &self.org).finish_non_exhaustive()
    }
}

impl Authority {
    /// `capabilities` are the only actions this organization's agents are
    /// trusted for, whatever a grant claims.
    pub fn new(org: &str, capabilities: &[Capability]) -> anyhow::Result<Self> {
        let key = KeyPair::generate();
        let issuer = format!("https://{org}");
        let trust: TrustStore = serde_json::from_value(serde_json::json!({
            "trust_domains": { org: { "issuer": issuer, "keys": [key.public_jwk()], "allow": capabilities } }
        }))?;
        trust.validate().map_err(anyhow::Error::msg)?;
        Ok(Self {
            org: TrustDomain::parse(org)?,
            issuer,
            key,
            trust,
            replay: MemoryReplayGuard::default(),
            revoked: Revoked::default(),
        })
    }

    /// Cuts an agent off: from now on no call passes with a grant that
    /// names it, including calls by agents it delegated to.
    pub fn revoke(&self, agent: &AgentId) {
        // A poisoned lock still holds the set, and this must not be skipped.
        self.revoked.0.write().unwrap_or_else(|e| e.into_inner()).insert(agent.to_string());
    }

    /// A root grant for the agent coordinating one objective. `purpose`
    /// ties the whole chain to that objective.
    pub fn root(
        &self,
        agent: AgentId,
        cap: Vec<Capability>,
        res: Vec<ResourcePattern>,
        purpose: &str,
    ) -> anyhow::Result<Held> {
        let key = KeyPair::generate();
        let now = Utc::now().timestamp();
        let claims = GrantClaims {
            jti: Uuid::new_v4().to_string(),
            iss: self.issuer.clone(),
            sub: agent,
            act: None,
            org: self.org.clone(),
            aud: vec![self.org.to_string()],
            dcap: cap.clone(),
            cap,
            res,
            purpose: Some(purpose.to_string()),
            iat: now,
            nbf: now,
            exp: now + GRANT_TTL_SECONDS,
            mdd: 1,
            prt: None,
            max_value: None,
            cnf: Confirmation { jwk: key.public_jwk() },
        };
        let token = sign_grant(&claims, &self.key)?;
        Ok(Held { key, claims, chain: vec![token] })
    }

    /// A narrower grant for a child agent, signed with the parent's key.
    /// It cannot be delegated further.
    pub fn delegate(
        &self,
        parent: &Held,
        agent: AgentId,
        cap: Vec<Capability>,
        res: Vec<ResourcePattern>,
    ) -> anyhow::Result<Held> {
        let key = KeyPair::generate();
        let parent_token = parent.chain.last().ok_or_else(|| anyhow::anyhow!("parent holds no grant"))?;
        let spec = DelegationSpec {
            sub: agent,
            holder: key.public_jwk(),
            cap,
            res: Some(res),
            dcap: vec![],
            mdd: 0,
            ttl_seconds: GRANT_TTL_SECONDS,
            aud: None,
            max_value: None,
        };
        let claims = child_claims(&parent.claims, parent_token, spec, Utc::now().timestamp())
            .map_err(|reason| anyhow::anyhow!("delegation refused: {}", reason.describe()))?;
        let token = sign_grant(&claims, &parent.key)?;
        let mut chain = parent.chain.clone();
        chain.push(token);
        Ok(Held { key, claims, chain })
    }

    /// Checks one call against the chain it was made with. `Ok` is the
    /// request for the policy engine; `Err` is a denial and its reason.
    pub fn authorize(
        &self,
        chain: &[String],
        proof: &str,
        action: &Capability,
        resource: &ResourcePattern,
        body: &[u8],
    ) -> Result<AuthorizationRequest, ReasonCode> {
        let now = Utc::now();
        let verifier = Verifier {
            trust: &self.trust,
            revocations: &self.revoked,
            audience: self.org.as_str(),
            clock: Clock { now: now.timestamp(), leeway: 5 },
        };
        let tokens: Vec<&str> = chain.iter().map(String::as_str).collect();
        let verified = verifier.verify_chain(&tokens)?;
        verifier.verify_proof(&verified, proof, body, &self.replay, PROOF_MAX_AGE_SECONDS, None)?;
        if !self.trust.accepts(&self.org, action) {
            return Err(ReasonCode::TrustDomainDenies);
        }
        let leaf = verified.leaf();
        if !set_covers(&leaf.cap, action) {
            return Err(ReasonCode::CapabilityNotInChain);
        }
        if !resources_cover(&leaf.res, resource) {
            return Err(ReasonCode::ResourceNotInChain);
        }
        let context = RequestContext { protocol: "internal".into(), ..Default::default() };
        Ok(verified.to_request(Uuid::now_v7(), now, action.clone(), resource.clone(), context))
    }

    pub fn audience(&self) -> &str {
        self.org.as_str()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn caps(v: &[&str]) -> Vec<Capability> {
        v.iter().map(|s| Capability::parse(s).unwrap()).collect()
    }
    fn res(v: &[&str]) -> Vec<ResourcePattern> {
        v.iter().map(|s| ResourcePattern::parse(s).unwrap()).collect()
    }
    fn agent(name: &str) -> AgentId {
        AgentId::parse(&format!("spiffe://mycel.workspace/agents/{name}")).unwrap()
    }

    #[test]
    fn a_worker_can_only_use_what_its_own_grant_covers() {
        let authority = Authority::new("mycel.workspace", &caps(&["tool.shell_exec", "web.fetch"])).unwrap();
        let root = authority
            .root(agent("coordinator-1"), caps(&["tool.shell_exec", "web.fetch"]), res(&["sandbox://*", "https://*"]), "ws-1")
            .unwrap();
        let worker = authority
            .delegate(&root, agent("worker-1"), caps(&["tool.shell_exec"]), res(&["sandbox://worker-1/*"]))
            .unwrap();
        let check = |held: &Held, chain: &[String], action: &str, resource: &str, body: &str| {
            let proof = held.prove(authority.audience(), body.as_bytes()).unwrap();
            authority
                .authorize(chain, &proof, &caps(&[action])[0], &res(&[resource])[0], body.as_bytes())
                .map(|req| (req.subject.to_string(), req.delegation_depth()))
        };

        // Its own terminal, through a two-link chain.
        assert_eq!(check(&worker, &worker.chain, "tool.shell_exec", "sandbox://worker-1/exec", "ls"), Ok((agent("worker-1").to_string(), 1)));
        // Not another agent's terminal, and not a tool it was never given.
        assert_eq!(check(&worker, &worker.chain, "tool.shell_exec", "sandbox://worker-2/exec", "ls"), Err(ReasonCode::ResourceNotInChain));
        assert_eq!(check(&worker, &worker.chain, "web.fetch", "https://example.com/", "x"), Err(ReasonCode::CapabilityNotInChain));
        // A grant cannot be widened or passed on by the worker.
        assert!(authority.delegate(&root, agent("worker-2"), caps(&["payment.execute"]), res(&["sandbox://worker-2/*"])).is_err());
        assert!(authority.delegate(&worker, agent("worker-3"), caps(&["tool.shell_exec"]), res(&["sandbox://worker-1/*"])).is_err());
        // Presenting the coordinator's wider chain fails: the worker cannot
        // sign a proof with the key that chain is bound to.
        assert_eq!(check(&worker, &root.chain, "tool.shell_exec", "sandbox://worker-2/exec", "ls"), Err(ReasonCode::ProofInvalid));
        // A proof covers one exact call and cannot be reused for another.
        let proof = worker.prove(authority.audience(), b"ls").unwrap();
        let call = |body: &[u8]| authority.authorize(&worker.chain, &proof, &caps(&["tool.shell_exec"])[0], &res(&["sandbox://worker-1/exec"])[0], body);
        assert_eq!(call(b"rm -rf .").unwrap_err(), ReasonCode::ProofBindingMismatch);
        assert!(call(b"ls").is_ok());
        assert_eq!(call(b"ls").unwrap_err(), ReasonCode::ProofReplayed);

        // A retired agent is refused at once. Retiring the coordinator cuts
        // off everyone it delegated to.
        let other = authority.delegate(&root, agent("worker-2"), caps(&["tool.shell_exec"]), res(&["sandbox://worker-2/*"])).unwrap();
        authority.revoke(&agent("worker-1"));
        assert_eq!(check(&worker, &worker.chain, "tool.shell_exec", "sandbox://worker-1/exec", "pwd"), Err(ReasonCode::AgentRevoked));
        assert!(check(&other, &other.chain, "tool.shell_exec", "sandbox://worker-2/exec", "pwd").is_ok());
        authority.revoke(&agent("coordinator-1"));
        assert_eq!(check(&other, &other.chain, "tool.shell_exec", "sandbox://worker-2/exec", "id"), Err(ReasonCode::AgentRevoked));
    }
}

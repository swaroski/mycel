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
pub const GRANT_TTL_SECONDS: i64 = 1800;
const PROOF_MAX_AGE_SECONDS: i64 = 60;

/// Agents an operator has retired. A grant naming one stops verifying at
/// once, wherever it sits in a chain. The agents table is the lasting
/// record: the list is filled from it again when the server starts.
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

tokio::task_local! {
    /// The grant the current tool call is made under, for a tool that has to
    /// show it to another machine.
    pub static WARRANT: Held;
}

/// What one agent holds: its key and its grant chain, root first.
#[derive(Clone)]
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

/// Checks calls against grants. It holds no signing key, so an agent's own
/// machine can run one knowing only the organization's public key.
pub struct Gate {
    org: TrustDomain,
    trust: TrustStore,
    replay: MemoryReplayGuard,
    revoked: Revoked,
    /// Who a grant has to be made out to: the same organization, unless
    /// this gate checks another organization's grants meant for ours.
    audience: String,
    /// How far this machine's clock may differ from the one that signed.
    leeway: i64,
}

impl std::fmt::Debug for Gate {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("Gate").field("org", &self.org).finish_non_exhaustive()
    }
}

/// The organization's grant issuer. It checks calls as a [`Gate`] does.
// MINIMAL: the signing key is a file beside the database that only the
// server's user can read. `mycel_grant::Signer` is the seam for a KMS when a
// key on the server's disk is not enough.
pub struct Authority {
    issuer: String,
    key: KeyPair,
    gate: Gate,
}

impl std::fmt::Debug for Authority {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("Authority").field("org", &self.gate.org).finish_non_exhaustive()
    }
}

impl std::ops::Deref for Authority {
    type Target = Gate;
    fn deref(&self) -> &Gate {
        &self.gate
    }
}

/// The key at `path`, made on first use. Grants signed before a restart
/// still verify after it, and a runner can be told the public half once.
pub fn signing_key(path: &std::path::Path) -> anyhow::Result<KeyPair> {
    use std::io::Write;
    use std::os::unix::fs::{OpenOptionsExt, PermissionsExt};
    match std::fs::OpenOptions::new().write(true).create_new(true).mode(0o600).open(path) {
        Ok(mut file) => {
            let key = KeyPair::generate();
            file.write_all(key.to_json().as_bytes())?;
            file.sync_all()?;
            Ok(key)
        }
        Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => {
            if std::fs::metadata(path)?.permissions().mode() & 0o077 != 0 {
                anyhow::bail!("{} holds the key that signs grants and other users can read it. Run: chmod 600 {}", path.display(), path.display());
            }
            KeyPair::from_json(&std::fs::read_to_string(path)?).map_err(|e| anyhow::anyhow!("{}: {e}", path.display()))
        }
        Err(e) => Err(anyhow::anyhow!("{}: {e}", path.display())),
    }
}

impl Authority {
    /// `capabilities` are the only actions this organization's agents are
    /// trusted for, whatever a grant claims.
    pub fn new(org: &str, capabilities: &[Capability], key: KeyPair) -> anyhow::Result<Self> {
        let gate = Gate::new(org, &serde_json::to_string(&key.public_jwk())?, capabilities, 5)?;
        Ok(Self { issuer: format!("https://{org}"), key, gate })
    }

    /// The public half of the signing key, as a runner is given it.
    pub fn public_key(&self) -> String {
        serde_json::to_string(&self.key.public_jwk()).unwrap_or_default()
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
            org: self.gate.org.clone(),
            aud: vec![self.gate.org.to_string()],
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

    /// Replaces a worker's grant, and the root it hangs from, once either
    /// has less than `margin` seconds left. The new ones name the same
    /// agents, actions and resources. `true` when anything was replaced.
    /// A retired agent gains nothing by it: a grant naming one never verifies.
    pub fn renew(&self, root: &mut Held, held: &mut Held, margin: i64) -> anyhow::Result<bool> {
        let now = Utc::now().timestamp();
        if held.claims.exp - now > margin {
            return Ok(false);
        }
        // A child never outlives its parent, so an old root is replaced first.
        if root.claims.exp - now <= margin.max(GRANT_TTL_SECONDS / 2) {
            let purpose = root.claims.purpose.clone().unwrap_or_default();
            *root = self.root(root.claims.sub.clone(), root.claims.cap.clone(), root.claims.res.clone(), &purpose)?;
        }
        *held = self.delegate(root, held.claims.sub.clone(), held.claims.cap.clone(), held.claims.res.clone())?;
        Ok(true)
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
}

impl Gate {
    /// Trusts grants for `org` that are signed with `public_key` (a JWK),
    /// and only for `capabilities`.
    pub fn new(org: &str, public_key: &str, capabilities: &[Capability], leeway: i64) -> anyhow::Result<Self> {
        let key: serde_json::Value = serde_json::from_str(public_key).map_err(|e| anyhow::anyhow!("not a public key: {e}"))?;
        let trust: TrustStore = serde_json::from_value(serde_json::json!({
            "trust_domains": { org: { "issuer": format!("https://{org}"), "keys": [key], "allow": capabilities } }
        }))?;
        trust.validate().map_err(anyhow::Error::msg)?;
        Ok(Self { org: TrustDomain::parse(org)?, trust, replay: MemoryReplayGuard::default(), revoked: Revoked::default(), audience: org.to_string(), leeway })
    }

    /// Accepts only grants made out to `audience`, another organization
    /// than the one that signs them.
    pub fn for_audience(mut self, audience: &str) -> anyhow::Result<Self> {
        self.audience = TrustDomain::parse(audience)?.to_string();
        Ok(self)
    }

    /// Cuts an agent off: from now on no call passes with a grant that
    /// names it, including calls by agents it delegated to.
    pub fn revoke(&self, agent: &AgentId) {
        // A poisoned lock still holds the set, and this must not be skipped.
        self.revoked.0.write().unwrap_or_else(|e| e.into_inner()).insert(agent.to_string());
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
            audience: &self.audience,
            clock: Clock { now: now.timestamp(), leeway: self.leeway },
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
        &self.audience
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
    fn a_grant_about_to_run_out_is_replaced_by_one_that_covers_the_same() {
        let authority = Authority::new("mycel.workspace", &caps(&["tool.shell_exec"]), KeyPair::generate()).unwrap();
        let mut root = authority.root(agent("coordinator-1"), caps(&["tool.shell_exec"]), res(&["sandbox://*"]), "ws-1").unwrap();
        let mut held = authority.delegate(&root, agent("worker-1"), caps(&["tool.shell_exec"]), res(&["sandbox://worker-1/*"])).unwrap();
        let (first_root, first) = (root.claims.jti.clone(), held.claims.jti.clone());
        // With time to spare, nothing changes.
        assert!(!authority.renew(&mut root, &mut held, 300).unwrap());
        assert_eq!((&root.claims.jti, &held.claims.jti), (&first_root, &first));
        // Near its end, both are replaced, for the same agent and the same things.
        assert!(authority.renew(&mut root, &mut held, GRANT_TTL_SECONDS + 1).unwrap());
        assert!(root.claims.jti != first_root && held.claims.jti != first);
        assert_eq!((held.claims.sub.clone(), held.claims.res.clone(), root.claims.purpose.as_deref()), (agent("worker-1"), res(&["sandbox://worker-1/*"]), Some("ws-1")));
        let check = |held: &Held, resource: &str| {
            let proof = held.prove(authority.audience(), b"ls").unwrap();
            authority.authorize(&held.chain, &proof, &caps(&["tool.shell_exec"])[0], &res(&[resource])[0], b"ls").is_ok()
        };
        assert!(check(&held, "sandbox://worker-1/exec") && !check(&held, "sandbox://worker-2/exec"));
        // A retired agent's new grant is as dead as its old one.
        authority.revoke(&agent("worker-1"));
        authority.renew(&mut root, &mut held, GRANT_TTL_SECONDS + 1).unwrap();
        assert!(!check(&held, "sandbox://worker-1/exec"));
    }

    #[test]
    fn a_worker_can_only_use_what_its_own_grant_covers() {
        let authority = Authority::new("mycel.workspace", &caps(&["tool.shell_exec", "web.fetch"]), KeyPair::generate()).unwrap();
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

    #[test]
    fn the_signing_key_is_kept_between_starts_and_closed_to_other_users() {
        use std::os::unix::fs::PermissionsExt;
        let path = std::env::temp_dir().join(format!("mycel-key-{}", Uuid::now_v7()));
        let first = signing_key(&path).unwrap();
        assert_eq!(signing_key(&path).unwrap().kid, first.kid);
        assert_eq!(std::fs::metadata(&path).unwrap().permissions().mode() & 0o777, 0o600);
        std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o644)).unwrap();
        assert!(signing_key(&path).unwrap_err().to_string().contains("chmod 600"));
        std::fs::remove_file(&path).unwrap();
    }
}

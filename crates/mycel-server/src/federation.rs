//! Work between organizations. A partner is another organization whose
//! public key the operator has registered. Its agents may hand this server
//! an objective and follow it, each call carrying a grant that partner
//! signed for this organization alone. Calls this server's agents make to a
//! partner carry a grant of our own, signed for that partner alone.
//!
//! Neither side learns the other's signing key or an access token, and a
//! grant minted for one organization verifies nowhere else.
// MINIMAL: partners can start and read their own objectives, nothing else,
// and what they start always waits for the operator's approval. Add
// per-partner capabilities when a partner needs more than that.

use std::collections::BTreeMap;
use std::sync::{Arc, RwLock};

use chrono::Utc;
use mycel_core::{AgentId, Capability, ResourcePattern, TrustDomain};
use mycel_federation::{OutboundPolicy, OutboundRule, delegate_to_external};
use mycel_grant::{Confirmation, DelegationSpec, GrantClaims, KeyPair, create_proof, sign_grant};
use serde::Serialize;
use uuid::Uuid;

use crate::authz::Gate;
use crate::db::Db;

/// Starting an objective here.
pub const RUN: &str = "objective.run";
/// Reading the objectives one started.
pub const READ: &str = "objective.read";
/// Names the organization a call comes from. Its grant has to bear that out.
pub const ORG_HEADER: &str = "x-mycel-org";
pub const GRANTS_HEADER: &str = "x-mycel-grants";
pub const PROOF_HEADER: &str = "x-mycel-proof";
/// A grant for one call to a partner is made for that call and dies soon after.
const WARRANT_SECONDS: i64 = 120;

/// Another organization this one works with.
#[derive(Debug, Clone, Serialize)]
pub struct Partner {
    pub domain: String,
    /// The key its grants are signed with, as a JWK.
    pub public_key: serde_json::Value,
    /// Where it takes calls from us. Without one it can only call us.
    pub url: Option<String>,
    pub created_at: String,
}

/// The project a partner's objectives are filed under. No one else can file there.
pub fn project_of(domain: &str) -> String {
    format!("{PARTNER_PROJECT}{domain}")
}
pub const PARTNER_PROJECT: &str = "partner:";

fn capabilities() -> Vec<Capability> {
    [RUN, READ].iter().filter_map(|c| Capability::parse(c).ok()).collect()
}

/// What a grant between `domain` and anyone else is about.
fn objectives_of(domain: &str) -> anyhow::Result<ResourcePattern> {
    Ok(ResourcePattern::parse(&format!("federation://{domain}/objectives"))?)
}

pub struct Federation {
    org: String,
    key: KeyPair,
    db: Db,
    /// Each partner with the gate its calls pass through. The gate is kept
    /// so a proof it has seen once is refused the second time.
    partners: RwLock<BTreeMap<String, (Partner, Arc<Gate>)>>,
}

impl std::fmt::Debug for Federation {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("Federation").field("org", &self.org).finish_non_exhaustive()
    }
}

impl Federation {
    /// `org` is this organization and `key` what it signs grants with.
    pub async fn open(db: Db, org: &str, key: KeyPair) -> anyhow::Result<Arc<Self>> {
        type Saved = (String, String, Option<String>, String);
        let saved: Vec<Saved> = db
            .run(|conn| conn.prepare("SELECT domain, public_key, url, created_at FROM partners")?.query_map([], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?)))?.collect())
            .await?;
        let this = Self { org: org.to_string(), key, db, partners: RwLock::default() };
        for (domain, public_key, url, created_at) in saved {
            let entry = this.entry(&domain, &public_key, url, created_at).map_err(|e| anyhow::anyhow!("saved partner {domain}: {e}"))?;
            this.write().insert(domain, entry);
        }
        Ok(Arc::new(this))
    }

    fn read(&self) -> std::sync::RwLockReadGuard<'_, BTreeMap<String, (Partner, Arc<Gate>)>> {
        // Whole entries are swapped in and out, so the map is sound after a panic.
        self.partners.read().unwrap_or_else(|e| e.into_inner())
    }

    fn write(&self) -> std::sync::RwLockWriteGuard<'_, BTreeMap<String, (Partner, Arc<Gate>)>> {
        self.partners.write().unwrap_or_else(|e| e.into_inner())
    }

    /// A partner and the gate that trusts its key, for calls meant for us.
    fn entry(&self, domain: &str, public_key: &str, url: Option<String>, created_at: String) -> anyhow::Result<(Partner, Arc<Gate>)> {
        let gate = Gate::new(domain, public_key, &capabilities(), 30)?.for_audience(&self.org)?;
        let partner = Partner { domain: domain.to_string(), public_key: serde_json::from_str(public_key)?, url, created_at };
        Ok((partner, Arc::new(gate)))
    }

    pub fn org(&self) -> &str {
        &self.org
    }

    /// The public half of our signing key, as a partner registers it.
    pub fn public_key(&self) -> serde_json::Value {
        serde_json::to_value(self.key.public_jwk()).unwrap_or_default()
    }

    pub fn list(&self) -> Vec<Partner> {
        self.read().values().map(|(partner, _)| partner.clone()).collect()
    }

    /// Registers a partner, or replaces what is known about one.
    pub async fn add(&self, domain: &str, public_key: &str, url: Option<&str>) -> Result<Partner, String> {
        let domain = domain.trim().to_ascii_lowercase();
        if TrustDomain::parse(&domain).is_err() || !domain.contains('.') {
            return Err("a partner is named by its domain, like partner.example".into());
        }
        if domain == self.org {
            return Err("that is this organization's own domain".into());
        }
        // The same link rule as any connected service: the grant travels on it.
        let url = match url.map(str::trim).filter(|u| !u.is_empty()) {
            Some(url) => Some(crate::integrations::checked_url(url).map_err(|e| e.to_string())?.to_string()),
            None => None,
        };
        let created_at = self.read().get(&domain).map_or_else(|| Utc::now().to_rfc3339(), |(old, _)| old.created_at.clone());
        let entry = self.entry(&domain, public_key.trim(), url, created_at).map_err(|e| format!("that is not a public key this server can use: {e}"))?;
        let (row, key) = (entry.0.clone(), entry.0.public_key.to_string());
        self.db
            .run(move |conn| {
                conn.execute(
                    "INSERT INTO partners (domain, public_key, url, created_at) VALUES (?1, ?2, ?3, ?4) \
                     ON CONFLICT(domain) DO UPDATE SET public_key = excluded.public_key, url = excluded.url",
                    rusqlite::params![row.domain, key, row.url, row.created_at],
                )
            })
            .await
            .map_err(|e| format!("could not save the partner: {e}"))?;
        let partner = entry.0.clone();
        self.write().insert(domain, entry);
        Ok(partner)
    }

    /// Ends the partnership. Its calls are refused from now on.
    pub async fn remove(&self, domain: &str) -> anyhow::Result<bool> {
        let gone = self.write().remove(domain).is_some();
        let domain = domain.to_string();
        self.db.run(move |conn| conn.execute("DELETE FROM partners WHERE domain = ?1", [&domain])).await?;
        Ok(gone)
    }

    /// The partner that takes our calls at `url`, if one does.
    pub fn partner_at(&self, url: &str) -> Option<String> {
        self.read().values().find(|(p, _)| p.url.as_deref() == Some(url)).map(|(p, _)| p.domain.clone())
    }

    /// The headers for one call to `domain` with exactly `body`: a grant
    /// made out to that organization alone, and the proof that goes with it.
    pub fn warrant(&self, domain: &str, body: &[u8]) -> anyhow::Result<[(&'static str, String); 3]> {
        let target = TrustDomain::parse(domain)?;
        // Only an organization we call is ever handed a grant.
        let reachable = self.read().values().filter(|(p, _)| p.url.is_some()).filter_map(|(p, _)| TrustDomain::parse(&p.domain).ok()).collect();
        let outbound = OutboundPolicy::new(vec![OutboundRule { capability: Capability::parse("objective.*")?, domains: reachable }]);
        let agent = |name: &str| AgentId::parse(&format!("spiffe://{}/agents/{name}", self.org));
        let (gateway, bridge) = (KeyPair::generate(), KeyPair::generate());
        let now = Utc::now().timestamp();
        let root = GrantClaims {
            jti: Uuid::new_v4().to_string(),
            iss: format!("https://{}", self.org),
            sub: agent("federation-gateway")?,
            act: None,
            org: TrustDomain::parse(&self.org)?,
            aud: vec![domain.to_string()],
            dcap: capabilities(),
            cap: capabilities(),
            res: vec![objectives_of(domain)?],
            purpose: Some("federation".into()),
            iat: now,
            nbf: now,
            exp: now + WARRANT_SECONDS,
            mdd: 1,
            prt: None,
            max_value: None,
            cnf: Confirmation { jwk: gateway.public_jwk() },
        };
        let root_token = sign_grant(&root, &self.key)?;
        let spec = DelegationSpec {
            sub: agent(&format!("bridge-{}", domain.replace('.', "-")))?,
            holder: bridge.public_jwk(),
            cap: capabilities(),
            res: None,
            dcap: vec![],
            mdd: 0,
            ttl_seconds: WARRANT_SECONDS,
            aud: None,
            max_value: None,
        };
        let leaf = delegate_to_external(&root, &root_token, &target, spec, &outbound, now).map_err(|e| anyhow::anyhow!("{e}"))?;
        let leaf_token = sign_grant(&leaf, &gateway)?;
        let proof = create_proof(&bridge, &leaf_token, domain, body, now, None)?;
        Ok([(ORG_HEADER, self.org.clone()), (GRANTS_HEADER, format!("{root_token} {leaf_token}")), (PROOF_HEADER, proof)])
    }

    /// Lets a call from another organization through, and says whose it is.
    /// It has to name a registered partner and carry a grant that partner
    /// signed for us, covering `action`, with an unused proof for `body`.
    pub fn admit(&self, from: Option<&str>, grants: Option<&str>, proof: Option<&str>, body: &[u8], action: &str) -> Result<String, String> {
        let (Some(from), Some(grants), Some(proof)) = (from, grants, proof) else {
            return Err("this call carries no grant".into());
        };
        let gate = self.read().get(from).map(|(_, gate)| gate.clone()).ok_or_else(|| format!("{from} is not a partner of this organization"))?;
        let chain: Vec<String> = grants.split_whitespace().map(String::from).collect();
        let (Ok(action), Ok(resource)) = (Capability::parse(action), objectives_of(&self.org)) else {
            return Err("this call names nothing a grant could cover".into());
        };
        gate.authorize(&chain, proof, &action, &resource, body).map_err(|reason| reason.describe().to_string())?;
        Ok(from.to_string())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    async fn organization(org: &str) -> Arc<Federation> {
        Federation::open(crate::open_db(":memory:").unwrap(), org, KeyPair::generate()).await.unwrap()
    }

    fn call(to: &Federation, headers: &[(&str, String); 3], body: &[u8], action: &str) -> Result<String, String> {
        to.admit(Some(&headers[0].1), Some(&headers[1].1), Some(&headers[2].1), body, action)
    }

    #[tokio::test]
    async fn a_grant_between_two_organizations_works_for_those_two_and_no_one_else() {
        let (a, b, c) = (organization("a.example").await, organization("b.example").await, organization("c.example").await);
        let key = |of: &Federation| of.public_key().to_string();
        a.add("b.example", &key(&b), Some("https://b.example/federation/mcp")).await.unwrap();
        a.add("c.example", &key(&c), Some("https://c.example/federation/mcp")).await.unwrap();
        b.add("a.example", &key(&a), None).await.unwrap();
        c.add("a.example", &key(&a), None).await.unwrap();

        let body = b"{\"method\":\"tools/call\"}";
        let headers = a.warrant("b.example", body).unwrap();
        assert_eq!(call(&b, &headers, body, RUN).as_deref(), Ok("a.example"));
        // Once only, for those bytes only, and for nothing the grant does not name.
        assert!(call(&b, &headers, body, RUN).is_err(), "a proof is used once");
        assert!(call(&b, &a.warrant("b.example", body).unwrap(), b"{\"method\":\"other\"}", RUN).is_err());
        assert!(call(&b, &a.warrant("b.example", body).unwrap(), body, "tool.shell_exec").is_err());
        // What was made out to b is worth nothing at c, though c trusts a too.
        assert!(call(&c, &a.warrant("b.example", body).unwrap(), body, RUN).is_err());
        assert_eq!(call(&c, &a.warrant("c.example", body).unwrap(), body, READ).as_deref(), Ok("a.example"));

        // Someone b never registered is refused, as is one claiming to be a with its own key.
        c.add("b.example", &key(&b), Some("https://b.example/federation/mcp")).await.unwrap();
        assert!(call(&b, &c.warrant("b.example", body).unwrap(), body, RUN).unwrap_err().contains("not a partner"));
        let mut forged = c.warrant("b.example", body).unwrap();
        forged[0].1 = "a.example".into();
        assert!(call(&b, &forged, body, RUN).is_err());
        assert!(b.admit(None, None, None, body, RUN).is_err());

        // A grant is only made for an organization we call, and a partnership can be ended.
        assert!(b.warrant("a.example", body).is_err(), "b has no address for a");
        assert!(a.warrant("d.example", body).is_err());
        assert!(b.remove("a.example").await.unwrap());
        assert!(call(&b, &a.warrant("b.example", body).unwrap(), body, RUN).is_err());
    }

    #[tokio::test]
    async fn a_partner_is_a_real_domain_with_a_real_key_on_a_private_link() {
        let (a, b) = (organization("a.example").await, organization("b.example").await);
        let key = b.public_key().to_string();
        assert!(a.add("a.example", &key, None).await.unwrap_err().contains("own domain"));
        assert!(a.add("not a domain", &key, None).await.is_err());
        assert!(a.add("b.example", "{\"kty\":\"nope\"}", None).await.is_err());
        assert!(a.add("b.example", &key, Some("http://b.example/federation/mcp")).await.is_err());
        assert!(a.list().is_empty());
        let added = a.add(" B.Example ", &key, Some("https://b.example/federation/mcp")).await.unwrap();
        assert_eq!((added.domain.as_str(), a.partner_at("https://b.example/federation/mcp").as_deref()), ("b.example", Some("b.example")));
        // It is still a partner after a restart.
        let again = Federation::open(a.db.clone(), "a.example", KeyPair::generate()).await.unwrap();
        assert_eq!(again.list().len(), 1);
    }
}

//! Phase 7 acceptance test: a trust store shared by multiple tenants in
//! one deployment keeps each tenant's signing keys scoped to its own
//! trust domain. A grant is verified only against the keys configured
//! for the domain it claims as `org`, so one tenant's key can never
//! validate a grant claiming to be another tenant's.

#![allow(clippy::unwrap_used)]

use mycel_core::{AgentId, Capability, ReasonCode, RevocationList, RevocationTarget};
use mycel_grant::*;

const NOW: i64 = 1_800_000_000;
const AUD: &str = "gateway.internal";

struct NeverRevoked;
impl RevocationList for NeverRevoked {
    fn is_revoked(
        &self,
        _t: &RevocationTarget,
    ) -> Result<bool, Box<dyn std::error::Error + Send + Sync>> {
        Ok(false)
    }
}

fn two_tenant_trust(tenant_a_key: &KeyPair, tenant_b_key: &KeyPair) -> TrustStore {
    let trust: TrustStore = serde_json::from_value(serde_json::json!({
        "trust_domains": {
            "tenant-a.com": {
                "issuer": "https://identity.tenant-a.com",
                "keys": [tenant_a_key.public_jwk()],
            },
            "tenant-b.com": {
                "issuer": "https://identity.tenant-b.com",
                "keys": [tenant_b_key.public_jwk()],
            }
        }
    }))
    .unwrap();
    trust.validate().unwrap();
    trust
}

fn root_claims(org: &str, issuer: &str, holder: &KeyPair) -> GrantClaims {
    GrantClaims {
        jti: "root-1".into(),
        iss: issuer.into(),
        sub: AgentId::parse(&format!("spiffe://{org}/agents/orchestrator")).unwrap(),
        act: None,
        org: mycel_core::TrustDomain::parse(org).unwrap(),
        aud: vec![AUD.into()],
        cap: vec![Capability::parse("inventory.read").unwrap()],
        res: vec![],
        dcap: vec![],
        purpose: None,
        iat: NOW - 10,
        nbf: NOW - 10,
        exp: NOW + 900,
        mdd: 1,
        prt: None,
        max_value: None,
        cnf: Confirmation {
            jwk: holder.public_jwk(),
        },
    }
}

fn verifier(trust: &TrustStore) -> Verifier<'_> {
    Verifier {
        trust,
        revocations: &NeverRevoked,
        audience: AUD,
        clock: Clock {
            now: NOW,
            leeway: 30,
        },
    }
}

#[test]
fn each_tenants_grant_verifies_only_against_its_own_domains_keys() {
    let tenant_a_key = KeyPair::generate();
    let tenant_b_key = KeyPair::generate();
    let trust = two_tenant_trust(&tenant_a_key, &tenant_b_key);

    let a_root = sign_grant(
        &root_claims(
            "tenant-a.com",
            "https://identity.tenant-a.com",
            &tenant_a_key,
        ),
        &tenant_a_key,
    )
    .unwrap();
    let b_root = sign_grant(
        &root_claims(
            "tenant-b.com",
            "https://identity.tenant-b.com",
            &tenant_b_key,
        ),
        &tenant_b_key,
    )
    .unwrap();

    assert!(verifier(&trust).verify_chain(&[&a_root]).is_ok());
    assert!(verifier(&trust).verify_chain(&[&b_root]).is_ok());
}

#[test]
fn a_grant_signed_by_one_tenants_key_cannot_claim_to_be_another_tenants() {
    let tenant_a_key = KeyPair::generate();
    let tenant_b_key = KeyPair::generate();
    let trust = two_tenant_trust(&tenant_a_key, &tenant_b_key);

    // Tenant A signs a grant that claims org "tenant-b.com". Tenant B's
    // trust domain entry only lists tenant B's own key, so this must be
    // rejected rather than accepted under the wrong tenant's identity.
    let forged = sign_grant(
        &root_claims(
            "tenant-b.com",
            "https://identity.tenant-b.com",
            &tenant_a_key,
        ),
        &tenant_a_key,
    )
    .unwrap();

    let err = verifier(&trust).verify_chain(&[&forged]).unwrap_err();
    assert_eq!(err, ReasonCode::UnknownKey);
}

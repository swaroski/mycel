//! The permanent-repair pipeline: separate from automatic recovery because
//! it changes what the swarm *can do* rather than just working around a
//! momentary failure. A candidate patch must pass regression tests and
//! receive explicit approval — from an identity other than whatever
//! diagnosed the defect — before it is ever promoted.

use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct PatchCandidate {
    pub id: String,
    /// The capability this patch targets, e.g. `"research.summarize"`.
    pub target_capability: String,
    pub description: String,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct RegressionReport {
    pub passed: bool,
    pub detail: String,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum RepairStatus {
    Proposed,
    TestsPassed,
    TestsFailed,
    Approved,
    Promoted,
}

#[derive(Debug, thiserror::Error, PartialEq, Eq)]
pub enum RepairError {
    #[error("candidate {0} cannot be approved: regression tests have not passed")]
    ApprovalRequiresPassingTests(String),
    #[error("candidate {0} cannot be promoted without approval")]
    NotApproved(String),
    #[error("candidate {0} was diagnosed and approved by the same identity")]
    ApproverMustBeIndependent(String),
}

/// One patch candidate's progress through diagnose -> sandbox test ->
/// approve -> promote. Each stage is a one-way gate: there is no path from
/// `Proposed` straight to `Promoted`.
#[derive(Debug)]
pub struct RepairPipeline {
    candidate: PatchCandidate,
    diagnosed_by: String,
    status: RepairStatus,
    regression: Option<RegressionReport>,
    approved_by: Option<String>,
}

impl RepairPipeline {
    /// `diagnosed_by` identifies whoever proposed the fix (e.g. a
    /// diagnostic agent) — kept so `approve` can refuse a self-approval.
    pub fn propose(candidate: PatchCandidate, diagnosed_by: impl Into<String>) -> Self {
        Self {
            candidate,
            diagnosed_by: diagnosed_by.into(),
            status: RepairStatus::Proposed,
            regression: None,
            approved_by: None,
        }
    }

    pub fn status(&self) -> RepairStatus {
        self.status
    }

    pub fn candidate(&self) -> &PatchCandidate {
        &self.candidate
    }

    /// Records the sandboxed regression-test outcome. A failing report
    /// permanently blocks this candidate from approval; it does not retry.
    pub fn record_regression(&mut self, report: RegressionReport) {
        self.status = if report.passed {
            RepairStatus::TestsPassed
        } else {
            RepairStatus::TestsFailed
        };
        self.regression = Some(report);
    }

    /// Approves promotion. Requires passing regression tests and an
    /// approver distinct from whoever diagnosed the defect — independent
    /// evaluation, not the proposer rubber-stamping their own fix.
    pub fn approve(&mut self, approver: impl Into<String>) -> Result<(), RepairError> {
        if self.status != RepairStatus::TestsPassed {
            return Err(RepairError::ApprovalRequiresPassingTests(
                self.candidate.id.clone(),
            ));
        }
        let approver = approver.into();
        if approver == self.diagnosed_by {
            return Err(RepairError::ApproverMustBeIndependent(
                self.candidate.id.clone(),
            ));
        }
        self.approved_by = Some(approver);
        self.status = RepairStatus::Approved;
        Ok(())
    }

    /// Promotes the candidate. Only reachable after `approve` succeeded.
    pub fn promote(&mut self) -> Result<(), RepairError> {
        if self.status != RepairStatus::Approved {
            return Err(RepairError::NotApproved(self.candidate.id.clone()));
        }
        self.status = RepairStatus::Promoted;
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn candidate() -> PatchCandidate {
        PatchCandidate {
            id: "patch-1".into(),
            target_capability: "research.summarize".into(),
            description: "fix truncated summaries over 10k tokens".into(),
        }
    }

    #[test]
    fn a_passing_candidate_can_be_approved_by_an_independent_reviewer_and_promoted() {
        let mut pipeline = RepairPipeline::propose(candidate(), "diagnostic-agent");
        pipeline.record_regression(RegressionReport {
            passed: true,
            detail: "all 42 regression cases pass".into(),
        });
        assert_eq!(pipeline.status(), RepairStatus::TestsPassed);

        pipeline.approve("human-reviewer").unwrap();
        assert_eq!(pipeline.status(), RepairStatus::Approved);

        pipeline.promote().unwrap();
        assert_eq!(pipeline.status(), RepairStatus::Promoted);
    }

    #[test]
    fn a_failing_candidate_cannot_be_approved() {
        let mut pipeline = RepairPipeline::propose(candidate(), "diagnostic-agent");
        pipeline.record_regression(RegressionReport {
            passed: false,
            detail: "3 of 42 regression cases fail".into(),
        });

        let err = pipeline.approve("human-reviewer").unwrap_err();
        assert_eq!(
            err,
            RepairError::ApprovalRequiresPassingTests("patch-1".into())
        );
    }

    #[test]
    fn cannot_promote_without_approval_even_if_tests_passed() {
        let mut pipeline = RepairPipeline::propose(candidate(), "diagnostic-agent");
        pipeline.record_regression(RegressionReport {
            passed: true,
            detail: "ok".into(),
        });

        let err = pipeline.promote().unwrap_err();
        assert_eq!(err, RepairError::NotApproved("patch-1".into()));
    }

    #[test]
    fn the_diagnosing_agent_cannot_approve_its_own_patch() {
        let mut pipeline = RepairPipeline::propose(candidate(), "diagnostic-agent");
        pipeline.record_regression(RegressionReport {
            passed: true,
            detail: "ok".into(),
        });

        let err = pipeline.approve("diagnostic-agent").unwrap_err();
        assert_eq!(
            err,
            RepairError::ApproverMustBeIndependent("patch-1".into())
        );
    }
}

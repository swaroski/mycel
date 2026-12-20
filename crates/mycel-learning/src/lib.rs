//! Evaluator-gated promotion of candidate procedural skills into
//! `mycel-memory`, mirroring `mycel-healing::RepairPipeline`'s one-way
//! gated stages but tailored to skills: propose -> evaluate -> promote
//! (requires an evaluator distinct from the proposer) -> optionally
//! roll back to whatever version was promoted before.

#![forbid(unsafe_code)]

use mycel_memory::{MemoryStore, ProceduralSkill};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum CandidateStatus {
    Proposed,
    Evaluated,
    Promoted,
    RolledBack,
}

#[derive(Debug, Clone, PartialEq)]
pub struct EvaluationReport {
    pub passed: bool,
    pub detail: String,
}

#[derive(Debug, thiserror::Error, PartialEq)]
pub enum LearningError {
    #[error("candidate {0} must pass evaluation before promotion")]
    PromotionRequiresPassingEvaluation(String),
    #[error("candidate {0} has not been evaluated yet")]
    NotEvaluated(String),
    #[error("evaluator must be independent of the agent that proposed candidate {0}")]
    EvaluatorMustBeIndependent(String),
    #[error("candidate {0} must be promoted before it can be rolled back")]
    NotPromoted(String),
}

/// A proposed, versioned replacement for a skill. `skill.name` identifies
/// the slot in `MemoryStore` it would occupy if promoted.
#[derive(Debug, Clone)]
pub struct PromotionPipeline {
    skill: ProceduralSkill,
    proposed_by: String,
    status: CandidateStatus,
    evaluation: Option<EvaluationReport>,
    previous_version: Option<ProceduralSkill>,
}

impl PromotionPipeline {
    pub fn propose(skill: ProceduralSkill, proposed_by: impl Into<String>) -> Self {
        Self {
            skill,
            proposed_by: proposed_by.into(),
            status: CandidateStatus::Proposed,
            evaluation: None,
            previous_version: None,
        }
    }

    pub fn status(&self) -> CandidateStatus {
        self.status
    }

    pub fn skill(&self) -> &ProceduralSkill {
        &self.skill
    }

    pub fn record_evaluation(&mut self, report: EvaluationReport) {
        self.evaluation = Some(report);
        self.status = CandidateStatus::Evaluated;
    }

    /// Replaces the stored skill with this candidate, provided it passed
    /// evaluation and `evaluator` is not whoever proposed it. Remembers
    /// the previous version (if any) so `rollback` can restore it.
    pub fn promote(
        &mut self,
        store: &mut MemoryStore,
        evaluator: &str,
    ) -> Result<(), LearningError> {
        if evaluator == self.proposed_by {
            return Err(LearningError::EvaluatorMustBeIndependent(
                self.skill.name.clone(),
            ));
        }
        match &self.evaluation {
            None => return Err(LearningError::NotEvaluated(self.skill.name.clone())),
            Some(report) if !report.passed => {
                return Err(LearningError::PromotionRequiresPassingEvaluation(
                    self.skill.name.clone(),
                ));
            }
            Some(_) => {}
        }
        self.previous_version = store.put_skill(self.skill.clone());
        self.status = CandidateStatus::Promoted;
        Ok(())
    }

    /// Restores whatever version was in `store` before this candidate was
    /// promoted, or removes the slot entirely if there was none.
    pub fn rollback(&mut self, store: &mut MemoryStore, reason: &str) -> Result<(), LearningError> {
        if self.status != CandidateStatus::Promoted {
            return Err(LearningError::NotPromoted(self.skill.name.clone()));
        }
        match self.previous_version.take() {
            Some(previous) => {
                store.put_skill(previous);
            }
            None => {
                store.remove_skill(&self.skill.name);
            }
        }
        self.status = CandidateStatus::RolledBack;
        self.evaluation = Some(EvaluationReport {
            passed: false,
            detail: reason.to_string(),
        });
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn candidate(version: u32) -> ProceduralSkill {
        ProceduralSkill {
            name: "handle_timeout".into(),
            version,
            steps: serde_json::json!({"retry_with": "backup_provider"}),
        }
    }

    #[test]
    fn a_passing_candidate_is_promoted_by_an_independent_evaluator() {
        let mut store = MemoryStore::new();
        let mut pipeline = PromotionPipeline::propose(candidate(1), "diagnostic-agent");
        pipeline.record_evaluation(EvaluationReport {
            passed: true,
            detail: "reused successfully in sandbox replay".into(),
        });
        pipeline.promote(&mut store, "evaluator-agent").unwrap();
        assert_eq!(pipeline.status(), CandidateStatus::Promoted);
        assert_eq!(store.get_skill("handle_timeout").unwrap().version, 1);
    }

    #[test]
    fn the_proposer_cannot_evaluate_and_promote_its_own_candidate() {
        let mut store = MemoryStore::new();
        let mut pipeline = PromotionPipeline::propose(candidate(1), "diagnostic-agent");
        pipeline.record_evaluation(EvaluationReport {
            passed: true,
            detail: "looks fine".into(),
        });
        let err = pipeline
            .promote(&mut store, "diagnostic-agent")
            .unwrap_err();
        assert_eq!(
            err,
            LearningError::EvaluatorMustBeIndependent("handle_timeout".into())
        );
    }

    #[test]
    fn a_regressing_candidate_is_rejected_before_promotion() {
        let mut store = MemoryStore::new();
        let mut pipeline = PromotionPipeline::propose(candidate(2), "diagnostic-agent");
        pipeline.record_evaluation(EvaluationReport {
            passed: false,
            detail: "regressed on replayed task set".into(),
        });
        let err = pipeline.promote(&mut store, "evaluator-agent").unwrap_err();
        assert_eq!(
            err,
            LearningError::PromotionRequiresPassingEvaluation("handle_timeout".into())
        );
        assert!(store.get_skill("handle_timeout").is_none());
    }

    #[test]
    fn rollback_restores_the_previously_promoted_version() {
        let mut store = MemoryStore::new();

        let mut v1 = PromotionPipeline::propose(candidate(1), "diagnostic-agent");
        v1.record_evaluation(EvaluationReport {
            passed: true,
            detail: "ok".into(),
        });
        v1.promote(&mut store, "evaluator-agent").unwrap();

        let mut v2 = PromotionPipeline::propose(candidate(2), "diagnostic-agent-2");
        v2.record_evaluation(EvaluationReport {
            passed: true,
            detail: "ok, later regressed in production".into(),
        });
        v2.promote(&mut store, "evaluator-agent").unwrap();
        assert_eq!(store.get_skill("handle_timeout").unwrap().version, 2);

        v2.rollback(&mut store, "caused repeated misroutes in production")
            .unwrap();
        assert_eq!(store.get_skill("handle_timeout").unwrap().version, 1);
        assert_eq!(v2.status(), CandidateStatus::RolledBack);
    }
}

"""
Unit tests for RepoProbe and DependEval benchmark adapters.
"""

from pathlib import Path
from devlensx.evaluation.repoprobe import (
    RepoProbeEvaluator,
    ChecklistItem,
    FactCategory,
    build_default_repoprobe_checklist,
)
from devlensx.evaluation.dependeval import (
    DependEvalEvaluator,
    DependencyGroundTruth,
    DependencyType,
    ImpactGroundTruth,
    build_default_dependeval_cases,
)


def test_repoprobe_evaluator():
    checklist = [
        ChecklistItem("c1", FactCategory.OVERVIEW, "Tic-Tac-Toe application", 1.0, ["Board", "MinimaxEngine"]),
        ChecklistItem("c2", FactCategory.OVERVIEW, "Does not use Redis", 1.0, ["Redis"], negative=True),
    ]

    claims = [
        {"subject": "Board", "predicate": "DEFINED_IN", "object": "Board.java", "verdict": "VERIFIED", "evidence_source": "Board.java", "line_reference": "L1-L20"},
        {"subject": "Redis", "predicate": "USES", "object": "RedisTemplate", "verdict": "INSUFFICIENT_EVIDENCE"},
    ]
    evidence_refs = [{"file_path": "Board.java", "line_start": 1, "line_end": 20}]

    metrics = RepoProbeEvaluator.evaluate(checklist, claims, evidence_refs, answer_text="Tic-Tac-Toe app. Does not use Redis.")
    assert metrics.total_checklist_items == 2
    assert metrics.covered_checklist_items == 2
    assert metrics.verified_claims == 1
    assert metrics.insufficient_claims == 1
    assert metrics.verified_claim_precision == 0.5
    assert metrics.supported_claim_recall == 1.0
    assert metrics.false_rejection_rate == 0.0


def test_dependeval_evaluator():
    gt_deps = [
        DependencyGroundTruth("GameController", "Board", DependencyType.CALLS),
        DependencyGroundTruth("GameController", "MinimaxEngine", DependencyType.CALLS),
    ]
    pred_triples = [
        ("GameController", "CALLS", "Board"),
        ("GameController", "CALLS", "MinimaxEngine"),
    ]
    dep_metrics = DependEvalEvaluator.evaluate_dependency_recognition(gt_deps, pred_triples)
    assert dep_metrics.precision == 1.0
    assert dep_metrics.recall == 1.0
    assert dep_metrics.f1_score == 1.0

    impact_gt = ImpactGroundTruth(
        target_symbol="Board.placeMove",
        expected_direct_callers=["GameController"],
        expected_transitive_dependents=["BoardPanel"],
        expected_test_suites=["BoardTest"],
    )
    predicted_impact = {
        "direct_callers": ["GameController"],
        "transitive_dependents": ["BoardPanel"],
        "affected_tests": ["BoardTest"],
        "risk_level": "HIGH",
    }
    impact_metrics = DependEvalEvaluator.evaluate_multi_file_impact(impact_gt, predicted_impact)
    assert impact_metrics.precision == 1.0
    assert impact_metrics.recall == 1.0
    assert impact_metrics.f1_score == 1.0

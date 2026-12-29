"""
DevLensX DependEval Benchmark Adapter
Implements repository-level dependency recognition, architecture construction,
and multi-file edit impact evaluation based on DependEval (ink7-sudo/DependEval).
"""

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import List, Dict, Any, Optional, Set, Tuple
import json


class DependencyType(str, Enum):
    CALLS = "CALLS"
    DEPENDS_ON = "DEPENDS_ON"
    EXTENDS = "EXTENDS"
    IMPLEMENTS = "IMPLEMENTS"
    IMPORTS = "IMPORTS"
    USES = "USES"


@dataclass
class DependencyGroundTruth:
    source_symbol: str
    target_symbol: str
    relation: DependencyType
    evidence_file: Optional[str] = None


@dataclass
class ImpactGroundTruth:
    target_symbol: str
    expected_direct_callers: List[str]
    expected_transitive_dependents: List[str]
    expected_test_suites: List[str]
    expected_risk: str = "MEDIUM"


@dataclass
class DependEvalMetrics:
    task_name: str
    total_evaluated: int = 0
    correct_count: int = 0
    precision: float = 0.0
    recall: float = 0.0
    f1_score: float = 0.0
    false_positive_cascade_rate: float = 0.0
    details: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_name": self.task_name,
            "total_evaluated": self.total_evaluated,
            "correct_count": self.correct_count,
            "precision": round(self.precision, 4),
            "recall": round(self.recall, 4),
            "f1_score": round(self.f1_score, 4),
            "false_positive_cascade_rate": round(self.false_positive_cascade_rate, 4),
            "details": self.details,
        }


class DependEvalEvaluator:
    """Evaluates repository dependency recognition, construction, and impact analysis."""

    @staticmethod
    def evaluate_dependency_recognition(
        ground_truth: List[DependencyGroundTruth],
        predicted_triples: List[Tuple[str, str, str]],  # (source, relation, target)
    ) -> DependEvalMetrics:
        """Task 1: Evaluates classification accuracy of code relationships."""
        gt_set = {(gt.source_symbol.lower(), gt.relation.value.upper(), gt.target_symbol.lower()) for gt in ground_truth}
        pred_set = {(p[0].lower(), p[1].upper(), p[2].lower()) for p in predicted_triples}

        tp = len(gt_set.intersection(pred_set))
        fp = len(pred_set - gt_set)
        fn = len(gt_set - pred_set)

        precision = tp / (tp + fp) if (tp + fp) > 0 else 1.0
        recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0

        return DependEvalMetrics(
            task_name="Task 1: Dependency Recognition",
            total_evaluated=len(gt_set),
            correct_count=tp,
            precision=precision,
            recall=recall,
            f1_score=f1,
            details={"true_positives": tp, "false_positives": fp, "false_negatives": fn},
        )

    @staticmethod
    def evaluate_repository_construction(
        ground_truth_clusters: Dict[str, List[str]],  # module/subsystem -> list of classes
        predicted_clusters: Dict[str, List[str]],
    ) -> DependEvalMetrics:
        """Task 2: Evaluates repository module/subsystem boundary decomposition."""
        total_symbols = sum(len(syms) for syms in ground_truth_clusters.values())
        correct_placements = 0

        # Build symbol -> expected subsystem
        sym_to_expected = {}
        for mod, syms in ground_truth_clusters.items():
            for s in syms:
                sym_to_expected[s.lower()] = mod.lower()

        # Build symbol -> predicted subsystem
        sym_to_pred = {}
        for mod, syms in predicted_clusters.items():
            for s in syms:
                sym_to_pred[s.lower()] = mod.lower()

        for s, expected_mod in sym_to_expected.items():
            pred_mod = sym_to_pred.get(s, "")
            # Match if module name contains or matches expected
            if expected_mod in pred_mod or pred_mod in expected_mod:
                correct_placements += 1

        accuracy = correct_placements / total_symbols if total_symbols > 0 else 1.0

        return DependEvalMetrics(
            task_name="Task 2: Repository Construction",
            total_evaluated=total_symbols,
            correct_count=correct_placements,
            precision=accuracy,
            recall=accuracy,
            f1_score=accuracy,
            details={"subsystems_evaluated": len(ground_truth_clusters)},
        )

    @staticmethod
    def evaluate_multi_file_impact(
        ground_truth: ImpactGroundTruth,
        predicted_impact: Dict[str, Any],
    ) -> DependEvalMetrics:
        """Task 3: Evaluates blast radius prediction and affected test detection."""
        pred_callers = {s.lower() for s in predicted_impact.get("direct_callers", [])}
        pred_transitive = {s.lower() for s in predicted_impact.get("transitive_dependents", [])}
        pred_tests = {s.lower() for s in predicted_impact.get("affected_tests", [])}

        exp_callers = {s.lower() for s in ground_truth.expected_direct_callers}
        exp_transitive = {s.lower() for s in ground_truth.expected_transitive_dependents}
        exp_tests = {s.lower() for s in ground_truth.expected_test_suites}

        # Check direct callers
        caller_tp = len(exp_callers.intersection(pred_callers))
        caller_fp = len(pred_callers - exp_callers)
        caller_fn = len(exp_callers - pred_callers)

        # Check transitive blast radius
        trans_tp = len(exp_transitive.intersection(pred_transitive))
        trans_fp = len(pred_transitive - exp_transitive)
        trans_fn = len(exp_transitive - pred_transitive)

        total_tp = caller_tp + trans_tp
        total_fp = caller_fp + trans_fp
        total_fn = caller_fn + trans_fn

        precision = total_tp / (total_tp + total_fp) if (total_tp + total_fp) > 0 else 1.0
        recall = total_tp / (total_tp + total_fn) if (total_tp + total_fn) > 0 else 1.0
        f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0

        # Cascade rate: False positives that blow up the blast radius uncontrollably
        cascade_rate = total_fp / max(len(exp_callers) + len(exp_transitive), 1)

        # Test suite recall
        test_matches = len(exp_tests.intersection(pred_tests))
        test_recall = test_matches / len(exp_tests) if exp_tests else 1.0

        return DependEvalMetrics(
            task_name="Task 3: Multi-file Editing Impact",
            total_evaluated=len(exp_callers) + len(exp_transitive),
            correct_count=total_tp,
            precision=precision,
            recall=recall,
            f1_score=f1,
            false_positive_cascade_rate=cascade_rate,
            details={
                "direct_callers_detected": caller_tp,
                "transitive_dependents_detected": trans_tp,
                "test_suite_recall": round(test_recall, 4),
                "predicted_risk": predicted_impact.get("risk_level", "UNKNOWN"),
                "expected_risk": ground_truth.expected_risk,
            },
        )


def build_default_dependeval_cases(repo_name: str) -> Dict[str, Any]:
    """Generates canonical DependEval benchmark targets for evaluated repositories."""
    if "tic-tac-toe" in repo_name.lower():
        return {
            "dependencies": [
                DependencyGroundTruth("GameController", "Board", DependencyType.CALLS),
                DependencyGroundTruth("GameController", "MinimaxEngine", DependencyType.CALLS),
                DependencyGroundTruth("BoardPanel", "GameController", DependencyType.CALLS),
                DependencyGroundTruth("MinimaxEngine", "Board", DependencyType.USES),
                DependencyGroundTruth("GameView", "BoardPanel", DependencyType.USES),
            ],
            "subsystems": {
                "Model": ["Board", "Cell", "GameMode", "GameResult", "EvaluationResult"],
                "Controller": ["GameController", "MoveController"],
                "View": ["GameView", "BoardPanel"],
                "Engine": ["MinimaxEngine", "SearchStat", "SearchResult"],
            },
            "impact_cases": [
                ImpactGroundTruth(
                    target_symbol="Board.placeMove",
                    expected_direct_callers=["GameController", "MinimaxEngine"],
                    expected_transitive_dependents=["BoardPanel", "GameView"],
                    expected_test_suites=["BoardTest", "GameControllerTest"],
                    expected_risk="HIGH",
                ),
                ImpactGroundTruth(
                    target_symbol="MinimaxEngine.getBestMove",
                    expected_direct_callers=["GameController"],
                    expected_transitive_dependents=["BoardPanel"],
                    expected_test_suites=["MinimaxEngineTest"],
                    expected_risk="MEDIUM",
                ),
            ],
        }
    elif "petclinic" in repo_name.lower():
        return {
            "dependencies": [
                DependencyGroundTruth("OwnerController", "OwnerRepository", DependencyType.DEPENDS_ON),
                DependencyGroundTruth("VetController", "VetRepository", DependencyType.DEPENDS_ON),
                DependencyGroundTruth("OwnerRepository", "Repository", DependencyType.EXTENDS),
            ],
            "subsystems": {
                "Owner": ["OwnerController", "OwnerRepository", "Owner", "Pet", "Visit"],
                "Vet": ["VetController", "VetRepository", "Vet", "Specialty"],
                "System": ["WelcomeController", "CrashController"],
            },
            "impact_cases": [
                ImpactGroundTruth(
                    target_symbol="OwnerRepository.findById",
                    expected_direct_callers=["OwnerController"],
                    expected_transitive_dependents=[],
                    expected_test_suites=["OwnerControllerTests"],
                    expected_risk="HIGH",
                ),
            ],
        }
    else:
        return {"dependencies": [], "subsystems": {}, "impact_cases": []}

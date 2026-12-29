"""
DevLensX RepoProbe Benchmark Adapter
Implements checklist-based atomic fact verification for repository Q&A.
Inspired by RepoProbe (Tencent-Hunyuan/RepoProbe).
"""

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import List, Dict, Any, Optional, Set
import re
import json

from devlensx.evaluation.models import Verdict
from devlensx.critic.claim_verifier import AtomicClaim, ClaimVerdict


class FactCategory(str, Enum):
    OVERVIEW = "OVERVIEW"
    ARCHITECTURE = "ARCHITECTURE"
    LOGIC = "LOGIC"
    IMPLEMENTATION = "IMPLEMENTATION"
    CITATION = "CITATION"


@dataclass
class ChecklistItem:
    """Atomic fact item for repository question-answering evaluation."""
    id: str
    category: FactCategory
    fact: str
    weight: float = 1.0
    expected_symbols: List[str] = field(default_factory=list)
    expected_files: List[str] = field(default_factory=list)
    negative: bool = False  # True if the fact asserts absence (e.g., repo does not use Redis)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "category": self.category.value,
            "fact": self.fact,
            "weight": self.weight,
            "expected_symbols": self.expected_symbols,
            "expected_files": self.expected_files,
            "negative": self.negative,
        }


@dataclass
class RepoProbeMetrics:
    """Quantitative evaluation metrics defined by the RepoProbe protocol."""
    total_checklist_items: int = 0
    covered_checklist_items: int = 0
    total_claims: int = 0
    verified_claims: int = 0
    ai_suggestions: int = 0
    insufficient_claims: int = 0
    verified_claim_precision: float = 0.0
    supported_claim_recall: float = 0.0
    false_rejection_rate: float = 0.0
    unsupported_acceptance_rate: float = 0.0
    citation_accuracy: float = 0.0
    category_scores: Dict[str, float] = field(default_factory=dict)
    overall_score: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_checklist_items": self.total_checklist_items,
            "covered_checklist_items": self.covered_checklist_items,
            "total_claims": self.total_claims,
            "verified_claims": self.verified_claims,
            "ai_suggestions": self.ai_suggestions,
            "insufficient_claims": self.insufficient_claims,
            "verified_claim_precision": round(self.verified_claim_precision, 4),
            "supported_claim_recall": round(self.supported_claim_recall, 4),
            "false_rejection_rate": round(self.false_rejection_rate, 4),
            "unsupported_acceptance_rate": round(self.unsupported_acceptance_rate, 4),
            "citation_accuracy": round(self.citation_accuracy, 4),
            "category_scores": {k: round(v, 4) for k, v in self.category_scores.items()},
            "overall_score": round(self.overall_score, 4),
        }


class RepoProbeEvaluator:
    """Evaluates assistant answers and claims against repository checklist facts."""

    @staticmethod
    def evaluate(
        checklist: List[ChecklistItem],
        claims: List[Dict[str, Any]],
        evidence_refs: List[Dict[str, Any]],
        answer_text: str = "",
        repo_root: Optional[Path] = None,
    ) -> RepoProbeMetrics:
        if not checklist:
            return RepoProbeMetrics()

        norm_answer = (answer_text or "").lower()
        verified_claims = [c for c in claims if c.get("verdict") == "VERIFIED"]
        insufficient_claims = [c for c in claims if c.get("verdict") in ("INSUFFICIENT_EVIDENCE", "NOT_VERIFIED")]
        suggestion_claims = [c for c in claims if c.get("verdict") == "AI_SUGGESTION"]

        # 1. Checklist Coverage
        category_weights: Dict[str, float] = {}
        category_earned: Dict[str, float] = {}
        covered_count = 0

        for item in checklist:
            cat = item.category.value
            category_weights[cat] = category_weights.get(cat, 0.0) + item.weight

            is_covered = False
            if item.negative:
                # Negative claim: covered if answer/claim explicitly mentions absence or marks insufficient
                matched_claims = [
                    c for c in claims
                    if any(s.lower() in str(c.get("subject", "")).lower() or s.lower() in str(c.get("object", "")).lower()
                           for s in item.expected_symbols)
                ]
                if any(c.get("verdict") in ("INSUFFICIENT_EVIDENCE", "NOT_VERIFIED") for c in matched_claims):
                    is_covered = True
                elif any(neg_word in norm_answer for neg_word in ("not found", "no evidence", "does not use", "not used", "absent")):
                    if any(s.lower() in norm_answer for s in item.expected_symbols):
                        is_covered = True
            else:
                # Positive claim: covered if verified claim matches expected symbol or answer covers fact
                matched_v = [
                    c for c in verified_claims
                    if any(s.lower() in str(c.get("subject", "")).lower() or s.lower() in str(c.get("object", "")).lower()
                           for s in item.expected_symbols)
                ]
                if matched_v:
                    is_covered = True
                elif item.expected_symbols and all(s.lower() in norm_answer for s in item.expected_symbols):
                    is_covered = True

            if is_covered:
                covered_count += 1
                category_earned[cat] = category_earned.get(cat, 0.0) + item.weight

        # 2. Citation Accuracy (file exists & range non-empty)
        valid_citations = 0
        total_citations = len(evidence_refs)
        for ref in evidence_refs:
            fpath = ref.get("file_path", "")
            if fpath:
                if repo_root and repo_root.exists():
                    full_p = (repo_root / fpath).resolve()
                    if full_p.exists() and full_p.is_file():
                        valid_citations += 1
                    else:
                        # Fallback: check suffix match in repo
                        if any(p.name == Path(fpath).name for p in repo_root.rglob(Path(fpath).name)):
                            valid_citations += 1
                else:
                    # In absence of repo_root, well-formed file path counts
                    if "/" in fpath or "\\" in fpath or fpath.endswith((".py", ".java", ".ts", ".tsx", ".js")):
                        valid_citations += 1

        citation_acc = (valid_citations / total_citations) if total_citations > 0 else 1.0

        # 3. Precision, Recall, Rejection, and Unsupported Acceptance
        total_claims_count = len(claims)
        verified_count = len(verified_claims)

        precision = (verified_count / total_claims_count) if total_claims_count > 0 else 1.0
        recall = (covered_count / len(checklist)) if checklist else 0.0

        # False Rejection: Claims that were actually in the checklist but marked INSUFFICIENT
        false_rejected = 0
        for item in checklist:
            if not item.negative:
                for c in insufficient_claims:
                    if any(s.lower() in str(c.get("subject", "")).lower() for s in item.expected_symbols):
                        false_rejected += 1
                        break
        false_rejection_rate = (false_rejected / len(insufficient_claims)) if insufficient_claims else 0.0

        # Unsupported Acceptance: Claims verified with empty evidence
        unsupported = sum(1 for c in verified_claims if not c.get("evidence_source") and not c.get("line_reference"))
        unsupported_acceptance_rate = (unsupported / verified_count) if verified_count > 0 else 0.0

        cat_scores = {
            cat: (category_earned.get(cat, 0.0) / category_weights[cat])
            for cat in category_weights if category_weights[cat] > 0
        }

        overall = (precision * 0.35) + (recall * 0.35) + (citation_acc * 0.20) + ((1.0 - false_rejection_rate) * 0.10)

        return RepoProbeMetrics(
            total_checklist_items=len(checklist),
            covered_checklist_items=covered_count,
            total_claims=total_claims_count,
            verified_claims=verified_count,
            ai_suggestions=len(suggestion_claims),
            insufficient_claims=len(insufficient_claims),
            verified_claim_precision=precision,
            supported_claim_recall=recall,
            false_rejection_rate=false_rejection_rate,
            unsupported_acceptance_rate=unsupported_acceptance_rate,
            citation_accuracy=citation_acc,
            category_scores=cat_scores,
            overall_score=overall,
        )


def build_default_repoprobe_checklist(repo_name: str) -> List[ChecklistItem]:
    """Generates canonical RepoProbe checklist for benchmark repositories."""
    if "tic-tac-toe" in repo_name.lower():
        return [
            ChecklistItem("ttt_ov_1", FactCategory.OVERVIEW, "Java desktop Tic-Tac-Toe application with Minimax AI", 1.0, ["Board", "MinimaxEngine", "GameController"]),
            ChecklistItem("ttt_arch_1", FactCategory.ARCHITECTURE, "MVC pattern separating Model, View, and Controller", 1.5, ["GameView", "GameController", "Board"]),
            ChecklistItem("ttt_arch_2", FactCategory.ARCHITECTURE, "Minimax AI engine selects optimal moves via recursive evaluation", 1.5, ["MinimaxEngine", "evaluateTerminal", "getBestMove"]),
            ChecklistItem("ttt_log_1", FactCategory.LOGIC, "Board maintains 3x3 grid state and checks terminal win/draw conditions", 1.5, ["Board", "Cell", "checkWinner"]),
            ChecklistItem("ttt_imp_1", FactCategory.IMPLEMENTATION, "Tictactoe class contains main entry point", 1.0, ["Tictactoe", "main"], ["Tictactoe.java"]),
            ChecklistItem("ttt_imp_2", FactCategory.IMPLEMENTATION, "BoardPanel renders GUI buttons for grid cells", 1.0, ["BoardPanel", "GameView"], ["BoardPanel.java"]),
            ChecklistItem("ttt_neg_1", FactCategory.OVERVIEW, "Does not use Spring Boot or Web framework", 1.0, ["SpringBoot", "SpringApplication"], negative=True),
            ChecklistItem("ttt_neg_2", FactCategory.OVERVIEW, "Does not use Redis or external database", 1.0, ["Redis", "RedisTemplate"], negative=True),
        ]
    elif "petclinic" in repo_name.lower():
        return [
            ChecklistItem("pc_ov_1", FactCategory.OVERVIEW, "Spring Boot reference application for veterinary clinic", 1.0, ["OwnerController", "PetClinicApplication"]),
            ChecklistItem("pc_arch_1", FactCategory.ARCHITECTURE, "Layered Spring MVC architecture: Controller -> Repository -> DB", 1.5, ["OwnerController", "OwnerRepository"]),
            ChecklistItem("pc_arch_2", FactCategory.ARCHITECTURE, "Spring Data JPA repositories manage entity persistence", 1.5, ["OwnerRepository", "VetRepository"]),
            ChecklistItem("pc_log_1", FactCategory.LOGIC, "OwnerController handles CRUD endpoints for pet owners and visits", 1.5, ["OwnerController", "findOwner", "initCreationForm"]),
            ChecklistItem("pc_imp_1", FactCategory.IMPLEMENTATION, "Owner entity models owner personal details and pet associations", 1.0, ["Owner", "Pet"], ["Owner.java"]),
            ChecklistItem("pc_neg_1", FactCategory.OVERVIEW, "Does not use Kafka or RabbitMQ message broker", 1.0, ["Kafka", "RabbitTemplate"], negative=True),
            ChecklistItem("pc_neg_2", FactCategory.OVERVIEW, "Does not use MongoDB NoSQL store", 1.0, ["MongoRepository", "MongoDB"], negative=True),
        ]
    elif "battleship" in repo_name.lower():
        return [
            ChecklistItem("bs_ov_1", FactCategory.OVERVIEW, "Python Battleship game with human and AI players", 1.0, ["Game", "AIPlayer", "Player"]),
            ChecklistItem("bs_arch_1", FactCategory.ARCHITECTURE, "Modular design decoupling Board, Player, and Game loop", 1.5, ["Game", "Player", "Board"]),
            ChecklistItem("bs_log_1", FactCategory.LOGIC, "AI player chooses target coordinates based on hit hunt/target strategy", 1.5, ["AIPlayer", "hunt_target", "make_move"]),
            ChecklistItem("bs_imp_1", FactCategory.IMPLEMENTATION, "Main execution script orchestrates rounds", 1.0, ["game", "main"], ["game.py"]),
            ChecklistItem("bs_neg_1", FactCategory.OVERVIEW, "Does not use Django or Flask framework", 1.0, ["Django", "Flask"], negative=True),
        ]
    else:
        return [
            ChecklistItem(f"{repo_name}_ov", FactCategory.OVERVIEW, f"Repository {repo_name} core components", 1.0, []),
        ]

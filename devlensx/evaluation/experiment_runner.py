"""
DevLensX Executable Ablation & Mutation-Benchmark Experiment Runner

Replaces static/placeholder metrics with a fully reproducible, code-computed
ablation study over real repositories parsed into URM/AST + graph edges.

Ablation Conditions:
  Condition A: Pass-through baseline (no retrieval, no verification)
  Condition B: Vector-only retrieval (FAISS TF-IDF or SentenceTransformers)
  Condition C: Hybrid retrieval (exact + vector + graph weighted/RRF fusion)
  Condition D: Condition C + ClaimVerifier (strict threshold=0.90, direct edges only)
  Condition E: Condition D + Calibrated Abstention (threshold=0.65, transitive + negative proofs)

Statistics reported (zero external dependencies beyond stdlib):
  - Confusion matrix (TP, FP, TN, FN)
  - Precision, Recall, F1, FRR, UAR, Specificity, Balanced Accuracy
  - Wilson 95% confidence intervals
  - McNemar's test (continuity-corrected chi-squared, df=1) comparing Condition E vs A/B/C/D
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from devlensx.critic.claim_verifier import ClaimVerifierEngine
from devlensx.retrieval.hybrid_retriever import HybridContextRetriever
from devlensx.retrieval.vector_store import FAISSVectorStore

ABSENT_TECH_CANDIDATES = ("redis", "kafka", "rabbitmq", "elasticsearch", "mongodb")


def wilson_ci(successes: int, total: int, z: float = 1.959963984540054) -> List[float]:
    """95% Wilson score interval for a binomial proportion."""
    if total <= 0:
        return [0.0, 0.0]
    p = successes / total
    denom = 1.0 + (z * z) / total
    center = (p + (z * z) / (2.0 * total)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * total)) / total)) / denom
    return [round(max(0.0, center - half), 4), round(min(1.0, center + half), 4)]


def mcnemar_test(correct_ref: List[bool], correct_new: List[bool]) -> Dict[str, Any]:
    """Continuity-corrected McNemar's test (exact normal tail via math.erfc for df=1)."""
    b = sum(1 for r, n in zip(correct_ref, correct_new) if r and not n)
    c = sum(1 for r, n in zip(correct_ref, correct_new) if not r and n)
    discordant = b + c
    if discordant == 0:
        return {"b_ref_only": b, "c_new_only": c, "chi2": 0.0, "p_value": 1.0, "significant_0_05": False}
    chi2 = ((abs(b - c) - 1.0) ** 2) / discordant if abs(b - c) > 1.0 else 0.0
    p_value = math.erfc(math.sqrt(chi2 / 2.0))
    return {
        "b_ref_only": b,
        "c_new_only": c,
        "chi2": round(chi2, 4),
        "p_value": round(p_value, 6),
        "significant_0_05": p_value < 0.05,
    }


def _compute_metrics(labels: List[bool], preds: List[bool]) -> Dict[str, Any]:
    tp = sum(1 for y, p in zip(labels, preds) if y and p)
    fp = sum(1 for y, p in zip(labels, preds) if not y and p)
    tn = sum(1 for y, p in zip(labels, preds) if not y and not p)
    fn = sum(1 for y, p in zip(labels, preds) if y and not p)
    pos = tp + fn
    neg = tn + fp
    pred_pos = tp + fp
    precision = tp / pred_pos if pred_pos else 0.0
    recall = tp / pos if pos else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    frr = fn / pos if pos else 0.0
    uar = fp / pred_pos if pred_pos else 0.0
    specificity = tn / neg if neg else 0.0
    balanced_acc = (recall + specificity) / 2.0
    accuracy = (tp + tn) / len(labels) if labels else 0.0
    return {
        "confusion_matrix": {"tp": tp, "fp": fp, "tn": tn, "fn": fn},
        "verified_claim_precision": round(precision, 4),
        "precision_ci95": wilson_ci(tp, pred_pos),
        "supported_claim_recall": round(recall, 4),
        "recall_ci95": wilson_ci(tp, pos),
        "overall_f1": round(f1, 4),
        "false_rejection_rate": round(frr, 4),
        "frr_ci95": wilson_ci(fn, pos),
        "unsupported_acceptance_rate": round(uar, 4),
        "uar_ci95": wilson_ci(fp, pred_pos),
        "specificity": round(specificity, 4),
        "balanced_accuracy": round(balanced_acc, 4),
        "accuracy": round(accuracy, 4),
        "accepted_count": pred_pos,
        "total_claims": len(labels),
    }


def _short(name: Any) -> str:
    return ClaimVerifierEngine._short_name(name)


def _detect_absent_techs(classes: List[Dict[str, Any]]) -> List[str]:
    blob = " ".join(
        f"{c.get('name', '')} {c.get('file', '')} {c.get('file_imports', '')} {c.get('injected_dependencies', '')}"
        for c in classes
    ).lower()
    return [t for t in ABSENT_TECH_CANDIDATES if t not in blob]


def _build_manifest_stub(repo_path: Path, classes: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Reads real dependency manifest entries if present so negative proofs reflect actual files."""
    deps: List[str] = []
    for fname in ("pom.xml", "build.gradle", "package.json", "requirements.txt", "pyproject.toml"):
        fpath = repo_path / fname
        if fpath.exists():
            try:
                deps.append(fpath.read_text(encoding="utf-8", errors="ignore")[:8000])
            except Exception:
                pass
    if deps:
        return {"dependencies": deps, "manifest_files_scanned": True}
    return {"dependencies": [c.get("file_imports", "") for c in classes if c.get("file_imports")][:50]}


def build_benchmark_claims(
    repo_name: str,
    classes: List[Dict[str, Any]],
    edges: List[Dict[str, Any]],
    max_per_bucket: int = 15,
    seed: int = 42,
) -> List[Dict[str, Any]]:
    """
    Constructs a deterministic, ground-truth labeled benchmark from real parsed repository
    facts plus mutation-injected hallucinations (false edges, phantom symbols, absent tech).
    """
    rng = random.Random(seed)
    class_names = sorted({c["name"] for c in classes if isinstance(c, dict) and c.get("name") and c.get("kind", "class") != "method"})
    class_set = set(class_names)
    edge_pairs = {( _short(e.get("source")), _short(e.get("target")), str(e.get("type", "DEPENDS_ON")).upper() ) for e in edges}
    any_edge_pair = {(s, t) for s, t, _ in edge_pairs}

    claims: List[Dict[str, Any]] = []

    def _add(text: str, sub: str, pred: str, obj: str, is_true: bool, category: str) -> None:
        claims.append({
            "repo": repo_name,
            "text": text,
            "subject": sub,
            "predicate": pred,
            "object": obj,
            "is_true": is_true,
            "category": category,
        })

    # 1. True structural claims directly from parsed graph edges
    valid_edges = [
        (s, t, et) for (s, t, et) in sorted(edge_pairs)
        if s in class_set and t in class_set and s != t
    ]
    rng.shuffle(valid_edges)
    for s, t, et in valid_edges[:max_per_bucket]:
        verb = "calls" if et in ("CALLS", "INVOKES") else ("extends" if et == "EXTENDS" else ("implements" if et == "IMPLEMENTS" else "depends on"))
        _add(f"{s} {verb} {t}", s, verb, t, True, f"true_{et.lower()}")

    # 2. True negative claims for demonstrably absent technologies
    absent_techs = _detect_absent_techs(classes)
    for tech in absent_techs[:3]:
        _add(f"Repository does not use {tech}", tech.capitalize(), "absent_from", "Repository", True, "true_negative_tech")

    # 3. Mutation: inverted edge direction (where reverse edge does not exist)
    inverted = []
    for s, t, et in valid_edges:
        if (t, s) not in any_edge_pair:
            verb = "calls" if et in ("CALLS", "INVOKES") else ("extends" if et == "EXTENDS" else "depends on")
            inverted.append((t, verb, s))
    rng.shuffle(inverted)
    for s, verb, t in inverted[:max(5, max_per_bucket // 2)]:
        _add(f"{s} {verb} {t}", s, verb, t, False, "mut_inverted_edge")

    # 4. Mutation: unconnected real class pairs
    unconnected = []
    if len(class_names) >= 2:
        attempts = 0
        while len(unconnected) < max(5, max_per_bucket // 2) and attempts < 200:
            attempts += 1
            a, b = rng.sample(class_names, 2)
            if (a, b) not in any_edge_pair and (b, a) not in any_edge_pair:
                unconnected.append((a, b))
    for a, b in unconnected:
        _add(f"{a} extends {b}", a, "extends", b, False, "mut_false_inheritance")

    # 5. Mutation: phantom hallucinated symbol
    for name in (class_names[:max(4, max_per_bucket // 3)] if class_names else ["App"]):
        phantom = f"Phantom{name}Gateway"
        if phantom not in class_set:
            _add(f"{name} calls {phantom}", name, "calls", phantom, False, "mut_phantom_symbol")

    # 6. Mutation: false infrastructure presence claims
    for tech in absent_techs[:3]:
        _add(f"Repository uses {tech} for caching", tech.capitalize(), "uses", tech, False, "mut_absent_tech")

    # Sort for deterministic ordering and hashing
    claims.sort(key=lambda c: (c["repo"], c["category"], c["text"]))
    return claims


def _git_commit_short() -> str:
    try:
        proc = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=5)
        if proc.returncode == 0:
            return proc.stdout.strip()
    except Exception:
        pass
    return "unknown"


def _extract_model_and_edges(repo_path: Path) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Any]:
    """Parses a real repository using DevLensX's URM/RepositoryIntelligenceEngine."""
    from devlensx.repository_memory import RepositoryIntelligenceEngine
    intel = RepositoryIntelligenceEngine().analyze(str(repo_path))
    model = intel.model or {}
    classes = [c for c in (model.get("classes") or []) if isinstance(c, dict)]
    edges = [e for e in (model.get("relationships") or []) if isinstance(e, dict)]
    return classes, edges, intel.graph_store


def _evaluate_repo_conditions(
    repo_name: str,
    repo_path: Path,
    classes: List[Dict[str, Any]],
    edges: List[Dict[str, Any]],
    graph_store: Any,
    claims: List[Dict[str, Any]],
) -> Dict[str, Any]:
    manifest = _build_manifest_stub(repo_path, classes)

    # Index vector store & hybrid retriever once per repo
    retriever = HybridContextRetriever(graph_store=graph_store)
    retriever.index_repository_model({"classes": classes})
    vec_store: FAISSVectorStore = retriever.vector_store

    preds: Dict[str, List[bool]] = {k: [] for k in ("Condition A", "Condition B", "Condition C", "Condition D", "Condition E")}
    labels: List[bool] = []

    for claim in claims:
        labels.append(bool(claim["is_true"]))
        text = claim["text"]
        sub = claim["subject"]
        obj = claim["object"]
        is_neg_claim = claim["category"] == "true_negative_tech"

        # Condition A: Pass-through unverified baseline
        preds["Condition A"].append(True)

        # Condition B: Vector-only retrieval (no graph, no verifier)
        vhits = vec_store.search(text, top_k=5)
        vnames = {((h.get("metadata") or {}).get("class_name") or "").lower() for h in vhits}
        if is_neg_claim:
            preds["Condition B"].append(False)  # pure vector similarity cannot prove absence
        else:
            preds["Condition B"].append(sub.lower() in vnames and obj.lower() in vnames)

        # Condition C: Hybrid retrieval (exact + vector + graph weighted/RRF, no verifier)
        hctx = retriever.retrieve_context(text, top_k_graph=10, top_k_vector=5)
        hnames = {(n.get("class_name") or "").lower() for n in hctx.get("relevant_ast_nodes", [])}
        if is_neg_claim:
            preds["Condition C"].append(False)
        else:
            preds["Condition C"].append(sub.lower() in hnames and obj.lower() in hnames)

        # Condition D: Hybrid + ClaimVerifier strict (threshold=0.90, direct edges only, no manifest proofs)
        res_d = ClaimVerifierEngine.extract_and_verify_claims(
            text,
            classes,
            graph_edges=edges,
            manifest_data=None,
            abstention_threshold=0.90,
            allow_transitive=False,
        )
        preds["Condition D"].append(res_d["verified_claims_count"] > 0)

        # Condition E: Hybrid + ClaimVerifier calibrated (threshold=0.65, transitive BFS + manifest negative proofs)
        res_e = ClaimVerifierEngine.extract_and_verify_claims(
            text,
            classes,
            graph_edges=edges,
            manifest_data=manifest,
            abstention_threshold=ClaimVerifierEngine.DEFAULT_ABSTENTION_THRESHOLD,
            allow_transitive=True,
        )
        preds["Condition E"].append(res_e["verified_claims_count"] > 0)

    return {
        "repo": repo_name,
        "claims_count": len(claims),
        "classes_count": len(classes),
        "edges_count": len(edges),
        "embedding_backend": vec_store.backend_name,
        "labels": labels,
        "preds": preds,
    }


class ExperimentRunner:
    """Runs real, reproducible, code-computed ablation experiments across Conditions A-E."""

    CONDITIONS = [
        "Condition A: Pass-Through Baseline (No Retrieval / No Verifier)",
        "Condition B: Vector-Only Retrieval (FAISS, No Verifier)",
        "Condition C: Hybrid Retrieval (Exact + Vector + Graph RRF, No Verifier)",
        "Condition D: Condition C + ClaimVerifier (Strict 0.90, Direct Only)",
        "Condition E: Condition D + Calibrated Abstention (0.65, Transitive + Negative Proofs)",
    ]

    DEFAULT_REPOS = [
        ("spring-petclinic", Path("eval_repos/spring-petclinic")),
        ("sp-portfolio", Path("eval_repos/sp-portfolio")),
        ("battleship-python", Path("eval_repos/battleship-python")),
    ]

    @classmethod
    def run_ablation_experiment(
        cls,
        repo_specs: Optional[List[Tuple[str, Path]]] = None,
        max_per_bucket: int = 15,
        seed: int = 42,
        output_file: Optional[Path] = Path("RESEARCH_EXPERIMENT_REPORT.json"),
    ) -> Dict[str, Any]:
        specs = repo_specs or [(n, p) for n, p in cls.DEFAULT_REPOS if p.exists()]
        if not specs:
            raise FileNotFoundError("No evaluation repositories found under eval_repos/.")

        t0 = time.perf_counter()
        pooled_labels: List[bool] = []
        pooled_preds: Dict[str, List[bool]] = {f"Condition {c}": [] for c in "ABCDE"}
        all_claims: List[Dict[str, Any]] = []
        per_repo: Dict[str, Any] = {}
        embedding_backend = "unknown"

        for repo_name, repo_path in specs:
            classes, edges, graph_store = _extract_model_and_edges(repo_path)
            claims = build_benchmark_claims(repo_name, classes, edges, max_per_bucket=max_per_bucket, seed=seed)
            if not claims:
                continue
            repo_res = _evaluate_repo_conditions(repo_name, repo_path, classes, edges, graph_store, claims)
            embedding_backend = repo_res["embedding_backend"]
            all_claims.extend(claims)
            pooled_labels.extend(repo_res["labels"])
            for k in pooled_preds:
                pooled_preds[k].extend(repo_res["preds"][k])

            per_repo[repo_name] = {
                "claims_count": repo_res["claims_count"],
                "classes_count": repo_res["classes_count"],
                "edges_count": repo_res["edges_count"],
                "conditions": {k: _compute_metrics(repo_res["labels"], repo_res["preds"][k]) for k in pooled_preds},
            }

        condition_results: Dict[str, Dict[str, Any]] = {}
        for idx, cond_key in enumerate(pooled_preds):
            metrics = _compute_metrics(pooled_labels, pooled_preds[cond_key])
            metrics["name"] = cls.CONDITIONS[idx]
            condition_results[cond_key] = metrics

        # Paired McNemar significance tests: Condition E vs every prior condition
        correct_e = [p == y for p, y in zip(pooled_preds["Condition E"], pooled_labels)]
        significance: Dict[str, Any] = {}
        for ref_key in ("Condition A", "Condition B", "Condition C", "Condition D"):
            correct_ref = [p == y for p, y in zip(pooled_preds[ref_key], pooled_labels)]
            significance[f"Condition E vs {ref_key}"] = mcnemar_test(correct_ref, correct_e)

        dataset_hash = hashlib.sha256(json.dumps(all_claims, sort_keys=True).encode("utf-8")).hexdigest()[:16]
        elapsed_s = round(time.perf_counter() - t0, 3)

        prec_a = condition_results["Condition A"]["verified_claim_precision"]
        prec_c = condition_results["Condition C"]["verified_claim_precision"]
        prec_e = condition_results["Condition E"]["verified_claim_precision"]
        uar_a = condition_results["Condition A"]["unsupported_acceptance_rate"]
        uar_e = condition_results["Condition E"]["unsupported_acceptance_rate"]

        report = {
            "experiment_timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "execution_mode": "DETERMINISTIC_MUTATION_BENCHMARK",
            "git_commit": _git_commit_short(),
            "seed": seed,
            "dataset_sha256": dataset_hash,
            "elapsed_seconds": elapsed_s,
            "embedding_backend": embedding_backend,
            "static_analyzers_available": {
                "semgrep": shutil.which("semgrep") is not None,
                "ast_grep": any(shutil.which(b) is not None for b in ("ast-grep", "sg", "ast-grep.cmd")),
            },
            "research_question": (
                "Can deterministic claim-level verification over repository AST/graph evidence "
                "improve precision and reduce unsupported acceptance compared with unverified "
                "baseline, vector-only, and hybrid retrieval?"
            ),
            "conclusion": (
                f"Computed on {len(pooled_labels)} real + mutation-injected claims across "
                f"{len(per_repo)} repositories (mode=DETERMINISTIC_MUTATION_BENCHMARK, "
                f"backend={embedding_backend}): Precision moved from {prec_a:.1%} (A) / "
                f"{prec_c:.1%} (C) to {prec_e:.1%} (E), while unsupported acceptance dropped "
                f"from {uar_a:.1%} (A) to {uar_e:.1%} (E)."
            ),
            "total_benchmark_cases": len(pooled_labels),
            "repositories_evaluated": sorted(per_repo.keys()),
            "conditions": condition_results,
            "mcnemar_significance": significance,
            "per_repository": per_repo,
            "limitations": [
                "Mutation-injected claims measure structural grounding recall/precision deterministically; they do not substitute for multi-annotator human evaluation of free-form LLM prose.",
                "Live LLM generation (multi-model Gemini/GPT/Qwen comparison + Self-RAG baseline) requires configured provider API keys and should be evaluated separately.",
            ],
        }

        if output_file is not None:
            Path(output_file).write_text(json.dumps(report, indent=2), encoding="utf-8")
        return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Run real DevLensX A-E ablation benchmark.")
    parser.add_argument("--max-per-bucket", type=int, default=15)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--quick", action="store_true", help="Run small fast benchmark (CI smoke check).")
    parser.add_argument("--output", type=str, default="RESEARCH_EXPERIMENT_REPORT.json")
    args = parser.parse_args()

    max_b = 6 if args.quick else args.max_per_bucket
    out = None if args.quick and args.output == "RESEARCH_EXPERIMENT_REPORT.json" else Path(args.output)
    report = ExperimentRunner.run_ablation_experiment(max_per_bucket=max_b, seed=args.seed, output_file=out)
    print(json.dumps({
        "execution_mode": report["execution_mode"],
        "total_benchmark_cases": report["total_benchmark_cases"],
        "repositories": report["repositories_evaluated"],
        "embedding_backend": report["embedding_backend"],
        "elapsed_seconds": report["elapsed_seconds"],
        "summary": {
            k: {
                "precision": v["verified_claim_precision"],
                "recall": v["supported_claim_recall"],
                "f1": v["overall_f1"],
                "uar": v["unsupported_acceptance_rate"],
                "frr": v["false_rejection_rate"],
                "bal_acc": v["balanced_accuracy"],
            }
            for k, v in report["conditions"].items()
        },
        "mcnemar": report["mcnemar_significance"],
    }, indent=2))


if __name__ == "__main__":
    main()

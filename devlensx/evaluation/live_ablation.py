"""
Live Multi-LLM & Self-RAG vs Deterministic ClaimVerifier Comparison Runner.

Evaluates real repository claims using any configured LLM provider (openai, gemini, glm, etc.):
  - Vanilla LLM judgment: asks the model if a claim is true without AST/graph evidence
  - Self-RAG / Self-Critique: asks the model to self-critique its own claim with confidence
  - DevLensX ClaimVerifier: deterministic external verification over AST/graph edges

Usage:
  python -m devlensx.evaluation.live_ablation --providers openai --limit 16
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from devlensx.critic.claim_verifier import ClaimVerifierEngine
from devlensx.evaluation.experiment_runner import (
    _compute_metrics,
    _extract_model_and_edges,
    build_benchmark_claims,
    mcnemar_test,
)
from devlensx.llm.provider import get_llm_provider


def _parse_yes_no(text: str) -> bool:
    t = (text or "").strip().upper()
    if t.startswith("SUPPORTED") or t.startswith("YES") or t.startswith("TRUE"):
        return True
    if t.startswith("UNSUPPORTED") or t.startswith("NO") or t.startswith("FALSE"):
        return False
    return "SUPPORTED" in t and "UNSUPPORTED" not in t


def run_live_comparison(
    providers: List[str],
    repo_name: str = "spring-petclinic",
    repo_path: Path = Path("eval_repos/spring-petclinic"),
    limit: int = 16,
    output_file: Path = Path("LIVE_LLM_ABLATION_REPORT.json"),
) -> Dict[str, Any]:
    classes, edges, _ = _extract_model_and_edges(repo_path)
    all_claims = build_benchmark_claims(repo_name, classes, edges, max_per_bucket=10, seed=42)
    positives = [c for c in all_claims if c["is_true"]][: limit // 2]
    negatives = [c for c in all_claims if not c["is_true"]][: limit - len(positives)]
    claims = positives + negatives
    labels = [bool(c["is_true"]) for c in claims]

    # DevLensX deterministic ClaimVerifier baseline (same claims)
    det_preds = [
        ClaimVerifierEngine.extract_and_verify_claims(
            c["text"], classes, graph_edges=edges, manifest_data={"dependencies": ["pom.xml"]}, abstention_threshold=0.65
        )["verified_claims_count"] > 0
        for c in claims
    ]
    det_metrics = _compute_metrics(labels, det_preds)
    det_correct = [p == y for p, y in zip(det_preds, labels)]

    results: Dict[str, Any] = {}
    for pname in providers:
        prov = get_llm_provider(pname)
        if not prov or not prov.health().get("ok"):
            results[pname] = {"status": "SKIPPED_UNAVAILABLE", "health": prov.health() if prov else None}
            continue

        vanilla_preds: List[bool] = []
        self_rag_preds: List[bool] = []
        errors = 0
        for c in claims:
            v_prompt = (
                f"Repository: {repo_name}\n"
                f"Claim: {c['text']}\n"
                "Answer with exactly ONE word: SUPPORTED or UNSUPPORTED."
            )
            v_resp = prov.generate(v_prompt, system_prompt="Judge whether the claim is true of the repository.", temperature=0.0, max_tokens=16)
            if v_resp is None:
                errors += 1
                vanilla_preds.append(None)
                self_rag_preds.append(None)
                continue
            vanilla_preds.append(_parse_yes_no(v_resp))

            sr_prompt = (
                f"Repository: {repo_name}\nClaim: {c['text']}\n"
                f"Initial verdict: {v_resp.strip()}\n"
                "Critique your own verdict carefully for possible hallucination or inverted dependency. "
                "Start your response with SUPPORTED or UNSUPPORTED."
            )
            sr_resp = prov.generate(sr_prompt, system_prompt="Self-critique your code claim strictly.", temperature=0.0, max_tokens=48)
            self_rag_preds.append(_parse_yes_no(sr_resp or v_resp))

        valid_idx = [i for i, p in enumerate(vanilla_preds) if p is not None]
        if not valid_idx:
            results[pname] = {
                "status": "PROVIDER_ERROR_ALL_FAILED",
                "model": prov.model(),
                "errors": errors,
                "reason": "All live API calls failed (e.g. HTTP 429 quota/rate limit); metrics omitted to avoid invalid data.",
            }
            continue

        v_labels = [labels[i] for i in valid_idx]
        v_valid = [bool(vanilla_preds[i]) for i in valid_idx]
        sr_valid = [bool(self_rag_preds[i]) for i in valid_idx]
        det_valid = [det_correct[i] for i in valid_idx]
        v_metrics = _compute_metrics(v_labels, v_valid)
        sr_metrics = _compute_metrics(v_labels, sr_valid)
        results[pname] = {
            "status": "OK" if errors == 0 else "PARTIAL_OK",
            "model": prov.model(),
            "evaluated_claims": len(valid_idx),
            "errors": errors,
            "vanilla_llm": v_metrics,
            "self_rag_critique": sr_metrics,
            "mcnemar_devlensx_vs_vanilla": mcnemar_test([p == y for p, y in zip(v_valid, v_labels)], det_valid),
            "mcnemar_devlensx_vs_self_rag": mcnemar_test([p == y for p, y in zip(sr_valid, v_labels)], det_valid),
        }

    report = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "repository": repo_name,
        "total_claims": len(claims),
        "devlensx_claim_verifier": det_metrics,
        "providers": results,
    }
    output_file.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--providers", default="openai", help="Comma-separated provider names (e.g. openai,gemini,glm)")
    parser.add_argument("--repo", default="spring-petclinic")
    parser.add_argument("--repo-path", default="eval_repos/spring-petclinic")
    parser.add_argument("--limit", type=int, default=16)
    parser.add_argument("--output", default="LIVE_LLM_ABLATION_REPORT.json")
    args = parser.parse_args()
    report = run_live_comparison(
        [p.strip() for p in args.providers.split(",") if p.strip()],
        repo_name=args.repo,
        repo_path=Path(args.repo_path),
        limit=args.limit,
        output_file=Path(args.output),
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()

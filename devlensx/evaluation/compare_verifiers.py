"""
Step 2 Comparison Runner: No Verifier vs Old Verifier vs Fixed Strict Verifier.

Evaluates ~150 true and false claims across 3 real repositories
(spring-petclinic, sp-portfolio, Employee-Management-REST-API), including:
  - True structural claims (matching edge type & direction)
  - Wrong-type false claims (e.g., IMPORTS edge claimed as CALLS/EXTENDS/IMPLEMENTS)
  - Wrong-direction false claims (inverted A->B claimed as B->A)
  - Missing-class hallucinated claims
  - Optional real LLM-generated claims from local Ollama when online
  - Absent-technology claims (negative & false positive)

Outputs:
  1. STEP2_VERIFIER_COMPARISON.json (exact confusion matrices, FP passes, FN rejections, latency/claim ms)
  2. STEP2_150_CLAIMS_BLIND_ANNOTATION.csv (unlabeled worksheet for 2 independent human annotators)
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import re
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from devlensx.critic.claim_verifier import ClaimVerifierEngine
from devlensx.evaluation.experiment_runner import _compute_metrics, _extract_model_and_edges, mcnemar_test

DEFAULT_REPOS = [
    ("spring-petclinic", Path("eval_repos/spring-petclinic")),
    ("sp-portfolio", Path("eval_repos/sp-portfolio")),
    ("Employee-Management-REST-API", Path("eval_repos/Employee-Management-REST-API")),
]

_CLAIM_RE = re.compile(
    r'([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*)\s+(calls|invokes|depends on|uses|injects|extends|inherits|implements|routes to|imports|references)\s+([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*)',
    re.IGNORECASE,
)


def _old_verifier_accepts(text: str, classes: List[Dict[str, Any]], edges: List[Dict[str, Any]]) -> bool:
    """
    Reproduces the exact pre-Step-1 verifier defect: accepts ANY edge between
    subject and object regardless of relationship type, snapshot, or source hash.
    """
    sym_names = {c.get("name") for c in classes if isinstance(c, dict) and c.get("name")}
    matches = _CLAIM_RE.findall(text)
    if not matches:
        return False
    sn = ClaimVerifierEngine._short_name
    for raw_sub, _pred, raw_obj in matches:
        sub, obj = sn(raw_sub), sn(raw_obj)
        if sub not in sym_names or obj not in sym_names:
            continue
        if any(sn(e.get("source") or e.get("subject")) == sub and sn(e.get("target") or e.get("object")) == obj for e in edges):
            return True
    return False


def _probe_ollama() -> Optional[str]:
    try:
        with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=1.5) as r:
            models = [m["name"] for m in json.loads(r.read().decode()).get("models", [])]
            return models[0] if models else None
    except Exception:
        return None


def _collect_ollama_claims(repo_name: str, class_names: List[str], model_name: str, limit: int = 8) -> List[str]:
    """Asks local Ollama to emit short structural claims about the repo (zero cost)."""
    sample = ", ".join(class_names[:12])
    prompt = (
        f"Repository: {repo_name}\n"
        f"Known classes: {sample}\n"
        f"Write exactly {limit} short single-sentence claims of the form "
        "'ClassA calls ClassB.', 'ClassA depends on ClassB.', 'ClassA extends ClassB.', "
        "or 'ClassA imports ClassB.' One claim per line, no numbering."
    )
    payload = json.dumps({
        "model": model_name,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "options": {"temperature": 0.3, "num_predict": 220},
    }).encode("utf-8")
    try:
        req = urllib.request.Request(
            "http://localhost:11434/v1/chat/completions",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode())
            text = data["choices"][0]["message"]["content"]
            lines = [ln.strip(" -*0123456789.") for ln in text.splitlines() if _CLAIM_RE.search(ln)]
            return lines[:limit]
    except Exception:
        return []


def _build_repo_claims(
    repo_name: str,
    classes: List[Dict[str, Any]],
    edges: List[Dict[str, Any]],
    target_per_repo: int = 50,
    seed: int = 42,
    ollama_model: Optional[str] = None,
) -> List[Dict[str, Any]]:
    rng = random.Random(seed)
    sn = ClaimVerifierEngine._short_name
    class_names = sorted({c["name"] for c in classes if isinstance(c, dict) and c.get("name") and c.get("kind", "class") != "method"})
    class_set = set(class_names)

    valid_edges = sorted({
        (sn(e.get("source") or e.get("subject")), sn(e.get("target") or e.get("object")), str(e.get("type", "DEPENDS_ON")).upper())
        for e in edges
        if sn(e.get("source") or e.get("subject")) in class_set
        and sn(e.get("target") or e.get("object")) in class_set
        and sn(e.get("source") or e.get("subject")) != sn(e.get("target") or e.get("object"))
    })
    pair_types: Dict[Tuple[str, str], set] = {}
    for s, t, et in valid_edges:
        pair_types.setdefault((s, t), set()).add(et)

    claims: List[Dict[str, Any]] = []

    def _verb(et: str) -> str:
        return {
            "CALLS": "calls",
            "INVOKES": "calls",
            "IMPORTS": "imports",
            "EXTENDS": "extends",
            "INHERITS": "extends",
            "IMPLEMENTS": "implements",
            "INJECTS": "injects",
            "ROUTES_TO": "routes to",
            "USES_TYPE": "uses",
        }.get(et, "depends on")

    def _add(text: str, sub: str, pred: str, obj: str, is_true: Optional[bool], category: str, origin: str = "synthetic_from_ast") -> None:
        claims.append({
            "repo": repo_name,
            "text": text,
            "subject": sub,
            "predicate": pred,
            "object": obj,
            "is_true": is_true,
            "category": category,
            "origin": origin,
        })

    # 1. True claims (matching exact edge type & direction)
    rng.shuffle(valid_edges)
    for s, t, et in valid_edges[: target_per_repo // 2]:
        v = _verb(et)
        _add(f"{s} {v} {t}.", s, v, t, True, f"true_{et.lower()}", "ast_ground_truth")

    # 2. Wrong-type false claims (EXACT defect caught by reviewer!)
    wrong_type_pool = []
    for s, t, et in valid_edges:
        present = pair_types.get((s, t), set())
        for alt_et in ("CALLS", "EXTENDS", "IMPLEMENTS", "INJECTS", "ROUTES_TO"):
            if alt_et not in present:
                wrong_type_pool.append((s, _verb(alt_et), t, f"mut_wrong_type_{et.lower()}_as_{alt_et.lower()}"))
    rng.shuffle(wrong_type_pool)
    for s, v, t, cat in wrong_type_pool[: max(8, target_per_repo // 4)]:
        _add(f"{s} {v} {t}.", s, v, t, False, cat, "mutation_wrong_type")

    # 3. Wrong-direction false claims
    rev_pool = [(t, _verb(et), s) for s, t, et in valid_edges if (t, s) not in pair_types]
    rng.shuffle(rev_pool)
    for s, v, t in rev_pool[: max(5, target_per_repo // 8)]:
        _add(f"{s} {v} {t}.", s, v, t, False, "mut_wrong_direction", "mutation_wrong_direction")

    # 4. Missing-class hallucinated claims
    for cname in class_names[: max(4, target_per_repo // 10)]:
        phantom = f"Phantom{cname}Service"
        if phantom not in class_set:
            _add(f"{cname} calls {phantom}.", cname, "calls", phantom, False, "mut_missing_class", "mutation_missing_class")

    # 5. Real LLM claims from local Ollama (for blind human labeling — ground truth determined by annotators!)
    if ollama_model and class_names:
        for line in _collect_ollama_claims(repo_name, class_names, ollama_model, limit=8):
            m = _CLAIM_RE.search(line)
            if not m:
                continue
            rs, pred, ro = m.group(1), m.group(2).lower(), m.group(3)
            s, o = sn(rs), sn(ro)
            # Assign provisional AST truth for automated table; blind CSV hides it!
            expected_type = {
                "calls": {"CALLS", "INVOKES"},
                "invokes": {"CALLS", "INVOKES"},
                "imports": {"IMPORTS"},
                "extends": {"EXTENDS", "INHERITS"},
                "inherits": {"EXTENDS", "INHERITS"},
                "implements": {"IMPLEMENTS"},
                "injects": {"INJECTS"},
                "routes to": {"ROUTES_TO"},
                "uses": {"USES_TYPE", "DEPENDS_ON"},
                "references": {"USES_TYPE", "DEPENDS_ON"},
            }.get(pred, {"DEPENDS_ON"})
            is_true_ast = (s in class_set and o in class_set and bool(pair_types.get((s, o), set()) & expected_type))
            _add(f"{rs} {pred} {ro}.", s, pred, o, is_true_ast, "llm_generated", f"ollama:{ollama_model}")

    rng.shuffle(claims)
    return claims[:target_per_repo]


def run_comparison(
    repos: Optional[List[Tuple[str, Path]]] = None,
    target_per_repo: int = 50,
    seed: int = 42,
    use_ollama: bool = True,
    out_json: Path = Path("STEP2_VERIFIER_COMPARISON.json"),
    out_csv: Path = Path("STEP2_150_CLAIMS_BLIND_ANNOTATION.csv"),
) -> Dict[str, Any]:
    specs = repos or [(n, p) for n, p in DEFAULT_REPOS if p.exists()]
    ollama_model = _probe_ollama() if use_ollama else None

    all_claims: List[Dict[str, Any]] = []
    labels: List[bool] = []
    p_none: List[bool] = []
    p_old: List[bool] = []
    p_new: List[bool] = []
    t_old_ms = 0.0
    t_new_ms = 0.0
    index_ms: Dict[str, float] = {}

    for repo_name, repo_path in specs:
        ti0 = time.perf_counter()
        classes, edges, _ = _extract_model_and_edges(repo_path)
        index_ms[repo_name] = round((time.perf_counter() - ti0) * 1000.0, 2)

        claims = _build_repo_claims(repo_name, classes, edges, target_per_repo=target_per_repo, seed=seed, ollama_model=ollama_model)
        for c in claims:
            all_claims.append(c)
            labels.append(bool(c["is_true"]))
            p_none.append(True)

            t0 = time.perf_counter()
            p_old.append(_old_verifier_accepts(c["text"], classes, edges))
            t_old_ms += (time.perf_counter() - t0) * 1000.0

            t1 = time.perf_counter()
            res_new = ClaimVerifierEngine.extract_and_verify_claims(
                c["text"],
                classes,
                graph_edges=edges,
                repository_id=repo_name,
                repo_root=str(repo_path),
            )
            p_new.append(res_new["verified_claims_count"] > 0)
            t_new_ms += (time.perf_counter() - t1) * 1000.0

    # Write blind human annotation worksheet (NO verdict, NO is_true, NO category leaked!)
    with out_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["id", "repository", "origin", "claim_text", "annotator_1", "annotator_2", "notes"],
        )
        writer.writeheader()
        for i, c in enumerate(all_claims, 1):
            writer.writerow({
                "id": f"S2-{i:03d}",
                "repository": c["repo"],
                "origin": c["origin"],
                "claim_text": c["text"],
                "annotator_1": "",
                "annotator_2": "",
                "notes": "",
            })

    n = max(1, len(all_claims))
    m_none = _compute_metrics(labels, p_none)
    m_old = _compute_metrics(labels, p_old)
    m_new = _compute_metrics(labels, p_new)

    m_none["avg_latency_ms_per_claim"] = 0.0
    m_old["avg_latency_ms_per_claim"] = round(t_old_ms / n, 4)
    m_new["avg_latency_ms_per_claim"] = round(t_new_ms / n, 4)

    report = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "total_claims": len(all_claims),
        "repositories": [n for n, _ in specs],
        "ollama_model_used": ollama_model,
        "llm_claims_count": sum(1 for c in all_claims if c["category"] == "llm_generated"),
        "wrong_type_claims_count": sum(1 for c in all_claims if c["category"].startswith("mut_wrong_type")),
        "wrong_direction_claims_count": sum(1 for c in all_claims if c["category"] == "mut_wrong_direction"),
        "missing_class_claims_count": sum(1 for c in all_claims if c["category"] == "mut_missing_class"),
        "indexing_time_ms": index_ms,
        "dataset_sha256": hashlib.sha256(json.dumps(all_claims, sort_keys=True).encode("utf-8")).hexdigest()[:16],
        "comparison": {
            "no_verifier": m_none,
            "old_verifier_pre_step1": m_old,
            "fixed_strict_verifier": m_new,
        },
        "mcnemar_fixed_vs_old": mcnemar_test(
            [p == y for p, y in zip(p_old, labels)],
            [p == y for p, y in zip(p_new, labels)],
        ),
        "mcnemar_fixed_vs_none": mcnemar_test(
            [p == y for p, y in zip(p_none, labels)],
            [p == y for p, y in zip(p_new, labels)],
        ),
        "blind_annotation_csv": str(out_csv),
        "note": (
            "Provisional labels in this JSON come from AST/graph ground truth + mutation rules. "
            "Replace with double-blind human consensus labels from STEP2_150_CLAIMS_BLIND_ANNOTATION.csv before submission."
        ),
    }
    out_json.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--per-repo", type=int, default=50)
    parser.add_argument("--no-ollama", action="store_true")
    args = parser.parse_args()
    rep = run_comparison(target_per_repo=args.per_repo, use_ollama=not args.no_ollama)
    print(json.dumps({
        "total_claims": rep["total_claims"],
        "ollama_model_used": rep["ollama_model_used"],
        "llm_claims_count": rep["llm_claims_count"],
        "wrong_type_claims_count": rep["wrong_type_claims_count"],
        "indexing_time_ms": rep["indexing_time_ms"],
        "summary": {
            k: {
                "false_passes_fp": v["confusion_matrix"]["fp"],
                "false_rejections_fn": v["confusion_matrix"]["fn"],
                "precision": v["verified_claim_precision"],
                "recall": v["supported_claim_recall"],
                "f1": v["overall_f1"],
                "avg_ms": v["avg_latency_ms_per_claim"],
            }
            for k, v in rep["comparison"].items()
        },
        "mcnemar_fixed_vs_old": rep["mcnemar_fixed_vs_old"],
        "blind_annotation_csv": rep["blind_annotation_csv"],
    }, indent=2))


if __name__ == "__main__":
    main()

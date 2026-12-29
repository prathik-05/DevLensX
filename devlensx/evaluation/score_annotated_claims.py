"""Score a human-labeled blind claim sheet against the old verifier and frozen verifier-v1.

Reads a completed CSV containing `repo`, `claim_text`, `annotator_1`, `annotator_2`
(labels: `1` = true, `0` = false, `x` = no checkable claim; optional `adjudicated`
column overrides disagreements when present).

Usage:
  python -m devlensx.evaluation.score_annotated_claims evaluation_frozen/blind_annotation_sheet.csv
  python -m devlensx.evaluation.score_annotated_claims <csv> --output evaluation_frozen/results.json --strip-backticks
"""

from __future__ import annotations

import argparse
import csv
import json
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from devlensx.critic.claim_verifier import ClaimVerifierEngine
from devlensx.evaluation.compare_verifiers import _CLAIM_RE, _old_verifier_accepts
from devlensx.evaluation.experiment_runner import _compute_metrics, _extract_model_and_edges, mcnemar_test

DEFAULT_REPO_MAP = {
    "E-commerce-project-springBoot": Path("eval_repos/E-commerce-project-springBoot"),
    "ky": Path("eval_repos/ky"),
    "click": Path("eval_repos/click"),
}


def multirater_kappa(labels_a: List[str], labels_b: List[str]) -> Dict[str, Any]:
    """Cohen's kappa for arbitrary categorical labels ('0', '1', 'x')."""
    if not labels_a or len(labels_a) != len(labels_b):
        return {"status": "NO_LABELED_PAIRS", "labeled_pairs": 0}
    n = len(labels_a)
    po = sum(1 for a, b in zip(labels_a, labels_b) if a == b) / n
    cats = sorted(set(labels_a) | set(labels_b))
    pe = sum((labels_a.count(c) / n) * (labels_b.count(c) / n) for c in cats)
    if abs(1.0 - pe) < 1e-12:
        kappa = 1.0 if abs(po - 1.0) < 1e-12 else 0.0
    else:
        kappa = (po - pe) / (1.0 - pe)
    return {
        "status": "OK",
        "labeled_pairs": n,
        "observed_agreement": round(po, 4),
        "expected_agreement": round(pe, 4),
        "cohens_kappa": round(kappa, 4),
    }


def _resolve_gold_label(row: Dict[str, str]) -> Optional[str]:
    adj = (row.get("adjudicated") or "").strip().lower()
    if adj in ("0", "1", "x"):
        return adj
    a1 = (row.get("annotator_1") or "").strip().lower()
    a2 = (row.get("annotator_2") or "").strip().lower()
    if a1 in ("0", "1", "x") and a1 == a2:
        return a1
    return None


def _compute_verifier_block(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not items:
        return {"status": "NO_CHECKABLE_LABELED_ROWS", "total_claims": 0}
    labels = [r["gold"] == "1" for r in items]
    old_preds = [r["old_pred"] for r in items]
    new_preds = [r["new_pred"] for r in items]
    old_ms = [r["old_ms"] for r in items]
    new_ms = [r["new_ms"] for r in items]

    old_m = _compute_metrics(labels, old_preds)
    new_m = _compute_metrics(labels, new_preds)
    old_correct = [y == p for y, p in zip(labels, old_preds)]
    new_correct = [y == p for y, p in zip(labels, new_preds)]
    return {
        "status": "OK",
        "total_claims": len(items),
        "old_verifier": {
            **old_m,
            "false_passes_fp": old_m["confusion_matrix"]["fp"],
            "false_rejections_fn": old_m["confusion_matrix"]["fn"],
            "mean_latency_ms": round(sum(old_ms) / len(old_ms), 4),
        },
        "verifier_v1": {
            **new_m,
            "false_passes_fp": new_m["confusion_matrix"]["fp"],
            "false_rejections_fn": new_m["confusion_matrix"]["fn"],
            "mean_latency_ms": round(sum(new_ms) / len(new_ms), 4),
        },
        "mcnemar_old_vs_v1": mcnemar_test(old_correct, new_correct),
    }


def _score_bucket(
    rows: List[Dict[str, Any]],
    strip_backticks: bool = False,
) -> Dict[str, Any]:
    total = len(rows)
    gold_counts = {"1": 0, "0": 0, "x": 0, "unresolved": 0}
    checkable_items: List[Dict[str, Any]] = []
    matched_checkable_items: List[Dict[str, Any]] = []
    pattern_matched = 0

    for r in rows:
        gold = r["gold"]
        if gold is None:
            gold_counts["unresolved"] += 1
            continue
        gold_counts[gold] += 1
        text = r["text"].replace("`", "") if strip_backticks else r["text"]
        matched = bool(_CLAIM_RE.search(text))
        if matched:
            pattern_matched += 1
        if gold not in ("0", "1"):
            continue
        checkable_items.append(r)
        if matched:
            matched_checkable_items.append(r)

    n_resolved = gold_counts["1"] + gold_counts["0"] + gold_counts["x"]
    result: Dict[str, Any] = {
        "total_rows": total,
        "resolved_rows": n_resolved,
        "gold_counts": gold_counts,
        "uncheckable_x_share": round(gold_counts["x"] / n_resolved, 4) if n_resolved else None,
        "pattern_matched_rows": pattern_matched,
        "pattern_match_share": round(pattern_matched / n_resolved, 4) if n_resolved else None,
        **_compute_verifier_block(checkable_items),
        "pattern_matched_only": _compute_verifier_block(matched_checkable_items),
    }
    return result


def score_csv(
    csv_path: Path,
    repo_map: Optional[Dict[str, Path]] = None,
    repo_cache: Optional[Dict[str, Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Optional[str]]]] = None,
    strip_backticks: bool = False,
) -> Dict[str, Any]:
    """Score a labeled blind sheet against old verifier and frozen verifier-v1."""
    repos = repo_map or DEFAULT_REPO_MAP
    cache = repo_cache if repo_cache is not None else {}

    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        raw_rows = list(csv.DictReader(f))

    a1_all, a2_all = [], []
    a1_bin, a2_bin = [], []
    for row in raw_rows:
        a1 = (row.get("annotator_1") or "").strip().lower()
        a2 = (row.get("annotator_2") or "").strip().lower()
        if a1 in ("0", "1", "x") and a2 in ("0", "1", "x"):
            a1_all.append(a1)
            a2_all.append(a2)
            if a1 in ("0", "1") and a2 in ("0", "1"):
                a1_bin.append(a1)
                a2_bin.append(a2)

    scored_rows: List[Dict[str, Any]] = []
    by_repo: Dict[str, List[Dict[str, Any]]] = defaultdict(list)

    for row in raw_rows:
        repo = (row.get("repo") or row.get("repository") or "").strip()
        text = row.get("claim_text") or ""
        gold = _resolve_gold_label(row)
        eval_text = text.replace("`", "") if strip_backticks else text

        if repo not in cache:
            rpath = repos.get(repo)
            if rpath is None or not rpath.exists():
                raise FileNotFoundError(f"Repository path not found for '{repo}': {rpath}")
            classes, edges, _ = _extract_model_and_edges(rpath)
            cache[repo] = (classes, edges, str(rpath))
        classes, edges, repo_root = cache[repo]

        t0 = time.perf_counter()
        old_pred = _old_verifier_accepts(eval_text, classes, edges)
        old_ms = (time.perf_counter() - t0) * 1000.0

        t1 = time.perf_counter()
        res = ClaimVerifierEngine.extract_and_verify_claims(
            eval_text,
            classes,
            graph_edges=edges,
            repository_id=repo,
            repo_root=repo_root,
        )
        new_ms = (time.perf_counter() - t1) * 1000.0
        new_pred = res.get("verified_claims_count", 0) > 0 and res.get("unsupported_claims_count", 0) == 0

        rec = {
            "claim_id": row.get("claim_id", ""),
            "repo": repo,
            "text": text,
            "gold": gold,
            "old_pred": old_pred,
            "new_pred": new_pred,
            "old_ms": old_ms,
            "new_ms": new_ms,
        }
        scored_rows.append(rec)
        by_repo[repo].append(rec)

    return {
        "input_csv": str(csv_path),
        "strip_backticks": strip_backticks,
        "inter_annotator_kappa_3class": multirater_kappa(a1_all, a2_all),
        "inter_annotator_kappa_binary": multirater_kappa(a1_bin, a2_bin),
        "pooled": _score_bucket(scored_rows, strip_backticks=strip_backticks),
        "per_repo": {repo: _score_bucket(items, strip_backticks=strip_backticks) for repo, items in sorted(by_repo.items())},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Score a completed human-labeled claim CSV against old vs verifier-v1.")
    parser.add_argument("csv_file", help="Path to completed blind annotation CSV.")
    parser.add_argument("--output", default="", help="Optional JSON output path.")
    parser.add_argument("--strip-backticks", action="store_true", help="Diagnostic: strip markdown backticks before matching.")
    args = parser.parse_args()

    report = score_csv(Path(args.csv_file), strip_backticks=args.strip_backticks)
    text = json.dumps(report, indent=2)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()

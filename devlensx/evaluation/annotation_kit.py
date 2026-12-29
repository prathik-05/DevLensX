"""
Human Double-Annotation Kit & Cohen's Kappa Calculator for DevLensX.

Generates a CSV worksheet of real + mutation-injected claims (unlabeled for blind
annotation) so 2 independent human annotators can label each claim:
  1 = SUPPORTED/TRUE (grounded in repository source)
  0 = UNSUPPORTED/FALSE (hallucinated, inverted, or absent)

Usage:
  Export worksheet:  python -m devlensx.evaluation.annotation_kit export
  Compute Cohen's k: python -m devlensx.evaluation.annotation_kit kappa HUMAN_ANNOTATION_SHEET.csv
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import List, Tuple

from devlensx.evaluation.experiment_runner import (
    _extract_model_and_edges,
    build_benchmark_claims,
)


def cohens_kappa(labels_a: List[int], labels_b: List[int]) -> Tuple[float, float, float]:
    """Computes (kappa, observed_agreement, expected_agreement) for binary labels."""
    if len(labels_a) != len(labels_b) or not labels_a:
        raise ValueError("Annotator lists must be non-empty and equal length.")
    n = len(labels_a)
    po = sum(1 for a, b in zip(labels_a, labels_b) if a == b) / n
    p_a1 = sum(1 for a in labels_a if a == 1) / n
    p_b1 = sum(1 for b in labels_b if b == 1) / n
    pe = (p_a1 * p_b1) + ((1.0 - p_a1) * (1.0 - p_b1))
    if abs(1.0 - pe) < 1e-12:
        return (1.0 if abs(po - 1.0) < 1e-12 else 0.0), round(po, 4), round(pe, 4)
    return round((po - pe) / (1.0 - pe), 4), round(po, 4), round(pe, 4)


def export_worksheet(output_csv: Path, max_per_bucket: int = 15, seed: int = 42) -> int:
    repos = [
        ("spring-petclinic", Path("eval_repos/spring-petclinic")),
        ("sp-portfolio", Path("eval_repos/sp-portfolio")),
        ("battleship-python", Path("eval_repos/battleship-python")),
    ]
    rows = []
    idx = 1
    for name, path in repos:
        if not path.exists():
            continue
        classes, edges, _ = _extract_model_and_edges(path)
        for c in build_benchmark_claims(name, classes, edges, max_per_bucket=max_per_bucket, seed=seed):
            rows.append({
                "id": f"CLM-{idx:03d}",
                "repository": name,
                "claim_text": c["text"],
                "subject": c["subject"],
                "predicate": c["predicate"],
                "object": c["object"],
                "annotator_1": "",
                "annotator_2": "",
                "notes": "",
            })
            idx += 1

    with output_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["id", "repository", "claim_text", "subject", "predicate", "object", "annotator_1", "annotator_2", "notes"],
        )
        writer.writeheader()
        writer.writerows(rows)
    return len(rows)


def compute_kappa_from_csv(csv_path: Path) -> dict:
    a_vals: List[int] = []
    b_vals: List[int] = []
    with csv_path.open("r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            a_raw = (row.get("annotator_1") or "").strip()
            b_raw = (row.get("annotator_2") or "").strip()
            if a_raw in ("0", "1") and b_raw in ("0", "1"):
                a_vals.append(int(a_raw))
                b_vals.append(int(b_raw))
    if not a_vals:
        return {"status": "NO_LABELED_PAIRS", "labeled_pairs": 0}
    kappa, po, pe = cohens_kappa(a_vals, b_vals)
    return {
        "status": "OK",
        "labeled_pairs": len(a_vals),
        "observed_agreement": po,
        "expected_agreement": pe,
        "cohens_kappa": kappa,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_exp = sub.add_parser("export")
    p_exp.add_argument("--output", default="HUMAN_ANNOTATION_SHEET.csv")
    p_exp.add_argument("--max-per-bucket", type=int, default=15)
    p_kap = sub.add_parser("kappa")
    p_kap.add_argument("csv_file")
    args = parser.parse_args()

    if args.cmd == "export":
        n = export_worksheet(Path(args.output), max_per_bucket=args.max_per_bucket)
        print(json.dumps({"exported_claims": n, "output": args.output}))
    else:
        print(json.dumps(compute_kappa_from_csv(Path(args.csv_file)), indent=2))


if __name__ == "__main__":
    main()

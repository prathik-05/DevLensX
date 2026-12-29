import csv

from devlensx.evaluation.score_annotated_claims import multirater_kappa, score_csv


def test_score_annotated_claims_handles_1_0_x_and_per_repo(tmp_path):
    csv_path = tmp_path / "sheet.csv"
    rows = [
        {
            "claim_id": "T-1",
            "repo": "demo",
            "commit_sha": "abc",
            "source_file_shown": "A.java",
            "claim_text": "OwnerController calls OwnerService.",
            "annotator_1": "1",
            "annotator_2": "1",
            "notes": "",
        },
        {
            "claim_id": "T-2",
            "repo": "demo",
            "commit_sha": "abc",
            "source_file_shown": "A.java",
            "claim_text": "OwnerController extends OwnerRepository.",
            "annotator_1": "0",
            "annotator_2": "0",
            "notes": "",
        },
        {
            "claim_id": "T-3",
            "repo": "demo",
            "commit_sha": "abc",
            "source_file_shown": "A.java",
            "claim_text": "This code is nicely structured.",
            "annotator_1": "x",
            "annotator_2": "x",
            "notes": "",
        },
        {
            "claim_id": "T-4",
            "repo": "demo",
            "commit_sha": "abc",
            "source_file_shown": "A.java",
            "claim_text": "`OwnerController` calls `OwnerService`.",
            "annotator_1": "1",
            "annotator_2": "0",
            "adjudicated": "1",
            "notes": "",
        },
    ]
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[3].keys()))
        w.writeheader()
        w.writerows(rows)

    classes = [
        {"name": "OwnerController", "kind": "class", "file": "A.java", "repository_id": "demo"},
        {"name": "OwnerService", "kind": "class", "file": "B.java", "repository_id": "demo"},
        {"name": "OwnerRepository", "kind": "class", "file": "C.java", "repository_id": "demo"},
    ]
    edges = [
        {"source": "OwnerController", "target": "OwnerService", "type": "CALLS"},
        {"source": "OwnerController", "target": "OwnerRepository", "type": "IMPORTS"},
    ]
    cache = {"demo": (classes, edges, str(tmp_path))}

    raw_report = score_csv(csv_path, repo_cache=cache, strip_backticks=False)
    assert raw_report["inter_annotator_kappa_3class"]["labeled_pairs"] == 4
    assert raw_report["pooled"]["gold_counts"] == {"1": 2, "0": 1, "x": 1, "unresolved": 0}
    assert raw_report["pooled"]["uncheckable_x_share"] == 0.25
    # Old verifier accepts the wrong-type IMPORTS edge as EXTENDS; verifier-v1 rejects it.
    assert raw_report["pooled"]["old_verifier"]["false_passes_fp"] == 1
    assert raw_report["pooled"]["verifier_v1"]["false_passes_fp"] == 0
    assert raw_report["pooled"]["verifier_v1"]["false_rejections_fn"] == 1  # backticked T-4 missed verbatim
    assert "demo" in raw_report["per_repo"]

    # Pattern-matched-only view excludes the backticked T-4 row when strip_backticks=False
    pm_raw = raw_report["pooled"]["pattern_matched_only"]
    assert pm_raw["status"] == "OK"
    assert pm_raw["total_claims"] == 2  # T-1 and T-2 only
    assert pm_raw["old_verifier"]["false_passes_fp"] == 1
    assert pm_raw["verifier_v1"]["false_passes_fp"] == 0
    assert pm_raw["verifier_v1"]["false_rejections_fn"] == 0
    assert "mcnemar_old_vs_v1" in pm_raw
    assert raw_report["per_repo"]["demo"]["pattern_matched_only"]["total_claims"] == 2

    stripped_report = score_csv(csv_path, repo_cache=cache, strip_backticks=True)
    assert stripped_report["pooled"]["verifier_v1"]["false_rejections_fn"] == 0
    assert stripped_report["pooled"]["pattern_matched_only"]["total_claims"] == 3


def test_multirater_kappa_handles_empty_and_perfect():
    assert multirater_kappa([], [])["status"] == "NO_LABELED_PAIRS"
    assert multirater_kappa(["1", "0", "x"], ["1", "0", "x"])["cohens_kappa"] == 1.0

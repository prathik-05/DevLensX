"""
Strict adversarial regression tests for ClaimVerifierEngine (Step 1 fix).

Verifies:
  1. Relationship-type strictness (an IMPORTS edge must NOT verify calls/extends/implements/etc.)
  2. Edge direction strictness (reverse A<-B must NOT verify A->B)
  3. Snapshot binding (conflicting repository_id / analysis_run_id fails closed)
  4. Content-hash freshness (tampered/modified file fails closed; matching SHA-256 passes)
  5. Zero fabricated line numbers or filenames (never defaults line_start to 1 or file to <name>.java)
  6. Missing classes fail closed
  7. True claims of every supported relation type still pass
"""

import hashlib
import pytest

from devlensx.critic.claim_verifier import ClaimVerifierEngine, ClaimVerdict


def _base_classes():
    return [
        {"name": "OwnerController", "file": "src/OwnerController.java", "line_start": 10, "line_end": 40},
        {"name": "OwnerRepository", "file": "src/OwnerRepository.java", "line_start": 5, "line_end": 25},
        {"name": "BaseController", "file": "src/BaseController.java", "line_start": 1, "line_end": 20},
        {"name": "CrudRepo", "file": "src/CrudRepo.java", "line_start": 1, "line_end": 15},
    ]


@pytest.mark.parametrize(
    "claim",
    [
        "OwnerController calls OwnerRepository.",
        "OwnerController invokes OwnerRepository.",
        "OwnerController extends OwnerRepository.",
        "OwnerController inherits OwnerRepository.",
        "OwnerController implements OwnerRepository.",
        "OwnerController injects OwnerRepository.",
        "OwnerController depends on OwnerRepository.",
        "OwnerController uses OwnerRepository.",
        "OwnerController references OwnerRepository.",
        "OwnerController routes to OwnerRepository.",
    ],
)
def test_imports_edge_never_verifies_other_relations(claim):
    edges = [{"source": "OwnerController", "target": "OwnerRepository", "type": "IMPORTS"}]
    res = ClaimVerifierEngine.extract_and_verify_claims(claim, _base_classes(), graph_edges=edges)
    assert res["verified_claims_count"] == 0, f"False positive verified for: {claim}"
    assert res["unsupported_claims_count"] == 1


def test_imports_edge_verifies_imports_only_in_correct_direction():
    edges = [{"source": "OwnerController", "target": "OwnerRepository", "type": "IMPORTS"}]
    ok = ClaimVerifierEngine.extract_and_verify_claims(
        "OwnerController imports OwnerRepository.", _base_classes(), graph_edges=edges
    )
    assert ok["verified_claims_count"] == 1
    assert ok["verified_claims"][0]["verdict"] == ClaimVerdict.VERIFIED.value

    rev = ClaimVerifierEngine.extract_and_verify_claims(
        "OwnerRepository imports OwnerController.", _base_classes(), graph_edges=edges
    )
    assert rev["verified_claims_count"] == 0


def test_extends_and_implements_are_not_interchangeable():
    ext_only = [{"source": "OwnerController", "target": "BaseController", "type": "EXTENDS"}]
    assert ClaimVerifierEngine.extract_and_verify_claims(
        "OwnerController extends BaseController.", _base_classes(), graph_edges=ext_only
    )["verified_claims_count"] == 1
    assert ClaimVerifierEngine.extract_and_verify_claims(
        "OwnerController implements BaseController.", _base_classes(), graph_edges=ext_only
    )["verified_claims_count"] == 0

    impl_only = [{"source": "OwnerRepository", "target": "CrudRepo", "type": "IMPLEMENTS"}]
    assert ClaimVerifierEngine.extract_and_verify_claims(
        "OwnerRepository implements CrudRepo.", _base_classes(), graph_edges=impl_only
    )["verified_claims_count"] == 1
    assert ClaimVerifierEngine.extract_and_verify_claims(
        "OwnerRepository extends CrudRepo.", _base_classes(), graph_edges=impl_only
    )["verified_claims_count"] == 0


def test_reverse_direction_calls_and_missing_class_rejected():
    edges = [{"source": "OwnerController", "target": "OwnerRepository", "type": "CALLS"}]
    assert ClaimVerifierEngine.extract_and_verify_claims(
        "OwnerRepository calls OwnerController.", _base_classes(), graph_edges=edges
    )["verified_claims_count"] == 0
    assert ClaimVerifierEngine.extract_and_verify_claims(
        "OwnerController calls GhostService.", _base_classes(), graph_edges=edges
    )["verified_claims_count"] == 0


def test_snapshot_mismatch_fails_closed():
    classes = [
        {"name": "A", "file": "a.py", "line_start": 2, "line_end": 5, "repository_id": "repo1", "analysis_run_id": "run1"},
        {"name": "B", "file": "b.py", "line_start": 3, "line_end": 7, "repository_id": "repo1", "analysis_run_id": "run1"},
    ]
    edge_wrong_run = [{"source": "A", "target": "B", "type": "CALLS", "repository_id": "repo1", "analysis_run_id": "old_run"}]
    assert ClaimVerifierEngine.extract_and_verify_claims(
        "A calls B.", classes, graph_edges=edge_wrong_run, repository_id="repo1", analysis_run_id="run1"
    )["verified_claims_count"] == 0

    edge_right_run = [{"source": "A", "target": "B", "type": "CALLS", "repository_id": "repo1", "analysis_run_id": "run1"}]
    assert ClaimVerifierEngine.extract_and_verify_claims(
        "A calls B.", classes, graph_edges=edge_right_run, repository_id="repo1", analysis_run_id="run1"
    )["verified_claims_count"] == 1


def test_content_hash_verified_and_stale_file_rejected(tmp_path):
    src = tmp_path / "a.py"
    original = b"def run(): return B()\n"
    src.write_bytes(original)
    good_hash = hashlib.sha256(original).hexdigest()

    classes = [
        {"name": "A", "file": "a.py", "line_start": 1, "line_end": 1, "content_hash": good_hash},
        {"name": "B", "file": "b.py", "line_start": 1, "line_end": 1},
    ]
    edges = [{"source": "A", "target": "B", "type": "CALLS", "content_hash": good_hash}]

    ok = ClaimVerifierEngine.extract_and_verify_claims(
        "A calls B.", classes, graph_edges=edges, repo_root=str(tmp_path)
    )
    assert ok["verified_claims_count"] == 1
    assert ok["verified_claims"][0]["source_hash"] == good_hash

    # Modify file on disk -> MUST fail closed
    src.write_bytes(b"def run(): return None\n")
    stale = ClaimVerifierEngine.extract_and_verify_claims(
        "A calls B.", classes, graph_edges=edges, repo_root=str(tmp_path)
    )
    assert stale["verified_claims_count"] == 0
    assert "SHA-256 mismatch" in stale["unsupported_claims"][0]["reason"]


def test_never_invents_line_numbers_or_filenames():
    classes = [
        {"name": "Alpha"},  # no file, no line_start
        {"name": "Beta"},
    ]
    edges = [{"source": "Alpha", "target": "Beta", "type": "CALLS"}]

    res = ClaimVerifierEngine.extract_and_verify_claims("Alpha calls Beta.", classes, graph_edges=edges)
    vc = res["verified_claims"][0]
    assert vc["file_path"] is None
    assert vc["line_start"] is None
    assert vc["line_end"] is None
    assert vc["line_reference"] is None

    strict = ClaimVerifierEngine.extract_and_verify_claims(
        "Alpha calls Beta.", classes, graph_edges=edges, require_line_ref=True
    )
    assert strict["verified_claims_count"] == 0


def test_all_true_relation_types_pass():
    classes = _base_classes()
    edges = [
        {"source": "OwnerController", "target": "OwnerRepository", "type": "CALLS"},
        {"source": "OwnerController", "target": "OwnerRepository", "type": "IMPORTS"},
        {"source": "OwnerController", "target": "OwnerRepository", "type": "DEPENDS_ON"},
        {"source": "OwnerController", "target": "OwnerRepository", "type": "INJECTS"},
        {"source": "OwnerController", "target": "OwnerRepository", "type": "ROUTES_TO"},
        {"source": "OwnerController", "target": "BaseController", "type": "EXTENDS"},
        {"source": "OwnerRepository", "target": "CrudRepo", "type": "IMPLEMENTS"},
    ]
    for stmt in (
        "OwnerController calls OwnerRepository.",
        "OwnerController imports OwnerRepository.",
        "OwnerController depends on OwnerRepository.",
        "OwnerController injects OwnerRepository.",
        "OwnerController routes to OwnerRepository.",
        "OwnerController extends BaseController.",
        "OwnerRepository implements CrudRepo.",
    ):
        res = ClaimVerifierEngine.extract_and_verify_claims(stmt, classes, graph_edges=edges)
        assert res["verified_claims_count"] == 1, f"True claim wrongly rejected: {stmt}"


def test_calls_conflated_in_injected_dependencies_never_verifies_injects():
    # Mirrors real TS POST -> sanitize case: CALLS leaked into legacy injected_dependencies,
    # while di_injections and graph INJECTS edges remain empty.
    classes = [
        {
            "name": "POST",
            "file": "src/app/api/contact/route.ts",
            "line_start": 79,
            "line_end": 149,
            "injected_dependencies": ["ts_sanitize_128"],
            "di_injections": [],
        },
        {"name": "sanitize", "file": "src/app/api/contact/route.ts", "line_start": 10, "line_end": 25},
    ]
    call_edge = [{"source": "POST", "target": "sanitize", "type": "CALLS"}]
    assert ClaimVerifierEngine.extract_and_verify_claims(
        "POST injects sanitize.", classes, graph_edges=call_edge
    )["verified_claims_count"] == 0

    inj_edge = [{"source": "POST", "target": "sanitize", "type": "INJECTS"}]
    assert ClaimVerifierEngine.extract_and_verify_claims(
        "POST injects sanitize.", classes, graph_edges=inj_edge
    )["verified_claims_count"] == 1

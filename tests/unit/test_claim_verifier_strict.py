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


# ---------------------------------------------------------------------------
# End-to-end tests for items 1-5 through the EXACT functions the app calls
# ---------------------------------------------------------------------------

def test_item1_indirect_calls_off_by_default_and_labeled_when_enabled():
    classes = [
        {"name": "A", "file": "a.py", "line_start": 1, "line_end": 5},
        {"name": "B", "file": "b.py", "line_start": 1, "line_end": 5},
        {"name": "C", "file": "c.py", "line_start": 1, "line_end": 5},
        {"name": "D", "file": "d.py", "line_start": 1, "line_end": 5},
    ]
    edges = [
        {"source": "A", "target": "B", "type": "CALLS"},
        {"source": "B", "target": "C", "type": "CALLS"},
        {"source": "C", "target": "D", "type": "CALLS"},
    ]
    # Default: A -> B -> C -> D must NOT verify "A calls D"
    default_res = ClaimVerifierEngine.extract_and_verify_claims("A calls D.", classes, graph_edges=edges)
    assert default_res["verified_claims_count"] == 0

    # Explicit opt-in: labeled clearly as indirect path (not direct CALLS)
    opt_in = ClaimVerifierEngine.extract_and_verify_claims(
        "A calls D.", classes, graph_edges=edges, allow_transitive=True
    )
    assert opt_in["verified_claims_count"] == 1
    vc = opt_in["verified_claims"][0]
    assert vc["claim_type"] == "indirect_invocation"
    assert "Indirect call path" in vc["evidence"]


def test_item2_parser_records_sha256_and_wiki_passes_snapshot_and_repo_root(tmp_path):
    from devlensx.parser import parse_repo
    from devlensx.wiki import _lightweight_critic_check

    java_file = tmp_path / "OrderController.java"
    original = b"public class OrderController { public void go() {} }\n"
    java_file.write_bytes(original)
    expected_hash = hashlib.sha256(original).hexdigest()

    model = parse_repo(str(tmp_path))
    assert model["repo_path"] == str(tmp_path.resolve())
    oc = next(c for c in model["classes"] if c["name"] == "OrderController")
    assert oc["content_hash"] == expected_hash
    assert oc["source_hash"] == expected_hash

    # Mutate file on disk and confirm wiki path forwards snapshot/repo_root to verifier
    java_file.write_bytes(b"public class OrderController { /* modified */ }\n")
    model["analysis_run_id"] = "run_test_1"
    from unittest.mock import patch
    captured = {}
    orig_fn = ClaimVerifierEngine.extract_and_verify_claims

    def _spy(*args, **kwargs):
        captured.update(kwargs)
        return orig_fn(*args, **kwargs)

    with patch.object(ClaimVerifierEngine, "extract_and_verify_claims", side_effect=_spy):
        _lightweight_critic_check(
            "OrderController",
            oc["file"],
            None,
            model,
            claim_text="OrderController calls Redis.",
        )
    assert captured.get("repository_id") == model["repo"]
    assert captured.get("analysis_run_id") == "run_test_1"
    assert captured.get("repo_root") == model["repo_path"]


def test_item3_codereview_rejects_mixed_finding_and_never_invents_line_1(tmp_path):
    from devlensx.codereview import verify_candidates, VERDICT_SUGGESTION, VERDICT_VERIFIED

    src = tmp_path / "OwnerController.java"
    raw = b"public class OwnerController {}\n"
    src.write_bytes(raw)
    good_hash = hashlib.sha256(raw).hexdigest()

    classes = [
        {"name": "OwnerController", "file": "OwnerController.java", "content_hash": good_hash},
        {"name": "OwnerRepository", "file": "OwnerRepository.java"},
    ]
    edges = [{"source": "OwnerController", "target": "OwnerRepository", "type": "CALLS"}]
    snap = {"repository_id": "r1", "analysis_run_id": "run1", "repo_path": str(tmp_path)}

    # Mixed finding (1 verified + 1 unsupported) MUST NOT be marked VERIFIED
    mixed = verify_candidates(
        [{"title": "Mixed", "description": "OwnerController calls OwnerRepository. OwnerController calls GhostService."}],
        classes,
        graph_edges=edges,
        snapshot=snap,
    )
    assert mixed[0]["verdict"] == VERDICT_SUGGESTION
    assert mixed[0]["evidence_refs"] == []

    # Pure verified finding without line_start MUST NOT invent line 1
    pure = verify_candidates(
        [{"title": "Call", "description": "OwnerController calls OwnerRepository."}],
        classes,
        graph_edges=edges,
        snapshot=snap,
    )
    assert pure[0]["verdict"] == VERDICT_VERIFIED
    assert pure[0]["evidence_refs"][0]["line_start"] is None
    assert pure[0]["evidence_refs"][0]["line_end"] is None
    assert pure[0]["evidence_refs"][0]["citation"] == "OwnerController.java"

    # Tampered file on disk MUST fail closed through codereview.verify_candidates
    src.write_bytes(b"public class OwnerController { /* changed */ }\n")
    stale = verify_candidates(
        [{"title": "Call", "description": "OwnerController calls OwnerRepository."}],
        classes,
        graph_edges=edges,
        snapshot=snap,
    )
    assert stale[0]["verdict"] != VERDICT_VERIFIED


def test_item4_java_injects_excludes_initialized_and_non_lombok_final_fields(tmp_path):
    from devlensx.parser import parse_repo

    (tmp_path / "PlainService.java").write_text(
        """
        public class PlainService {
            private static final Logger LOG = Logger.getLogger();
            private final List<String> cache = new ArrayList<>();
            private final LocalHelper helper = new LocalHelper();
            @Autowired
            private OrderRepo orderRepo;
        }
        """,
        encoding="utf-8",
    )
    (tmp_path / "LombokService.java").write_text(
        """
        @RequiredArgsConstructor
        public class LombokService {
            private final PaymentRepo paymentRepo;
            private final List<String> localItems = new ArrayList<>();
            private static final Config DEFAULT_CFG = new Config();
        }
        """,
        encoding="utf-8",
    )
    model = parse_repo(str(tmp_path))
    inj = {
        (ClaimVerifierEngine._short_name(e["source"]), ClaimVerifierEngine._short_name(e["target"]))
        for e in model["relationships"]
        if str(e.get("type", "")).upper() == "INJECTS"
    }
    assert ("PlainService", "OrderRepo") in inj
    assert ("PlainService", "Logger") not in inj
    assert ("PlainService", "List") not in inj
    assert ("PlainService", "LocalHelper") not in inj

    assert ("LombokService", "PaymentRepo") in inj
    assert ("LombokService", "List") not in inj
    assert ("LombokService", "Config") not in inj


def test_item5_compare_verifiers_uses_default_verifier_settings():
    import inspect
    from devlensx.evaluation import compare_verifiers
    src = inspect.getsource(compare_verifiers.run_comparison)
    assert "allow_transitive=" not in src


def test_real_codereview_snapshot_path_blocks_tampered_file(tmp_path):
    """End-to-end: analyze -> register snapshot -> tamper file -> _resolve_review_model + verify_candidates MUST NOT verify."""
    from devlensx.parser import parse_repo
    from devlensx.evidence.resolver import register_snapshot
    from devlensx.chat.orchestrator import store_model
    from devlensx.codereview import _resolve_review_model, verify_candidates, VERDICT_VERIFIED

    ctrl = tmp_path / "OwnerController.java"
    repo_f = tmp_path / "OwnerRepository.java"
    ctrl.write_text(
        "public class OwnerController { @Autowired private OwnerRepository repo; public void list() { repo.findAll(); } }\n",
        encoding="utf-8",
    )
    repo_f.write_text("public interface OwnerRepository { void findAll(); }\n", encoding="utf-8")

    model = parse_repo(str(tmp_path))
    run_id = "run_tamper_e2e_1"
    repo_id = model["repo"]
    register_snapshot(repo_id, run_id, str(tmp_path), None)
    store_model(run_id, model)

    loaded_model, snapshot = _resolve_review_model(run_id, repo_id, None)
    assert snapshot["repo_path"] == str(tmp_path)

    finding = [{"title": "DI", "description": "OwnerController injects OwnerRepository."}]
    before = verify_candidates(
        finding,
        loaded_model["classes"],
        graph_edges=loaded_model["relationships"],
        snapshot=snapshot,
    )
    assert before[0]["verdict"] == VERDICT_VERIFIED

    # Tamper source file on disk AFTER analysis
    ctrl.write_text("public class OwnerController { /* modified after analysis */ }\n", encoding="utf-8")
    after = verify_candidates(
        finding,
        loaded_model["classes"],
        graph_edges=loaded_model["relationships"],
        snapshot=snapshot,
    )
    assert after[0]["verdict"] != VERDICT_VERIFIED

    # Ensure ReviewEngine.review also sets repo_path on its snapshot dict
    import inspect
    from devlensx.review.review_engine import ReviewEngine
    assert '"repo_path": snap.repo_path' in inspect.getsource(ReviewEngine.review)

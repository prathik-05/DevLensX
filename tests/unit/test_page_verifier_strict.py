from types import SimpleNamespace

from devlensx.critic.claim_verifier import AtomicClaim, ClaimVerdict
from devlensx.documentation.models import DocumentationPage, DocumentationSection, PageStatus
from devlensx.documentation.page_verifier import PageVerifier

SNAP = SimpleNamespace(repository_id="r", analysis_run_id="run", commit_hash="abc")
CLASSES = [
    {"name": "OwnerController", "kind": "class", "stereotype": "Controller", "file": "A.java", "line_start": 1, "line_end": 9},
    {"name": "Owner", "kind": "class", "file": "B.java", "line_start": 1, "line_end": 9},
    {"name": "NoLines", "kind": "class", "file": "C.java"},
]
EDGES = [{"source": "java_OwnerController_1", "target": "Owner", "type": "DEPENDS_ON"}]


def _verdict(subject, predicate, obj):
    claim = AtomicClaim(subject=subject, predicate=predicate, object=obj,
                        claim_type="structural", verdict=ClaimVerdict.UNSUPPORTED)
    claims, _, _ = PageVerifier.verify_section_claims([claim], SNAP, CLASSES, EDGES)
    return claims[0].verdict


def test_exact_declaration_and_edge_are_verified():
    assert _verdict("OwnerController", "is", "Controller") == ClaimVerdict.VERIFIED
    assert _verdict("OwnerController", "depends on", "Owner") == ClaimVerdict.VERIFIED


def test_previous_loopholes_are_closed():
    for claim in [("Owner", "provides", "anything"), ("Owner", "is", "Service"),
                  ("Owner", "is", ""), ("Controller", "is", "Controller"),
                  ("OwnerController", "calls", "Owner"), ("Owner", "depends on", "OwnerController"),
                  ("NoLines", "is", "class"), ("theme", "is", "class")]:
        assert _verdict(*claim) != ClaimVerdict.VERIFIED, claim


def test_page_without_claims_is_not_verified():
    page = DocumentationPage(id="p", title="t", purpose="", repository_id="r", analysis_run_id="run",
                             commit_hash="abc", sections=[DocumentationSection(heading="h", content="text")])
    PageVerifier.verify_page(page, SNAP, CLASSES, EDGES)
    assert page.sections[0].verdict == "UNVERIFIED"
    assert page.status == PageStatus.INSUFFICIENT_EVIDENCE


def test_planned_page_uses_only_its_own_evidence_scope(monkeypatch):
    from devlensx.documentation.page_generator import DocumentationPageGenerator
    from devlensx.understanding.documentation.models import (
        DocumentationPage as PlannedPage,
        DocumentationTree,
        PageEvidenceScope,
        PageType,
    )

    tree = DocumentationTree(
        repository_id="r",
        analysis_run_id="run",
        pages=[
            PlannedPage(
                id="p_owner",
                title="Owner Page",
                slug="owner",
                page_type=PageType.COMPONENTS,
                evidence_scope=PageEvidenceScope(
                    page_id="p_owner",
                    relevant_files=["A.java"],
                    relevant_symbols=["OwnerController"],
                ),
            ),
            PlannedPage(
                id="p_empty",
                title="Empty Scope Page",
                slug="empty",
                page_type=PageType.GLOSSARY,
                evidence_scope=None,
            ),
        ],
    )

    class _FakePlanner:
        def __init__(self, brain):
            pass

        def plan(self):
            return tree

    monkeypatch.setattr("devlensx.documentation.page_generator.DocumentationPlanner", _FakePlanner)
    snap = SimpleNamespace(repository_id="r", analysis_run_id="run", commit_hash="abc", repo_path=".")
    gen = DocumentationPageGenerator(snapshot=snap, model={"classes": CLASSES, "relationships": EDGES, "repo": "r"})
    pages = gen.generate_all_pages()

    by_id = {p.id: p for p in pages}
    owner_files = {ref.file_path for s in by_id["p_owner"].sections for ref in s.evidence_refs}
    assert owner_files == {"A.java"}
    owner_subjects = {cl.subject for s in by_id["p_owner"].sections for cl in s.claims}
    assert "OwnerController" in owner_subjects and "Owner" not in owner_subjects and "NoLines" not in owner_subjects

    assert by_id["p_empty"].sections[0].evidence_refs == []
    assert by_id["p_empty"].sections[0].claims == []
    assert by_id["p_empty"].status == PageStatus.INSUFFICIENT_EVIDENCE


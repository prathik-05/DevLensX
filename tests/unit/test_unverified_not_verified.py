import pytest

from devlensx.chat.codemap_mode import _summarize as codemap_summarize
from devlensx.chat.deep_research_mode import _summarize as deep_summarize
from devlensx.chat.fast_mode import _summarize as fast_summarize
from devlensx.critic.claim_verifier import AtomicClaim
from devlensx.documentation.models import DocumentationPage, DocumentationSection
from devlensx.evaluation.assertions import _is_verified_label, assert_verified
from devlensx.evaluation.models import GoldenCase


@pytest.mark.parametrize(
    "label",
    ["UNVERIFIED", "Unverified", "NOT_VERIFIED", "NOT VERIFIED", "PARTIALLY_VERIFIED", "❌ UNVERIFIED", ""],
)
def test_unverified_variants_never_count_as_verified(label):
    assert _is_verified_label(label) is False
    for fn in (codemap_summarize, deep_summarize, fast_summarize):
        s = fn([{"verdict": label}])
        assert s["verified"] == 0, f"{fn.__module__} counted {label!r} as verified"


@pytest.mark.parametrize("label", ["VERIFIED", "🟢 VERIFIED", "VERIFIED_EVIDENCE"])
def test_real_verified_variants_still_count(label):
    assert _is_verified_label(label) is True
    for fn in (codemap_summarize, deep_summarize, fast_summarize):
        assert fn([{"verdict": label}])["verified"] == 1


def test_assertions_reject_unverified_as_verified():
    case = GoldenCase(id="GC-1", repository="demo", question="q")
    with pytest.raises(AssertionError):
        assert_verified(case, {"claims": [{"verdict": "UNVERIFIED"}], "evidence_refs": [{"file": "a.py"}]})


def test_doc_page_validate_invariants_does_not_count_unverified():
    page = DocumentationPage(
        id="p1",
        title="t",
        purpose="p",
        repository_id="r",
        analysis_run_id="run1",
        commit_hash=None,
        sections=[
            DocumentationSection(
                heading="h",
                content="c",
                verdict="UNVERIFIED",
                claims=[
                    AtomicClaim(claim_id="1", text="A calls B", subject="A", predicate="calls", object="B", claim_type="FACT", verdict="UNVERIFIED"),
                    AtomicClaim(claim_id="2", text="C calls D", subject="C", predicate="calls", object="D", claim_type="FACT", verdict="VERIFIED"),
                ],
            )
        ],
    )
    page.validate_invariants()
    assert page.verification_summary["verified"] == 1
    assert page.verification_summary["insufficient_evidence"] == 1

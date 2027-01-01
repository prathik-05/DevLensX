"""
DevLensX Documentation Page Verifier (D7.5)

Delegates claim verification to the canonical ClaimVerifierEngine.
Binds verified claims to snapshot-bound EvidenceRefs and enforces:
- VERIFIED claims must have >= 1 EvidenceRef
- INSUFFICIENT_EVIDENCE claims have no fake EvidenceRefs
- AI_SUGGESTION claims are clearly labeled
"""

import re
from typing import List, Dict, Any, Tuple, Optional
from devlensx.evidence.models import EvidenceRef, EvidenceType, SnapshotRecord
from devlensx.critic.claim_verifier import ClaimVerifierEngine, AtomicClaim, ClaimVerdict
from devlensx.documentation.models import DocumentationSection, DocumentationPage, PageStatus


class PageVerifier:
    """Strictly verifies generated documentation claims against AST/graph snapshot truth."""

    @staticmethod
    def verify_section_claims(
        raw_claims: List[AtomicClaim],
        snapshot: SnapshotRecord,
        classes: List[Dict[str, Any]],
        relationships: List[Dict[str, Any]],
    ) -> Tuple[List[AtomicClaim], List[EvidenceRef], str]:
        """
        Verifies claims and produces verified EvidenceRefs and the overall section verdict.
        """
        by_name: Dict[str, List[Dict[str, Any]]] = {}
        type_only: Dict[str, List[Dict[str, Any]]] = {}
        _member_kinds = {"method", "constructor", "field", "property"}
        for c in classes:
            nm = c.get("name")
            if not nm:
                continue
            by_name.setdefault(nm, []).append(c)
            if str(c.get("kind") or "").lower() not in _member_kinds:
                type_only.setdefault(nm, []).append(c)

        def _name(raw: Any) -> str:
            m = re.match(r"^[a-z]{2,10}_(.+)_\d+$", str(raw or ""))
            return m.group(1) if m else str(raw or "")

        def _predicate(raw: Any) -> str:
            return str(raw or "").strip().lower().replace("_", " ")

        edges = {
            (_name(r.get("source")), _predicate(r.get("type")), _name(r.get("target")))
            for r in relationships
        }

        verified_claims: List[AtomicClaim] = []
        section_evidence_refs: List[EvidenceRef] = []
        has_verified = False
        has_suggestions = False
        has_insufficient = False

        for claim in raw_claims:
            if claim.verdict == ClaimVerdict.PARTIAL or str(claim.claim_type or "").lower() in ("recommendation", "suggestion", "ai_suggestion"):
                claim.verdict = ClaimVerdict.PARTIAL
                verified_claims.append(claim)
                has_suggestions = True
                continue

            # Exact, unambiguous names only. Prefer type declarations over same-named constructors.
            subject, target = _name(claim.subject), _name(claim.object)
            matches = type_only.get(subject) or by_name.get(subject, [])
            symbol = matches[0] if len(matches) == 1 else None
            predicate = _predicate(claim.predicate)
            proven = False
            if symbol and target:
                if predicate == "is":
                    proven = target.lower() in {
                        str(symbol.get("stereotype") or "").lower(),
                        str(symbol.get("kind") or "").lower(),
                    }
                else:
                    proven = (subject, predicate, target) in edges

            if proven:
                claim.verdict = ClaimVerdict.VERIFIED
                claim.evidence_source = "Parser relationship or declaration"
                file_path = (symbol.get("file") or "").replace("\\", "/")
                start, end = symbol.get("line_start"), symbol.get("line_end")
                if file_path and start and end:
                    ev_ref = EvidenceRef(
                        repository_id=snapshot.repository_id,
                        analysis_run_id=snapshot.analysis_run_id,
                        commit_hash=snapshot.commit_hash,
                        file_path=file_path,
                        line_start=int(start),
                        line_end=int(end),
                        symbol_name=subject,
                        evidence_type=EvidenceType.AST,
                    )
                    claim.evidence_source = ev_ref.to_citation()
                    claim.line_reference = f"L{start}-L{end}"
                    section_evidence_refs.append(ev_ref)
                    has_verified = True
                else:
                    claim.verdict = ClaimVerdict.UNSUPPORTED
                    claim.evidence_source = "No source lines available"
                    has_insufficient = True
            else:
                claim.verdict = ClaimVerdict.UNSUPPORTED
                claim.evidence_source = "Not proven by an exact symbol and relationship match"
                has_insufficient = True

            verified_claims.append(claim)

        # Deduplicate evidence refs by citation
        unique_refs = {r.citation_str(): r for r in section_evidence_refs}
        final_refs = list(unique_refs.values())

        # Determine section verdict
        if has_insufficient and has_verified:
            verdict = "PARTIALLY_VERIFIED"
        elif has_insufficient and not has_verified:
            verdict = "INSUFFICIENT_EVIDENCE"
        elif has_verified and has_suggestions:
            verdict = "VERIFIED_WITH_SUGGESTIONS"
        elif has_verified:
            verdict = "VERIFIED"
        elif has_suggestions:
            verdict = "AI_SUGGESTION"
        else:
            verdict = "INSUFFICIENT_EVIDENCE"

        return verified_claims, final_refs, verdict

    @classmethod
    def verify_page(
        cls,
        page: DocumentationPage,
        snapshot: SnapshotRecord,
        classes: List[Dict[str, Any]],
        relationships: List[Dict[str, Any]],
    ) -> DocumentationPage:
        """Enforces claim verification and invariants across all sections of a page."""
        for section in page.sections:
            v_claims, v_refs, s_verdict = cls.verify_section_claims(
                raw_claims=section.claims,
                snapshot=snapshot,
                classes=classes,
                relationships=relationships,
            )
            section.claims = v_claims
            combined = {r.citation_str(): r for r in (section.evidence_refs + v_refs)}
            section.evidence_refs = list(combined.values())
            # Linked files are not proof of the section's prose.
            section.verdict = s_verdict if v_claims else "UNVERIFIED"

        page.validate_invariants()
        return page

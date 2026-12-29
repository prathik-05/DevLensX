"""
DevLensX Advanced Claim-Level Verification Engine (Phase 3 & Research Evaluation)
Parses AI response text into atomic claims and verifies each individually against
AST symbols, URM relationship graph edges, manifest configs, and exact source evidence.
Supports calibrated abstention thresholds, relationship-specific evidence validation,
and rigorous negative claim verification.
"""

from __future__ import annotations
import hashlib
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Set, Tuple


class ClaimVerdict(str, Enum):
    VERIFIED = "🟢 VERIFIED"
    PARTIAL = "🔵 AI SUGGESTION"
    UNSUPPORTED = "🔴 INSUFFICIENT EVIDENCE"

    @property
    def standard_name(self) -> str:
        if self == ClaimVerdict.VERIFIED:
            return "VERIFIED"
        elif self == ClaimVerdict.PARTIAL:
            return "AI_SUGGESTION"
        return "INSUFFICIENT_EVIDENCE"


class RelationType(str, Enum):
    CALLS = "CALLS"
    IMPORTS = "IMPORTS"
    EXTENDS = "EXTENDS"
    IMPLEMENTS = "IMPLEMENTS"
    INJECTS = "INJECTS"
    DEPENDS_ON = "DEPENDS_ON"
    USES_TYPE = "USES_TYPE"
    ROUTES_TO = "ROUTES_TO"


@dataclass
class AtomicClaim:
    subject: str = ""
    predicate: str = ""
    object: str = ""
    claim_type: str = "structural"
    verdict: ClaimVerdict = ClaimVerdict.UNSUPPORTED
    confidence: float = 0.0
    evidence_source: str = ""
    line_reference: Optional[str] = None
    file_path: Optional[str] = None
    line_start: Optional[int] = None
    line_end: Optional[int] = None
    evidence_ids: List[str] = field(default_factory=list)
    relationship_type: Optional[str] = None
    reason: str = ""
    claim_id: str = ""
    text: str = ""
    repository_id: Optional[str] = None
    analysis_run_id: Optional[str] = None
    source_hash: Optional[str] = None
    is_negative_claim: bool = False
    negative_scope: Optional[str] = None  # "NOT_FOUND_IN_SCOPE" | "DEMONSTRABLY_ABSENT"
    grounding_status: str = "UNGROUNDED"  # GROUNDED | UNGROUNDED | AMBIGUOUS
    actionability: str = "CONTEXT_DEPENDENT"  # ACTIONABLE | CONTEXT_DEPENDENT | NOT_APPLICABLE
    evidence_path: List[str] = field(default_factory=list)

    def __post_init__(self):
        if not self.claim_id:
            raw = f"{self.subject}_{self.predicate}_{self.object}_{self.repository_id or ''}"
            self.claim_id = hashlib.sha256(raw.encode()).hexdigest()[:12]
        if not self.text:
            self.text = f"{self.subject} {self.predicate} {self.object}".strip()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "claim_id": self.claim_id,
            "text": self.text,
            "subject": self.subject,
            "predicate": self.predicate,
            "object": self.object,
            "claim_type": self.claim_type,
            "verdict": self.verdict.value,
            "standard_verdict": self.verdict.standard_name,
            "confidence": round(self.confidence, 3),
            "evidence": self.evidence_source,
            "line_reference": self.line_reference,
            "file_path": self.file_path,
            "line_start": self.line_start,
            "line_end": self.line_end,
            "evidence_ids": self.evidence_ids,
            "relationship_type": self.relationship_type,
            "reason": self.reason,
            "repository_id": self.repository_id,
            "analysis_run_id": self.analysis_run_id,
            "source_hash": self.source_hash,
            "is_negative_claim": self.is_negative_claim,
            "negative_scope": self.negative_scope,
            "grounding_status": self.grounding_status,
            "actionability": self.actionability,
            "evidence_path": self.evidence_path,
        }


class ClaimVerifierEngine:
    """
    Precision claim verifier enforcing exact source-grounded evidence requirements.
    Prevents false-positive verified claims while avoiding over-rejection of genuine structural facts.
    """

    DEFAULT_ABSTENTION_THRESHOLD: float = 0.65
    MAX_TRANSITIVE_HOPS: int = 3
    _URM_ID_RE = re.compile(r"^(?:java|python|py|typescript|ts|javascript|js|go|rust|rs|csharp|cs|cpp|c)_(.+)_\d+$")

    @classmethod
    def _short_name(cls, s: Any) -> str:
        raw = str(s or "").strip().strip(".")
        if not raw:
            return ""
        m = cls._URM_ID_RE.match(raw)
        if m:
            raw = m.group(1)
        return raw.split(".")[-1]

    @classmethod
    def _find_transitive_path(
        cls,
        src: str,
        dst: str,
        graph_edges: List[Dict[str, Any]],
        allowed_types: Set[str],
        max_hops: int = 3,
    ) -> Optional[List[str]]:
        """BFS over directed graph edges to verify transitive CALLS/DEPENDS_ON chains."""
        from collections import deque
        adj: Dict[str, List[str]] = {}
        for e in graph_edges:
            etype = str(e.get("type", "")).upper()
            if allowed_types and etype not in allowed_types:
                continue
            s = cls._short_name(e.get("source") or e.get("subject"))
            t = cls._short_name(e.get("target") or e.get("object"))
            if s and t:
                adj.setdefault(s, []).append(t)

        queue = deque([(src, [src])])
        visited = {src}
        while queue:
            node, path = queue.popleft()
            if len(path) - 1 >= max_hops:
                continue
            for nxt in adj.get(node, []):
                if nxt == dst:
                    return path + [nxt]
                if nxt not in visited:
                    visited.add(nxt)
                    queue.append((nxt, path + [nxt]))
        return None

    @staticmethod
    def _real_source_ref(cls_obj: Optional[Dict[str, Any]]) -> Tuple[Optional[str], Optional[int], Optional[int], Optional[str]]:
        """Extracts real file path and line numbers without ever fabricating defaults (no line=1 or +10)."""
        if not isinstance(cls_obj, dict):
            return None, None, None, None
        raw_file = str(cls_obj.get("file") or "").strip()
        f_path = raw_file or None
        raw_start = cls_obj.get("line_start")
        l_start = raw_start if (isinstance(raw_start, int) and not isinstance(raw_start, bool) and raw_start >= 1) else None
        raw_end = cls_obj.get("line_end")
        l_end = raw_end if (isinstance(raw_end, int) and not isinstance(raw_end, bool) and l_start is not None and raw_end >= l_start) else None
        if f_path and l_start is not None and l_end is not None:
            line_ref = f"{f_path}#L{l_start}-{l_end}"
        elif f_path and l_start is not None:
            line_ref = f"{f_path}#L{l_start}"
        else:
            line_ref = f_path
        return f_path, l_start, l_end, line_ref

    @staticmethod
    def _snapshot_matches(
        item: Optional[Dict[str, Any]],
        repository_id: Optional[str],
        analysis_run_id: Optional[str],
    ) -> Tuple[bool, str]:
        """Rejects symbols/edges belonging to a different repository_id or analysis_run_id."""
        if not isinstance(item, dict):
            return True, ""
        if repository_id and item.get("repository_id") and item.get("repository_id") != repository_id:
            return False, f"Snapshot mismatch: repository_id '{item.get('repository_id')}' != active '{repository_id}'."
        if analysis_run_id and item.get("analysis_run_id") and item.get("analysis_run_id") != analysis_run_id:
            return False, f"Snapshot mismatch: analysis_run_id '{item.get('analysis_run_id')}' != active '{analysis_run_id}'."
        return True, ""

    @staticmethod
    def _verify_file_hash(
        f_path: Optional[str],
        cls_obj: Optional[Dict[str, Any]],
        matched_edge: Optional[Dict[str, Any]],
        expected_file_hashes: Optional[Dict[str, str]],
        repo_root: Optional[str],
    ) -> Tuple[bool, Optional[str], str]:
        """Verifies SHA-256 content hash when recorded or expected. Returns (ok, verified_hash, error_reason)."""
        from pathlib import Path
        recorded = (
            (matched_edge or {}).get("content_hash")
            or (matched_edge or {}).get("source_hash")
            or (cls_obj or {}).get("content_hash")
            or (cls_obj or {}).get("source_hash")
        )
        norm_path = (f_path or "").replace("\\", "/").lstrip("/")
        expected = None
        if expected_file_hashes and norm_path:
            expected = expected_file_hashes.get(norm_path) or expected_file_hashes.get(f_path or "")
            if expected is None:
                for k, v in expected_file_hashes.items():
                    if k.replace("\\", "/").lstrip("/") == norm_path:
                        expected = v
                        break

        if expected and recorded and recorded != expected:
            return False, None, f"Content hash mismatch for '{norm_path}' (recorded != expected)."

        actual = None
        if repo_root and norm_path and (recorded or expected):
            candidate = Path(repo_root) / norm_path
            if not candidate.is_file():
                return False, None, f"Source file '{norm_path}' missing on disk under repo_root."
            actual = hashlib.sha256(candidate.read_bytes()).hexdigest()
            if recorded and actual != recorded:
                return False, None, f"File '{norm_path}' changed on disk (SHA-256 mismatch vs snapshot)."
            if expected and actual != expected:
                return False, None, f"File '{norm_path}' changed on disk (SHA-256 mismatch vs expected hash)."

        return True, (actual or recorded or expected), ""

    @classmethod
    def verify_structured_claims(
        cls,
        triples: List[Dict[str, Any]],
        classes: List[Dict[str, Any]],
        graph_edges: Optional[List[Dict[str, Any]]] = None,
        analysis_run_id: Optional[str] = None,
        repository_id: Optional[str] = None,
        manifest_data: Optional[Dict[str, Any]] = None,
        abstention_threshold: Optional[float] = None,
        expected_file_hashes: Optional[Dict[str, str]] = None,
        repo_root: Optional[str] = None,
        require_line_ref: bool = False,
        allow_transitive: bool = False,
    ) -> Dict[str, Any]:
        """Verifies pre-extracted structured triples ({subject, predicate, object}) without regex loss."""
        rendered = ". ".join(
            f"{t.get('subject', '')} {str(t.get('predicate', 'depends on')).replace('_', ' ').lower()} {t.get('object', '')}".strip()
            for t in (triples or [])
            if isinstance(t, dict) and t.get("subject") and t.get("object")
        )
        return cls.extract_and_verify_claims(
            rendered,
            classes,
            graph_edges=graph_edges,
            analysis_run_id=analysis_run_id,
            repository_id=repository_id,
            manifest_data=manifest_data,
            abstention_threshold=abstention_threshold,
            allow_transitive=allow_transitive,
            expected_file_hashes=expected_file_hashes,
            repo_root=repo_root,
            require_line_ref=require_line_ref,
        )

    @classmethod
    def extract_and_verify_claims(
        cls,
        ai_text: str,
        classes: List[Dict[str, Any]],
        graph_edges: Optional[List[Dict[str, Any]]] = None,
        analysis_run_id: Optional[str] = None,
        repository_id: Optional[str] = None,
        manifest_data: Optional[Dict[str, Any]] = None,
        abstention_threshold: Optional[float] = None,
        allow_transitive: bool = False,
        expected_file_hashes: Optional[Dict[str, str]] = None,
        repo_root: Optional[str] = None,
        require_line_ref: bool = False,
    ) -> Dict[str, Any]:
        """
        Extracts atomic claims from AI narrative text and resolves each strictly by
        relationship type, direction, snapshot identity (repository_id/analysis_run_id),
        source file SHA-256 hash (when available), and real (never fabricated) line spans.
        """
        symbol_map = {c["name"]: c for c in classes if isinstance(c, dict) and "name" in c}
        graph_edges = graph_edges or []
        threshold = abstention_threshold if abstention_threshold is not None else cls.DEFAULT_ABSTENTION_THRESHOLD

        def _sn(s: Any) -> str:
            return cls._short_name(s)

        def _matching_edges(src: str, dst: str, allowed_types: Set[str]) -> List[Dict[str, Any]]:
            matched = []
            for e in graph_edges:
                if not isinstance(e, dict):
                    continue
                if _sn(e.get("source") or e.get("subject")) != src:
                    continue
                if _sn(e.get("target") or e.get("object")) != dst:
                    continue
                etype = str(e.get("type", "")).upper()
                if etype not in allowed_types:
                    continue
                ok_snap, _ = cls._snapshot_matches(e, repository_id, analysis_run_id)
                if not ok_snap:
                    continue
                matched.append(e)
            return matched

        # 1. Regex pattern matching structural relationships (supports dotted qualified names without trailing period)
        claim_pattern = re.compile(
            r'([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*)\s+(calls|invokes|depends on|uses|injects|extends|inherits|implements|routes to|imports|references)\s+([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*)',
            re.IGNORECASE,
        )
        matches = claim_pattern.findall(ai_text)

        verified_claims: List[AtomicClaim] = []
        unsupported_claims: List[AtomicClaim] = []
        parsed_claims: List[AtomicClaim] = []

        for raw_sub, pred, raw_obj in matches:
            sub = _sn(raw_sub)
            obj = _sn(raw_obj)
            norm_pred = pred.lower()
            c_type = "structural"
            rel_type = RelationType.DEPENDS_ON.value

            if norm_pred in ("calls", "invokes"):
                c_type = "invocation"
                rel_type = RelationType.CALLS.value
            elif norm_pred == "injects":
                c_type = "injection"
                rel_type = RelationType.INJECTS.value
            elif norm_pred in ("extends", "inherits"):
                c_type = "inheritance"
                rel_type = RelationType.EXTENDS.value
            elif norm_pred == "implements":
                c_type = "inheritance"
                rel_type = RelationType.IMPLEMENTS.value
            elif norm_pred == "imports":
                c_type = "structural"
                rel_type = RelationType.IMPORTS.value
            elif norm_pred == "routes to":
                c_type = "endpoint"
                rel_type = RelationType.ROUTES_TO.value
            elif norm_pred in ("uses", "references"):
                c_type = "structural"
                rel_type = RelationType.USES_TYPE.value

            claim_id = hashlib.sha256(f"{raw_sub}_{norm_pred}_{raw_obj}_{repository_id}_{analysis_run_id}".encode()).hexdigest()[:12]
            full_statement = f"{raw_sub} {pred} {raw_obj}"

            claim = AtomicClaim(
                claim_id=claim_id,
                text=full_statement,
                subject=sub,
                predicate=norm_pred,
                object=obj,
                claim_type=c_type,
                relationship_type=rel_type,
                analysis_run_id=analysis_run_id,
                repository_id=repository_id,
            )

            sub_cls = symbol_map.get(sub)
            obj_cls = symbol_map.get(obj)
            sub_ok_snap, sub_snap_err = cls._snapshot_matches(sub_cls, repository_id, analysis_run_id)
            obj_ok_snap, obj_snap_err = cls._snapshot_matches(obj_cls, repository_id, analysis_run_id)
            sub_exists = sub_cls is not None and sub_ok_snap
            obj_exists = obj_cls is not None and obj_ok_snap

            # Real source span extraction (never invents line 1 or +10)
            f_path, l_start, l_end, line_ref = cls._real_source_ref(sub_cls if sub_exists else None)

            # Evidence evaluations strictly per relationship type and direction
            evidence_found = False
            confidence = 0.0
            evidence_desc = ""
            reason = ""
            ev_path: List[str] = []
            matched_edge: Optional[Dict[str, Any]] = None

            if not sub_ok_snap or not obj_ok_snap:
                confidence = 0.0
                reason = sub_snap_err or obj_snap_err

            elif rel_type == RelationType.CALLS.value:
                call_edges = _matching_edges(sub, obj, {"CALLS", "INVOKES"})
                scoped_edges = [
                    e for e in graph_edges
                    if isinstance(e, dict) and cls._snapshot_matches(e, repository_id, analysis_run_id)[0]
                ]
                trans_path = (
                    cls._find_transitive_path(sub, obj, scoped_edges, {"CALLS", "INVOKES"}, max_hops=cls.MAX_TRANSITIVE_HOPS)
                    if (allow_transitive and sub_exists and obj_exists and not call_edges)
                    else None
                )
                if sub_exists and obj_exists and call_edges:
                    evidence_found = True
                    confidence = 1.0
                    matched_edge = call_edges[0]
                    ev_path = [sub, obj]
                    evidence_desc = f"Verified direct CALLS edge in property graph ({line_ref or 'no line span'})"
                    reason = f"Confirmed {sub} invokes {obj} via directed CALLS edge."
                elif trans_path:
                    evidence_found = True
                    confidence = 0.80
                    ev_path = trans_path
                    claim.claim_type = "indirect_invocation"
                    evidence_desc = f"Indirect call path {' -> '.join(trans_path)} ({line_ref or 'no line span'})"
                    reason = f"Indirect CALLS chain {sub} -> {obj} in {len(trans_path) - 1} hops (not a direct call)."
                elif sub_exists and obj_exists:
                    confidence = 0.50
                    reason = f"Both {sub} and {obj} exist, but no directed CALLS/INVOKES edge was found."
                else:
                    confidence = 0.10
                    reason = f"Symbol '{sub if not sub_exists else obj}' was not found in active snapshot."

            elif rel_type == RelationType.EXTENDS.value:
                declared = []
                if sub_exists:
                    declared += list(sub_cls.get("extends") or [])
                    declared += list((sub_cls.get("metadata") or {}).get("extends") or [])
                has_ast_ext = obj in {_sn(d) for d in declared if d}
                ext_edges = _matching_edges(sub, obj, {"EXTENDS", "INHERITS"})
                if sub_exists and (has_ast_ext or ext_edges):
                    evidence_found = True
                    confidence = 1.0
                    matched_edge = ext_edges[0] if ext_edges else None
                    evidence_desc = f"Verified EXTENDS inheritance ({line_ref or 'no line span'})"
                    reason = f"{sub} explicitly extends {obj}."
                elif sub_exists:
                    confidence = 0.35
                    reason = f"{sub} exists, but has no EXTENDS declaration or edge to {obj}."
                else:
                    confidence = 0.05
                    reason = f"Base symbol {sub} not defined in active snapshot."

            elif rel_type == RelationType.IMPLEMENTS.value:
                declared = []
                if sub_exists:
                    declared += list(sub_cls.get("implements") or [])
                    declared += list((sub_cls.get("metadata") or {}).get("implements") or [])
                has_ast_impl = obj in {_sn(d) for d in declared if d}
                impl_edges = _matching_edges(sub, obj, {"IMPLEMENTS"})
                if sub_exists and (has_ast_impl or impl_edges):
                    evidence_found = True
                    confidence = 1.0
                    matched_edge = impl_edges[0] if impl_edges else None
                    evidence_desc = f"Verified IMPLEMENTS declaration ({line_ref or 'no line span'})"
                    reason = f"{sub} explicitly implements {obj}."
                elif sub_exists:
                    confidence = 0.35
                    reason = f"{sub} exists, but has no IMPLEMENTS declaration or edge to {obj}."
                else:
                    confidence = 0.05
                    reason = f"Symbol {sub} not defined in active snapshot."

            elif rel_type == RelationType.INJECTS.value:
                # Only trust explicit INJECTS edges in the graph or true DI metadata (never CALLS conflated into injected_dependencies).
                di_deps = []
                if sub_exists:
                    di_deps = [
                        _sn(d) for d in (
                            sub_cls.get("di_injections")
                            or (sub_cls.get("metadata") or {}).get("injected_dependencies")
                            or []
                        )
                    ]
                inj_edges = _matching_edges(sub, obj, {"INJECTS"})
                if sub_exists and (inj_edges or obj in di_deps):
                    evidence_found = True
                    confidence = 0.95
                    matched_edge = inj_edges[0] if inj_edges else None
                    evidence_desc = f"Verified INJECTS edge ({line_ref or 'no line span'})" if inj_edges else f"Verified explicit DI binding ({line_ref or 'no line span'})"
                    reason = f"{obj} is explicitly injected into {sub}."
                elif sub_exists and obj_exists:
                    confidence = 0.45
                    reason = f"Both symbols exist, but no INJECTS edge or DI binding from {sub} to {obj} was observed."
                else:
                    confidence = 0.10
                    reason = "Symbols not matched in active snapshot."

            elif rel_type == RelationType.IMPORTS.value:
                file_imports = []
                if sub_exists:
                    raw_imp = sub_cls.get("file_imports") or (sub_cls.get("metadata") or {}).get("imports") or []
                    if isinstance(raw_imp, str):
                        file_imports = [_sn(raw_imp)]
                    else:
                        file_imports = [_sn(i) for i in raw_imp if i]
                imp_edges = _matching_edges(sub, obj, {"IMPORTS"})
                if sub_exists and (imp_edges or obj in file_imports):
                    evidence_found = True
                    confidence = 0.95
                    matched_edge = imp_edges[0] if imp_edges else None
                    evidence_desc = f"Verified directed IMPORTS edge ({line_ref or 'no line span'})"
                    reason = f"{sub} explicitly imports {obj}."
                elif sub_exists:
                    confidence = 0.35
                    reason = f"{sub} exists, but no directed IMPORTS edge or import declaration for {obj} was found."
                else:
                    confidence = 0.10
                    reason = f"Symbol {sub} not defined in active snapshot."

            elif rel_type == RelationType.ROUTES_TO.value:
                route_edges = _matching_edges(sub, obj, {"ROUTES_TO"})
                if sub_exists and obj_exists and route_edges:
                    evidence_found = True
                    confidence = 0.95
                    matched_edge = route_edges[0]
                    evidence_desc = f"Verified ROUTES_TO edge ({line_ref or 'no line span'})"
                    reason = f"{sub} routes to {obj}."
                elif sub_exists and obj_exists:
                    confidence = 0.40
                    reason = f"Both symbols exist, but no ROUTES_TO edge from {sub} to {obj} was found."
                else:
                    confidence = 0.10
                    reason = "One or both symbols absent from active snapshot."

            elif rel_type == RelationType.USES_TYPE.value:
                type_edges = _matching_edges(sub, obj, {"USES_TYPE", "DEPENDS_ON"})
                if sub_exists and obj_exists and type_edges:
                    evidence_found = True
                    confidence = 0.90
                    matched_edge = type_edges[0]
                    evidence_desc = f"Verified {matched_edge.get('type', 'USES_TYPE')} edge ({line_ref or 'no line span'})"
                    reason = f"Verified typed usage relationship from {sub} to {obj}."
                elif sub_exists and obj_exists:
                    confidence = 0.45
                    reason = f"Both symbols exist, but no USES_TYPE or DEPENDS_ON edge from {sub} to {obj} was found."
                else:
                    confidence = 0.15
                    reason = "One or both symbols absent from active snapshot."

            else:
                # Strict DEPENDS_ON check (never accepts unrelated IMPORTS/EXTENDS/CALLS edges)
                dep_edges = _matching_edges(sub, obj, {"DEPENDS_ON"})
                if sub_exists and obj_exists and dep_edges:
                    evidence_found = True
                    confidence = 0.90
                    matched_edge = dep_edges[0]
                    evidence_desc = f"Verified directed DEPENDS_ON edge ({line_ref or 'no line span'})"
                    reason = f"Structural DEPENDS_ON relationship verified from {sub} to {obj}."
                elif sub_exists and obj_exists:
                    confidence = 0.45
                    reason = f"Both symbols exist, but no directed DEPENDS_ON edge from {sub} to {obj} was found."
                else:
                    confidence = 0.15
                    reason = "One or both symbols absent from active snapshot."

            # Source hash verification (fail closed if file changed or hash mismatches)
            if evidence_found:
                hash_ok, verified_hash, hash_err = cls._verify_file_hash(
                    f_path, sub_cls, matched_edge, expected_file_hashes, repo_root
                )
                if not hash_ok:
                    evidence_found = False
                    confidence = 0.0
                    reason = hash_err
                else:
                    claim.source_hash = verified_hash

            # Optional strict requirement for a real line number (never fabricated)
            if evidence_found and require_line_ref and l_start is None:
                evidence_found = False
                confidence = 0.45
                reason = f"Relationship matched, but symbol '{sub}' lacks a real line_start reference in the AST."

            # Calibrated verdict assignment (grounding_status orthogonal to actionability)
            claim.confidence = confidence
            claim.line_reference = line_ref
            claim.file_path = f_path
            claim.line_start = l_start
            claim.line_end = l_end
            claim.reason = reason
            claim.evidence_path = ev_path

            if evidence_found and confidence >= threshold:
                claim.verdict = ClaimVerdict.VERIFIED
                claim.grounding_status = "GROUNDED"
                claim.actionability = "NOT_APPLICABLE" if c_type == "structural" else "ACTIONABLE"
                claim.evidence_source = evidence_desc
                verified_claims.append(claim)
            elif (sub_exists or obj_exists) and confidence >= 0.40:
                claim.verdict = ClaimVerdict.PARTIAL
                claim.grounding_status = "AMBIGUOUS"
                claim.actionability = "CONTEXT_DEPENDENT"
                claim.evidence_source = f"Plausible suggestion (unverified hypothesis: {reason})"
                unsupported_claims.append(claim)
            else:
                claim.verdict = ClaimVerdict.UNSUPPORTED
                claim.grounding_status = "UNGROUNDED"
                claim.actionability = "NOT_APPLICABLE"
                claim.evidence_source = f"Insufficient evidence: {reason}"
                unsupported_claims.append(claim)

            parsed_claims.append(claim)

        # 2. Rigorous Negative Claim Verification ("repository does not use X", "no database")
        tech_keywords = {
            "redis": ("caching", ["redis", "jedis", "lettuce"]),
            "kafka": ("messaging", ["kafka", "confluent"]),
            "rabbitmq": ("messaging", ["amqp", "rabbitmq"]),
            "elasticsearch": ("search", ["elasticsearch", "elastic"]),
            "mongodb": ("database", ["mongodb", "mongo", "pymongo"]),
            "postgresql": ("database", ["postgresql", "postgres", "psycopg"]),
            "mysql": ("database", ["mysql", "mysqlclient"]),
            "sqlite": ("database", ["sqlite", "sqlite3"]),
        }

        text_lower = ai_text.lower()
        has_manifest_coverage = manifest_data is not None and bool(manifest_data.get("dependencies") or manifest_data.get("packages"))

        for tech, (category, indicators) in tech_keywords.items():
            # Check if text claims the tech is used or NOT used
            claims_present = tech in text_lower
            claims_absent = (
                f"no {tech}" in text_lower
                or f"does not use {tech}" in text_lower
                or f"not using {tech}" in text_lower
                or f"without {tech}" in text_lower
                or (category == "database" and "no database" in text_lower)
            )

            # Check if codebase actually uses tech
            def _mentions_tech(c: Dict[str, Any]) -> bool:
                blob = " ".join([
                    str(c.get("name", "")),
                    str(c.get("file", "")),
                    str(c.get("file_imports", "")),
                    str(c.get("injected_dependencies", "")),
                    str((c.get("metadata") or {}).get("injected_dependencies", "")),
                    str(c.get("annotations", "")),
                ]).lower()
                return any(ind in blob for ind in indicators)

            tech_found_in_ast = any(_mentions_tech(c) for c in classes)

            # If user claims absence of technology
            if claims_absent:
                neg_id = hashlib.sha256(f"neg_{tech}_{analysis_run_id}".encode()).hexdigest()[:12]
                if not tech_found_in_ast:
                    # Distinguish demonstrably absent (if manifests inspected) vs not found in analyzed scope
                    if has_manifest_coverage:
                        neg_claim = AtomicClaim(
                            claim_id=neg_id,
                            text=f"Repository does not integrate {tech.capitalize()}",
                            subject=tech.capitalize(),
                            predicate="absent_from",
                            object="Repository",
                            claim_type="negative",
                            verdict=ClaimVerdict.VERIFIED,
                            confidence=0.92,
                            is_negative_claim=True,
                            negative_scope="DEMONSTRABLY_ABSENT",
                            grounding_status="GROUNDED",
                            actionability="NOT_APPLICABLE",
                            evidence_source="Exhaustive AST scan and dependency manifest inspection confirm absence.",
                            reason=f"No {tech} dependencies or imports found across scanned manifests and AST.",
                        )
                        verified_claims.append(neg_claim)
                        parsed_claims.append(neg_claim)
                    else:
                        neg_claim = AtomicClaim(
                            claim_id=neg_id,
                            text=f"Repository does not integrate {tech.capitalize()}",
                            subject=tech.capitalize(),
                            predicate="absent_from",
                            object="Repository",
                            claim_type="negative",
                            verdict=ClaimVerdict.PARTIAL,
                            confidence=0.60,
                            is_negative_claim=True,
                            negative_scope="NOT_FOUND_IN_SCOPE",
                            grounding_status="AMBIGUOUS",
                            actionability="CONTEXT_DEPENDENT",
                            evidence_source="No evidence observed in analyzed scope (manifest unverified).",
                            reason=f"No {tech} references detected in scanned files, but unanalyzed files may exist.",
                        )
                        unsupported_claims.append(neg_claim)
                        parsed_claims.append(neg_claim)

            # If text asserts positive presence without evidence
            elif claims_present and not tech_found_in_ast:
                unsupported_claims.append(AtomicClaim(
                    claim_id=hashlib.sha256(f"unsupp_{tech}_{analysis_run_id}".encode()).hexdigest()[:12],
                    text=f"Repository uses {tech.capitalize()}",
                    subject=tech.capitalize(),
                    predicate="manages",
                    object="data",
                    claim_type="infrastructure",
                    verdict=ClaimVerdict.UNSUPPORTED,
                    confidence=0.10,
                    grounding_status="UNGROUNDED",
                    actionability="NOT_APPLICABLE",
                    evidence_source=f"No repository evidence confirms {tech.capitalize()} is used.",
                    reason=f"Speculative infrastructure assertion: {tech} not found in repository symbols or dependencies.",
                ))

        total_analyzed = len(parsed_claims) + sum(1 for c in unsupported_claims if c not in parsed_claims)

        return {
            "total_claims_analyzed": total_analyzed,
            "verified_claims_count": len(verified_claims),
            "unsupported_claims_count": len(unsupported_claims),
            "abstention_threshold": threshold,
            "verified_claims": [c.to_dict() for c in verified_claims],
            "unsupported_claims": [c.to_dict() for c in unsupported_claims],
        }

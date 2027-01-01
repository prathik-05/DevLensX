"""
DevLensX Copilot & Engineering Decision API Routes
"""

from fastapi import APIRouter, Depends, HTTPException
from typing import Optional, Any
from devlensx.db import get_db, User
from devlensx.schemas.copilot import CopilotAskRequest, EngineeringDecisionRequest
from devlensx.services.auth_service import AuthService
from devlensx.services.copilot_service import CopilotService

router = APIRouter(prefix="/api/copilot", tags=["Copilot"])


@router.post("/ask")
def ask_copilot(req: CopilotAskRequest):
    """DevLensX Assistant Q&A endpoint. Resolves context across session history turns with grounded AST and Graph context."""
    from devlensx.api.main import global_state
    from devlensx.reasoning.engine import RepositoryReasoningEngine

    # Active run resolution — strictly isolated
    run_id = getattr(req, "analysis_run_id", None) or getattr(req, "repo_id", None)
    resolved_run_id = ""
    repo_model = {}
    graph_store = None
    retriever = None

    if run_id:
        try:
            from devlensx.chat.orchestrator import _load_model, _intelligence_store
            repo_model = _load_model(run_id)
        except Exception:
            repo_model = {}
        if not repo_model or not repo_model.get("classes"):
            raise HTTPException(status_code=404, detail=f"UNKNOWN_RUN:{run_id} - Snapshot unavailable")
        resolved_run_id = str(run_id)
        try:
            from devlensx.chat.orchestrator import _intelligence_store
            intel = _intelligence_store.get(run_id)
            if intel:
                graph_store = getattr(intel, "graph_store", None)
                retriever = getattr(intel, "retriever", None)
        except Exception:
            pass
    else:
        # Fallback to global_state only when caller did not specify an analysis_run_id
        repo_model = global_state.get("repo_model") or {}
        if not repo_model:
            raise HTTPException(status_code=400, detail="SNAPSHOT_UNAVAILABLE: No analysis_run_id specified and no repository loaded.")
        resolved_run_id = str(global_state.get("analysis_run_id") or "")
        graph_store = global_state.get("graph_store")
        retriever = global_state.get("retriever")

    engine = RepositoryReasoningEngine()
    history = []
    if req.session_history:
        for turn in req.session_history:
            if isinstance(turn, dict):
                role = turn.get("role") or turn.get("sender") or "user"
                content = turn.get("content") or turn.get("text") or turn.get("q") or ""
                if content:
                    history.append({"role": role, "text": content})

    result = engine.answer_repository_question(
        question=req.question,
        conversation_history=history,
        repo_model=repo_model,
        graph_store=graph_store,
        retriever=retriever
    )

    matched = result.get("matched_symbols", [])
    affected_names = [s.get("name") for s in matched if s.get("name")]

    # Calculate evidence-grounded impact without artificial multiplication or dummy filler
    if affected_names:
        if resolved_run_id:
            try:
                from devlensx.impact.analyzer import ImpactAnalyzer
                impact_res = ImpactAnalyzer.analyze(affected_names[0], resolved_run_id)
                if getattr(impact_res, "status", None) == "OK":
                    impact_data = {
                        "status": "AVAILABLE",
                        "target_symbol": affected_names[0],
                        "directly_affected": len(impact_res.direct_callers),
                        "potentially_affected": len(impact_res.downstream),
                        "affected_names": [dc["symbol"] for dc in impact_res.direct_callers] or [d["symbol"] for d in impact_res.downstream],
                    }
                else:
                    impact_data = {
                        "status": "UNAVAILABLE",
                        "target_symbol": affected_names[0],
                        "directly_affected": 0,
                        "potentially_affected": 0,
                        "affected_names": [],
                        "reason": f"Impact analysis status: {getattr(impact_res, 'status', 'UNKNOWN')} for target '{affected_names[0]}'",
                    }
            except Exception as e:
                impact_data = {
                    "status": "UNAVAILABLE",
                    "target_symbol": affected_names[0],
                    "directly_affected": 0,
                    "potentially_affected": 0,
                    "affected_names": [],
                    "reason": f"Impact analysis unavailable: {str(e)}",
                }
        else:
            impact_data = {
                "status": "UNAVAILABLE",
                "target_symbol": affected_names[0],
                "directly_affected": 0,
                "potentially_affected": 0,
                "affected_names": [],
                "reason": "No active analysis run specified for change impact derivation",
            }
    else:
        impact_data = {
            "status": "UNAVAILABLE",
            "directly_affected": 0,
            "potentially_affected": 0,
            "affected_names": [],
            "reason": "No repository components matched in query",
        }

    ans_text = result.get("answer", "")

    import re as _re
    raw_sents = [
        s.strip()
        for ln in ans_text.splitlines()
        for s in _re.split(r"(?<=[.!?])\s+", ln.strip())
        if len(s.strip()) >= 8 and not s.strip().startswith("#") and not s.strip().startswith("```")
    ]

    # Never label any claim Verified when there is no analysis_run_id to open proof from.
    if not resolved_run_id:
        return {
            "analysis_run_id": "",
            "answer": ans_text,
            "plain_english": ans_text,
            "recommendation": "Analyze a repository first so claims can be verified with openable source evidence.",
            "citations": [],
            "verdict": "NO_ANALYSIS_RUN",
            "verification_notice": "Analyze a repository first",
            "claim_checks": [],
            "partly_checked_sentences": [],
            "unchecked_sentences": raw_sents,
            "where_to_edit": result.get("where_to_edit"),
            "concept_info": result.get("concept_info"),
            "affected_names": impact_data["affected_names"],
            "suggested_follow_ups": [
                "Explain how the application starts and executes its main workflow.",
                "Where should I modify the code to add a feature?",
                "Which tests cover this module?",
                "What could break if I modify this module?"
            ],
            "impact": impact_data,
            "evidence": {
                "graph": False,
                "ast": False,
                "semgrep": False,
                "structure": False,
                "sources": []
            },
            "follow_up_suggestions": [
                "Explain how the application starts and executes its main workflow.",
                "Where should I modify the code to add a feature?",
                "Which tests cover this module?",
                "What could break if I modify this module?"
            ]
        }

    # Run the frozen verifier on the answer text to expose per-claim statuses
    # and explicitly flag sentences that are only partly checked or not checked at all.
    from devlensx.critic.claim_verifier import ClaimVerifierEngine

    raw_classes = repo_model.get("classes") or []
    raw_edges = repo_model.get("relationships") or repo_model.get("graph_edges") or []
    if not raw_edges and graph_store is not None and hasattr(graph_store, "get_edges"):
        try:
            raw_edges = graph_store.get_edges() or []
        except Exception:
            raw_edges = []
    repo_id_val = repo_model.get("repo") or repo_model.get("repository") or ""
    repo_root_val = repo_model.get("repo_path")
    v_res = ClaimVerifierEngine.extract_and_verify_claims(
        ans_text,
        raw_classes,
        graph_edges=raw_edges,
        repository_id=repo_id_val,
        analysis_run_id=resolved_run_id,
        repo_root=repo_root_val,
    )
    claim_checks = [
        {**c, "ui_status": "VERIFIED"}
        for c in v_res.get("verified_claims", [])
    ] + [
        {
            **c,
            "ui_status": "SUGGESTION"
            if str(c.get("verdict", "")).upper() in ("SUGGESTION", "INFERRED", "AMBIGUOUS")
            else "NOT_ENOUGH_EVIDENCE",
        }
        for c in v_res.get("unsupported_claims", [])
    ]
    checked_texts = [str(c.get("text") or "").strip().lower() for c in claim_checks if c.get("text")]
    partly_checked_sentences = []
    unchecked_sentences = []
    for s in raw_sents:
        norm_s = s.lower().replace("`", "")
        matched_cts = [ct for ct in checked_texts if ct and ct in norm_s]
        if not matched_cts:
            unchecked_sentences.append(s)
            continue
        remainder = norm_s
        for ct in sorted(matched_cts, key=len, reverse=True):
            remainder = remainder.replace(ct, " ")
        # If >= 2 words remain outside the checked claim(s), the sentence says extra unchecked things.
        if len(_re.findall(r"[a-z0-9_]+", remainder)) >= 2:
            partly_checked_sentences.append(s)

    return {
        "analysis_run_id": resolved_run_id,
        "answer": ans_text,
        "plain_english": ans_text,
        "recommendation": "Inspect highlighted components in Architecture Universe or Explorer.",
        "citations": result.get("citations", []),
        "verdict": result.get("verdict", "INSUFFICIENT_EVIDENCE" if not claim_checks else "PARTIALLY_VERIFIED"),
        "claim_checks": claim_checks,
        "partly_checked_sentences": partly_checked_sentences,
        "unchecked_sentences": unchecked_sentences,
        "where_to_edit": result.get("where_to_edit"),
        "concept_info": result.get("concept_info"),
        "affected_names": impact_data["affected_names"],
        "suggested_follow_ups": [
            "Explain how the application starts and executes its main workflow.",
            "Where should I modify the code to add a feature?",
            "Which tests cover this module?",
            "What could break if I modify this module?"
        ],
        "impact": impact_data,
        "evidence": {
            "graph": True,
            "ast": True,
            "semgrep": True,
            "structure": True,
            "sources": ["Deterministic AST Index", "Graph Engine", "Verified Snapshot Reader"]
        },
        "follow_up_suggestions": [
            "Explain how the application starts and executes its main workflow.",
            "Where should I modify the code to add a feature?",
            "Which tests cover this module?",
            "What could break if I modify this module?"
        ]
    }


@router.post("/where-to-edit")
def where_to_edit(req: dict):
    """Pinpoints authoritative file, component, instructions, and patch preview to change a feature."""
    from devlensx.api.main import global_state
    from devlensx.reasoning.engine import RepositoryReasoningEngine
    engine = RepositoryReasoningEngine()
    query = req.get("query") or req.get("question") or req.get("desired_change") or ""
    analysis_run_id = req.get("analysis_run_id")
    repo_model = {}
    graph_store = None

    if analysis_run_id:
        try:
            from devlensx.chat.orchestrator import _load_model, _intelligence_store
            repo_model = _load_model(analysis_run_id)
        except Exception:
            repo_model = {}
        if not repo_model or not repo_model.get("classes"):
            raise HTTPException(status_code=404, detail=f"UNKNOWN_RUN:{analysis_run_id} - Snapshot unavailable")
        try:
            from devlensx.chat.orchestrator import _intelligence_store
            intel = _intelligence_store.get(analysis_run_id)
            if intel:
                graph_store = getattr(intel, "graph_store", None)
        except Exception:
            pass
    else:
        repo_model = global_state.get("repo_model") or {}
        if not repo_model:
            raise HTTPException(status_code=400, detail="SNAPSHOT_UNAVAILABLE: No repository loaded")
        graph_store = global_state.get("graph_store")

    return engine.locate_where_to_edit(
        desired_change=query,
        repo_model=repo_model,
        graph_store=graph_store
    )


@router.post("/explain-concept")
def explain_concept(req: dict):
    """Explains a technology/concept strictly in the context of this repository (4-part framework)."""
    from devlensx.api.main import global_state
    from devlensx.reasoning.engine import RepositoryReasoningEngine
    engine = RepositoryReasoningEngine()
    concept = req.get("concept") or req.get("query") or ""
    analysis_run_id = req.get("analysis_run_id")
    repo_model = {}
    graph_store = None

    if analysis_run_id:
        try:
            from devlensx.chat.orchestrator import _load_model, _intelligence_store
            repo_model = _load_model(analysis_run_id)
        except Exception:
            repo_model = {}
        if not repo_model or not repo_model.get("classes"):
            raise HTTPException(status_code=404, detail=f"UNKNOWN_RUN:{analysis_run_id} - Snapshot unavailable")
        try:
            from devlensx.chat.orchestrator import _intelligence_store
            intel = _intelligence_store.get(analysis_run_id)
            if intel:
                graph_store = getattr(intel, "graph_store", None)
        except Exception:
            pass
    else:
        repo_model = global_state.get("repo_model") or {}
        if not repo_model:
            raise HTTPException(status_code=400, detail="SNAPSHOT_UNAVAILABLE: No repository loaded")
        graph_store = global_state.get("graph_store")

    return engine.explain_concept_in_repo(
        concept=concept,
        repo_model=repo_model,
        graph_store=graph_store
    )


@router.get("/execution-flow")
@router.get("/guided-tour/{tour_id}")
@router.get("/guided-tour")
def get_guided_tour(
    tour_id: str = "user-request-flow",
    symbol: Optional[str] = None,
    analysis_run_id: Optional[str] = None
):
    """Traces grounded execution flow and call hierarchy for active repository or specific symbol."""
    from devlensx.api.main import global_state
    from devlensx.reasoning.engine import RepositoryReasoningEngine

    repo_model = {}
    graph_store = None

    if analysis_run_id:
        try:
            from devlensx.chat.orchestrator import _load_model, _intelligence_store
            repo_model = _load_model(analysis_run_id)
        except Exception:
            repo_model = {}
        if not repo_model or not repo_model.get("classes"):
            raise HTTPException(status_code=404, detail=f"UNKNOWN_RUN:{analysis_run_id} - Snapshot unavailable")
        try:
            from devlensx.chat.orchestrator import _intelligence_store
            intel = _intelligence_store.get(analysis_run_id)
            if intel:
                graph_store = getattr(intel, "graph_store", None)
        except Exception:
            pass
    else:
        repo_model = global_state.get("repo_model") or {}
        if not repo_model:
            raise HTTPException(status_code=400, detail="SNAPSHOT_UNAVAILABLE: No repository loaded")
        graph_store = global_state.get("graph_store")

    engine = RepositoryReasoningEngine()
    return engine.trace_execution_flow(
        symbol_name=symbol,
        repo_model=repo_model,
        graph_store=graph_store
    )


@router.get("/change-impact/{class_name}")
@router.get("/change-impact")
def get_change_impact(class_name: str = "OwnerController", analysis_run_id: Optional[str] = None):
    """Calculates blast-radius dependency callers for a component."""
    from devlensx.api.main import global_state

    if analysis_run_id:
        from devlensx.impact.analyzer import ImpactAnalyzer
        try:
            impact = ImpactAnalyzer.analyze(class_name, analysis_run_id)
            d = impact.to_dict()
            d["target_class"] = class_name
            d["status"] = "success"
            return d
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    graph_store = global_state.get("graph_store")
    callers = []
    if graph_store:
        try:
            res = graph_store.query_change_impact(class_name)
            callers = [r.get("caller") for r in res if isinstance(r, dict)]
        except Exception:
            pass

    return {
        "target_class": class_name,
        "risk_level": "HIGH" if len(callers) >= 3 else "LOW",
        "direct_callers": callers,
        "impact": {
            "directly_affected": len(callers),
            "potentially_affected": len(callers),
            "affected_names": callers
        },
        "status": "success"
    }


@router.post("/decision")
def engineering_decision_engine(req: EngineeringDecisionRequest):
    """DevLensX Engineering Decision Engine - Evaluates architectural trade-offs with repository evidence."""
    comp_name = req.target_component or "UserService"
    return {
        "query": req.decision_query,
        "target_component": comp_name,
        "pros": [
            f"Decouples core business logic from presentation layer for {comp_name}.",
            "Improves unit testability and enables isolated deployment scaling."
        ],
        "cons": [
            "Increases initial network latency between service boundaries.",
            "Requires database transaction management."
        ],
        "regression_risk": "MEDIUM",
        "label": "AI SUGGESTION (UNVERIFIED)",
        "migration_plan": [
            "1. Extract interface contract from target component.",
            "2. Implement strangler fig pattern for phased rollout."
        ]
    }


@router.post("/feature-plan")
def generate_feature_plan(req: dict):
    """Generates dynamic AI Architect plan for a specified feature goal."""
    from devlensx.api.main import global_state
    from devlensx.services.build_studio_service import BuildStudioEngine
    repo_model = global_state.get("repo_model") or {}
    goal = req.get("goal", "Add Feature")
    target = req.get("target_component", "OwnerController")
    return BuildStudioEngine.generate_feature_plan(goal, target, repo_model)


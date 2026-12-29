"""
Phase 2 upgrade tests:
- Identifier-aware TF-IDF FAISS vector store & clean re-indexing
- Real weighted + RRF fusion in HybridContextRetriever
- ClaimVerifier qualified names, transitive BFS paths, structured triples, dual axes
- CriticAgent ast-grep fallback transparency
- ExperimentRunner real metrics, Wilson 95% CI, McNemar's test
- Production JWT_SECRET fail-closed check
"""

import importlib
import os
from unittest.mock import patch

import pytest

from devlensx.critic.claim_verifier import ClaimVerifierEngine, ClaimVerdict
from devlensx.critic.critic_engine import CriticAgent
from devlensx.evaluation.experiment_runner import (
    _compute_metrics,
    build_benchmark_claims,
    mcnemar_test,
    wilson_ci,
)
from devlensx.retrieval.hybrid_retriever import HybridContextRetriever
from devlensx.retrieval.vector_store import FAISSVectorStore, tokenize_code


def test_tokenize_code_splits_camel_and_snake():
    tokens = tokenize_code("OwnerController.find_owner_byId")
    assert "owner" in tokens
    assert "controller" in tokens
    assert "find" in tokens
    assert "id" in tokens


def test_vector_store_ranks_relevant_symbol_and_resets_cleanly():
    store = FAISSVectorStore()
    docs = [
        {"id": "1", "content": "OwnerController handles HTTP owner requests", "metadata": {"class_name": "OwnerController"}},
        {"id": "2", "content": "VetRepository persists veterinarian records", "metadata": {"class_name": "VetRepository"}},
    ]
    store.build_index(docs)
    assert store.backend_name == "tfidf-lexical-faiss"
    hits = store.search("owner http controller", top_k=2)
    assert hits[0]["metadata"]["class_name"] == "OwnerController"
    assert 0.0 <= hits[0]["score"] <= 1.0

    # Rebuild must replace, not duplicate (both vector and BM25 indexes)
    store.build_index(docs[:1])
    assert store.index.ntotal == 1
    assert len(store.search_bm25("vet")) == 0
    assert store.search_bm25("owner")[0]["metadata"]["class_name"] == "OwnerController"


def test_embedding_model_env_override_and_graph_backend_status(monkeypatch):
    monkeypatch.setenv("DEVLENSX_EMBEDDING_MODEL", "BAAI/bge-m3")
    store = FAISSVectorStore()
    assert store.model_name == "BAAI/bge-m3"
    from devlensx.graph.kuzu_store import KuzuGraphStore
    assert KuzuGraphStore.BACKEND_MAINTENANCE_STATUS == "archived-2025-10"


def test_hybrid_retriever_computes_real_fusion_and_graph_signal():
    class _StubGraph:
        def query_subgraph_triples(self, query_keyword="", max_nodes=10):
            return [{"source": "OwnerController", "target": "OwnerRepository", "type": "DEPENDS_ON"}]

    retriever = HybridContextRetriever(graph_store=_StubGraph())
    retriever.index_repository_model({
        "classes": [
            {"name": "OwnerController", "package": "pkg", "stereotype": "Controller", "file": "OwnerController.java", "methods": []},
            {"name": "OwnerRepository", "package": "pkg", "stereotype": "Repository", "file": "OwnerRepository.java", "methods": []},
            {"name": "PetValidator", "package": "pkg", "stereotype": "Validator", "file": "PetValidator.java", "methods": []},
        ]
    })
    ctx = retriever.retrieve_context("OwnerController")
    assert ctx["fusion_method"] == "weighted_linear+bm25+rrf"
    assert ctx["embedding_backend"] == "tfidf-lexical-faiss"
    assert len(ctx["bm25_results"]) >= 1
    assert ctx["bm25_results"][0]["metadata"]["class_name"] == "OwnerController"
    assert "raw_bm25" in ctx["bm25_results"][0]
    by_name = {n["class_name"]: n for n in ctx["relevant_ast_nodes"]}
    assert by_name["OwnerController"]["score_breakdown"]["exact"] == 1.0
    assert by_name["OwnerController"]["score_breakdown"]["bm25"] > 0.0
    assert by_name["OwnerController"]["score_breakdown"]["graph"] > 0.0
    assert by_name["OwnerRepository"]["score_breakdown"]["graph"] > 0.0
    assert by_name["OwnerController"]["relevance_score"] > by_name["OwnerRepository"]["relevance_score"]


def test_claim_verifier_qualified_names_and_transitive_calls():
    classes = [
        {"name": "OrderController", "file": "OrderController.java", "line_start": 1, "line_end": 20},
        {"name": "OrderService", "file": "OrderService.java", "line_start": 1, "line_end": 20},
        {"name": "OrderRepository", "file": "OrderRepository.java", "line_start": 1, "line_end": 20},
    ]
    edges = [
        {"source": "OrderController", "target": "OrderService", "type": "CALLS"},
        {"source": "OrderService", "target": "OrderRepository", "type": "CALLS"},
    ]

    # Transitive 2-hop call passes under calibrated threshold (0.65)
    res_cal = ClaimVerifierEngine.extract_and_verify_claims(
        "com.shop.OrderController calls com.shop.OrderRepository.",
        classes,
        graph_edges=edges,
        abstention_threshold=0.65,
        allow_transitive=True,
    )
    assert res_cal["verified_claims_count"] == 1
    vc = res_cal["verified_claims"][0]
    assert vc["verdict"] == ClaimVerdict.VERIFIED.value
    assert vc["grounding_status"] == "GROUNDED"
    assert vc["evidence_path"] == ["OrderController", "OrderService", "OrderRepository"]

    # Strict direct-only rejects indirect hop
    res_strict = ClaimVerifierEngine.extract_and_verify_claims(
        "OrderController calls OrderRepository.",
        classes,
        graph_edges=edges,
        abstention_threshold=0.90,
        allow_transitive=False,
    )
    assert res_strict["verified_claims_count"] == 0

    # Structured triples API
    res_struct = ClaimVerifierEngine.verify_structured_claims(
        [{"subject": "OrderController", "predicate": "CALLS", "object": "OrderService"}],
        classes,
        graph_edges=edges,
    )
    assert res_struct["verified_claims_count"] == 1

    # URM-prefixed edge IDs (e.g. java_OrderController_12) must normalize cleanly
    urm_edges = [{"source": "java_OrderController_12", "target": "OrderRepository", "type": "DEPENDS_ON"}]
    res_urm = ClaimVerifierEngine.extract_and_verify_claims(
        "OrderController depends on OrderRepository.",
        classes,
        graph_edges=urm_edges,
    )
    assert res_urm["verified_claims_count"] == 1


def test_critic_reports_ast_grep_fallback_when_semgrep_missing():
    critic = CriticAgent(None)
    model = {
        "classes": [
            {"name": "AuthService", "file": "AuthService.java", "package": "pkg", "methods": [], "fields": [], "annotations": []},
        ],
        "relationships": [],
    }
    finding = {
        "class_name": "AuthService",
        "file": "AuthService.java",
        "category": "Structural Violation",
        "evidence": {"astgrep_confirmed": True},
    }

    def _fake_which(name):
        return "C:/fake/ast-grep.cmd" if name == "ast-grep" else None

    with patch("devlensx.critic.critic_engine.shutil.which", side_effect=_fake_which):
        out = critic.verify_finding(finding, model)
    assert out["evidence_trail"]["semgrep_check"]["passed"] is True
    assert out["evidence_trail"]["semgrep_check"]["analyzer"] == "ast-grep"
    assert out["verdict"] == "VERIFIED"


def test_experiment_runner_stats_and_mutation_benchmark():
    lo, hi = wilson_ci(8, 10)
    assert 0.0 <= lo <= 0.8 <= hi <= 1.0

    m = mcnemar_test([True, False, False, False, False, False, False], [True, True, True, True, True, True, True])
    assert m["c_new_only"] == 6
    assert m["significant_0_05"] is True

    cm = _compute_metrics([True, True, False, False], [True, False, True, False])
    assert cm["confusion_matrix"] == {"tp": 1, "fp": 1, "tn": 1, "fn": 1}
    assert cm["verified_claim_precision"] == 0.5
    assert cm["supported_claim_recall"] == 0.5
    assert cm["false_rejection_rate"] == 0.5
    assert cm["unsupported_acceptance_rate"] == 0.5

    classes = [
        {"name": "A", "kind": "class", "file": "a.py"},
        {"name": "B", "kind": "class", "file": "b.py"},
        {"name": "C", "kind": "class", "file": "c.py"},
    ]
    edges = [{"source": "A", "target": "B", "type": "CALLS"}]
    claims = build_benchmark_claims("tiny", classes, edges, max_per_bucket=5, seed=7)
    assert any(c["is_true"] for c in claims)
    assert any(not c["is_true"] for c in claims)
    assert any(c["category"] == "mut_inverted_edge" for c in claims)


def test_production_jwt_secret_fails_closed(monkeypatch):
    import devlensx.core.config as cfg
    monkeypatch.setenv("DEVLENSX_ENV", "production")
    monkeypatch.delenv("JWT_SECRET", raising=False)
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        importlib.reload(cfg)
    # Restore dev mode for subsequent tests
    monkeypatch.delenv("DEVLENSX_ENV", raising=False)
    importlib.reload(cfg)


def test_glm_provider_routing_and_gitnexus_client_fail_closed(monkeypatch, tmp_path):
    from devlensx.llm import GLMProvider, get_llm_provider
    from devlensx.mcp import GitNexusClient

    monkeypatch.setenv("ZHIPU_API_KEY", "test-key-placeholder")
    provider = get_llm_provider("glm")
    assert isinstance(provider, GLMProvider)
    assert provider.model() == "glm-5.3-flash"
    assert "bigmodel.cn" in provider.base_url
    assert provider.health()["ok"] is True

    gn = GitNexusClient()
    with patch.object(GitNexusClient, "resolve_binary", return_value=None):
        assert gn.is_installed() is False
        assert gn.analyze(str(tmp_path))["status"] == "NOT_INSTALLED"
    assert gn.query(str(tmp_path), "how does auth work")["status"] == "NOT_INDEXED"
    assert gn.impact(str(tmp_path), "OwnerController")["status"] == "NOT_INDEXED"
    assert "gitnexus" in gn.mcp_config_snippet()


def test_diagram_no_synthetic_edges_and_doc_cache_uses_json(tmp_path):
    from types import SimpleNamespace
    from devlensx.understanding.diagram_generator import EvidenceDiagramGenerator
    from devlensx.understanding.documentation.cache import DocumentationCache

    syms = [
        SimpleNamespace(id="s1", name="Alpha", line_start=1, line_end=10),
        SimpleNamespace(id="s2", name="Beta", line_start=11, line_end=20),
    ]
    mermaid = EvidenceDiagramGenerator.generate_sequence_diagram(syms, [])
    assert "invoke()" not in mermaid
    assert "No verified call edges in snapshot" in mermaid

    cache = DocumentationCache(cache_dir=str(tmp_path / "doc_cache"))
    key = SimpleNamespace(repository_id="r1", analysis_run_id="a1", commit_hash="abc", to_string=lambda: "r1:a1:abc")
    cache_path = cache._get_cache_path(key)
    assert cache_path.suffix == ".json"
    entry = SimpleNamespace(cache_key=key, generated_pages={"p1": {"title": "Overview"}}, created_at=1.0)
    cache.set(entry)
    assert cache_path.exists()
    assert not list((tmp_path / "doc_cache").glob("*.pkl"))
    loaded = cache.get(key)
    assert loaded is not None


def test_api_security_headers_present():
    from fastapi.testclient import TestClient
    from devlensx.api.main import app

    client = TestClient(app)
    resp = client.get("/api/health")
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert resp.headers.get("X-Frame-Options") == "DENY"
    assert resp.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
    assert resp.headers.get("X-Request-ID")

"""
DevLensX Module 6: Query-Aware Hybrid Context Retriever & Architecture Intelligence
Fuses exact symbol matching, dense vector similarity, and bounded URM graph traversal
with query-intent classification and manifest inspection.
"""

from __future__ import annotations
import re
from typing import Dict, Any, List, Optional, Set
from devlensx.retrieval.vector_store import FAISSVectorStore


class QueryIntent:
    OVERVIEW = "OVERVIEW"
    CALL_HIERARCHY = "CALL_HIERARCHY"
    DEPENDENCY = "DEPENDENCY"
    DATA_FLOW = "DATA_FLOW"
    TESTING = "TESTING"
    SPECIFIC_SYMBOL = "SPECIFIC_SYMBOL"
    ABSENCE_CHECK = "ABSENCE_CHECK"
    GENERAL = "GENERAL"


class HybridContextRetriever:
    def __init__(self, graph_store=None):
        self.graph_store = graph_store
        self.vector_store = FAISSVectorStore()
        self.symbols_by_name: Dict[str, Dict[str, Any]] = {}
        self.manifest_data: Dict[str, Any] = {}

    def index_repository_model(self, repo_model: Dict[str, Any]):
        """Indexes class AST definitions into FAISS vector store and symbol lookup index."""
        docs = []
        self.symbols_by_name.clear()
        classes = repo_model.get("classes", [])

        for c in classes:
            name = c.get("name", "")
            if name:
                self.symbols_by_name[name.lower()] = c

            methods = c.get("methods", [])
            methods_summary = ", ".join([m.get("name", "") if isinstance(m, dict) else str(m) for m in methods if m])

            endpoints = c.get("endpoints", [])
            endpoints_summary = ", ".join([
                f"{e.get('http_annotation') or e.get('method') or e.get('http_method', 'GET')} {e.get('path') or e.get('route') or e.get('full_path', '/')}"
                if isinstance(e, dict) else str(e)
                for e in endpoints if e
            ])

            deps = c.get("injected_dependencies", [])
            deps_summary = ", ".join(deps) if isinstance(deps, list) else str(deps)

            extends_val = c.get("extends", [])
            extends_summary = ", ".join(extends_val) if isinstance(extends_val, list) else str(extends_val or "")

            implements_val = c.get("implements", [])
            implements_summary = ", ".join(implements_val) if isinstance(implements_val, list) else str(implements_val or "")

            content = (
                f"Class {name} (Stereotype: {c.get('stereotype', 'General')}, Kind: {c.get('kind', 'class')}, Package: {c.get('package', '')}). "
                f"Extends: {extends_summary}. Implements: {implements_summary}. "
                f"Injected Dependencies: {deps_summary}. "
                f"Methods: {methods_summary}. Endpoints: {endpoints_summary}."
            )
            docs.append({
                "id": f"{c.get('package', '')}.{name}",
                "content": content,
                "metadata": {
                    "class_name": name,
                    "stereotype": c.get("stereotype", ""),
                    "file": c.get("file", ""),
                    "is_test": bool(c.get("is_test") or "test" in str(c.get("stereotype", "")).lower() or "test" in str(c.get("file", "")).lower()),
                }
            })
        self.vector_store.build_index(docs)

    @staticmethod
    def classify_intent(query: str) -> str:
        """Classifies developer query into architectural intent category."""
        q = (query or "").lower()
        if any(term in q for term in ("overview", "architecture", "what does this repo", "how is this project structured", "high level", "purpose")):
            return QueryIntent.OVERVIEW
        if any(term in q for term in ("who calls", "caller", "call hierarchy", "invokes", "call graph", "execution flow")):
            return QueryIntent.CALL_HIERARCHY
        if any(term in q for term in ("depend on", "dependencies", "downstream", "upstream", "imports", "injects")):
            return QueryIntent.DEPENDENCY
        if any(term in q for term in ("data model", "entity", "database", "persistence", "repository", "sql", "storage")):
            return QueryIntent.DATA_FLOW
        if any(term in q for term in ("test", "unit test", "coverage", "verify", "fixture")):
            return QueryIntent.TESTING
        if any(term in q for term in ("does it use", "is there", "no ", "without ", "support for ")):
            return QueryIntent.ABSENCE_CHECK
        return QueryIntent.GENERAL

    def retrieve_context(
        self,
        query: str,
        top_k_graph: int = 10,
        top_k_vector: int = 5,
        top_k: Optional[int] = None,
        max_context_budget: int = 4000,
    ) -> Dict[str, Any]:
        """
        Fuses query-aware exact symbol matching, FAISS dense vector search, and bounded
        graph expansion across callers and dependencies.
        """
        if top_k is not None:
            top_k_vector = top_k
            top_k_graph = top_k

        intent = self.classify_intent(query)
        words = re.findall(r'[A-Za-z0-9_]{3,}', query)

        # 1. Exact symbol matching
        exact_matches: List[Dict[str, Any]] = []
        for w in words:
            wl = w.lower()
            if wl in self.symbols_by_name:
                c = self.symbols_by_name[wl]
                exact_matches.append({
                    "class_name": c.get("name", ""),
                    "stereotype": c.get("stereotype", ""),
                    "file": c.get("file", ""),
                    "relevance_score": 1.0,
                    "content": f"Exact AST Match: {c.get('name')}",
                    "match_type": "EXACT_SYMBOL",
                })

        # 2. Dual lexical + dense search (Okapi BM25 + FAISS vector)
        bm25_results = self.vector_store.search_bm25(query, top_k=top_k_vector)
        vector_results = self.vector_store.search(query, top_k=top_k_vector)

        # 3. Graph traversal & bounded expansion
        target_symbol = exact_matches[0]["class_name"] if exact_matches else (
            vector_results[0].get("metadata", {}).get("class_name", "") if vector_results else ""
        )

        graph_facts: List[Dict[str, Any]] = []
        if self.graph_store and target_symbol:
            try:
                if hasattr(self.graph_store, "query_subgraph_triples"):
                    graph_facts = self.graph_store.query_subgraph_triples(query_keyword=target_symbol, max_nodes=top_k_graph) or []
                elif hasattr(self.graph_store, "query_change_impact"):
                    graph_facts = self.graph_store.query_change_impact(target_symbol) or []
            except Exception:
                graph_facts = []

        # 4. Real 4-signal hybrid + RRF fusion over exact, BM25, vector, and graph signals
        #    Score = 0.5 * ExactMatch + 0.3 * VectorSim + 0.2 * GraphEdge (BM25 augments RRF rank)
        vector_by_name: Dict[str, Dict[str, Any]] = {}
        vector_rank: Dict[str, int] = {}
        for rank, vr in enumerate(vector_results, start=1):
            md = vr.get("metadata", {}) or {}
            cname = md.get("class_name", "")
            if cname and cname not in vector_by_name:
                vector_by_name[cname] = vr
                vector_rank[cname] = rank

        bm25_by_name: Dict[str, Dict[str, Any]] = {}
        bm25_rank: Dict[str, int] = {}
        for rank, br in enumerate(bm25_results, start=1):
            md = br.get("metadata", {}) or {}
            cname = md.get("class_name", "")
            if cname and cname not in bm25_by_name:
                bm25_by_name[cname] = br
                bm25_rank[cname] = rank

        exact_names: Set[str] = {em["class_name"] for em in exact_matches if em.get("class_name")}

        graph_scores: Dict[str, float] = {}
        for triple in graph_facts:
            if not isinstance(triple, dict):
                continue
            for key in ("source", "target", "subject", "object", "caller", "callee", "class_name"):
                raw_sym = triple.get(key)
                if raw_sym:
                    short_sym = str(raw_sym).split(".")[-1]
                    graph_scores[short_sym] = min(1.0, graph_scores.get(short_sym, 0.0) + 0.5)

        candidate_names: Set[str] = exact_names | set(vector_by_name.keys()) | set(bm25_by_name.keys()) | {
            g for g in graph_scores if g.lower() in self.symbols_by_name
        }

        rrf_k = 60.0
        fused_nodes: List[Dict[str, Any]] = []
        for cname in candidate_names:
            exact_sig = 1.0 if cname in exact_names else 0.0
            vr = vector_by_name.get(cname)
            br = bm25_by_name.get(cname)
            vec_sig = float(vr.get("score", 0.0)) if vr else 0.0
            bm25_sig = float(br.get("score", 0.0)) if br else 0.0
            graph_sig = float(graph_scores.get(cname, 0.0))
            weighted_score = round(0.5 * exact_sig + 0.3 * max(vec_sig, bm25_sig) + 0.2 * graph_sig, 4)

            rrf_score = 0.0
            if cname in exact_names:
                rrf_score += 1.0 / (rrf_k + 1.0)
            if cname in bm25_rank:
                rrf_score += 1.0 / (rrf_k + bm25_rank[cname])
            if cname in vector_rank:
                rrf_score += 1.0 / (rrf_k + vector_rank[cname])
            if graph_sig > 0:
                rrf_score += 1.0 / (rrf_k + 1.0)

            sym = self.symbols_by_name.get(cname.lower(), {})
            md = ((vr or br or {}).get("metadata", {}) or {})
            match_types = []
            if exact_sig > 0:
                match_types.append("EXACT_SYMBOL")
            if bm25_sig > 0:
                match_types.append("BM25_LEXICAL")
            if vec_sig > 0:
                match_types.append("VECTOR_SIMILARITY")
            if graph_sig > 0:
                match_types.append("GRAPH_NEIGHBOR")

            fused_nodes.append({
                "class_name": cname,
                "stereotype": sym.get("stereotype") or md.get("stereotype", ""),
                "file": sym.get("file") or md.get("file", ""),
                "relevance_score": weighted_score,
                "rrf_score": round(rrf_score, 6),
                "score_breakdown": {
                    "exact": exact_sig,
                    "bm25": round(bm25_sig, 4),
                    "vector": round(vec_sig, 4),
                    "graph": round(graph_sig, 4),
                },
                "content": ((vr or br or {}).get("content", "") or f"Graph/Exact AST Match: {cname}"),
                "match_type": "+".join(match_types) if match_types else "UNKNOWN",
            })

        fused_nodes.sort(key=lambda n: (n["relevance_score"], n["rrf_score"], n["class_name"]), reverse=True)
        relevant_ast_nodes = fused_nodes[:15]

        # Optional cross-encoder reranking when explicitly enabled (zero cost by default)
        import os
        reranker_used = None
        if os.getenv("DEVLENSX_ENABLE_RERANKER", "0") == "1" and len(relevant_ast_nodes) > 1:
            reranker_model = os.getenv("DEVLENSX_RERANKER_MODEL", "BAAI/bge-reranker-base")
            try:
                from sentence_transformers import CrossEncoder
                ce = CrossEncoder(reranker_model)
                pairs = [(query, n["content"]) for n in relevant_ast_nodes]
                ce_scores = ce.predict(pairs)
                for node, cs in zip(relevant_ast_nodes, ce_scores):
                    node["rerank_score"] = round(float(cs), 4)
                relevant_ast_nodes.sort(key=lambda n: n["rerank_score"], reverse=True)
                reranker_used = reranker_model
            except Exception:
                reranker_used = None

        return {
            "query": query,
            "intent": intent,
            "exact_matches_count": len(exact_matches),
            "bm25_results": bm25_results,
            "vector_results": vector_results,
            "graph_facts": graph_facts,
            "graph_evidence_triples": graph_facts,
            "relevant_ast_nodes": relevant_ast_nodes,
            "fusion_method": "weighted_linear+bm25+rrf",
            "fusion_formula": "Score = 0.5 * ExactMatch + 0.3 * max(VectorSim, BM25) + 0.2 * GraphEdge",
            "embedding_backend": self.vector_store.backend_name,
            "reranker_used": reranker_used,
            "bounded_budget_tokens": max_context_budget,
        }

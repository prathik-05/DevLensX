"""
DevLensX Module 3: FAISS Code Vector Store

Uses SentenceTransformers (all-MiniLM-L6-v2) when DEVLENSX_ENABLE_ST=1 and installed;
otherwise falls back to a deterministic identifier-aware TF-IDF vector index over FAISS
(splits camelCase/snake_case tokens instead of lossy character-ord hashing).
"""

import math
import os
import re
from collections import Counter
from typing import Dict, List
import numpy as np
import faiss

_CAMEL_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_TOKEN_RE = re.compile(r"[A-Za-z0-9]+")


def tokenize_code(text: str) -> List[str]:
    """Splits code identifiers (camelCase, snake_case, dotted paths) into lowercase tokens."""
    expanded = _CAMEL_RE.sub(" ", text or "")
    return [t.lower() for t in _TOKEN_RE.findall(expanded) if len(t) >= 2]


class FAISSVectorStore:
    def __init__(self, model_name: str = "all-MiniLM-L6-v2", dim: int = 384):
        self.model_name = os.getenv("DEVLENSX_EMBEDDING_MODEL", model_name)
        self.embedding_model = None
        self.dimension = dim
        self.backend_name = "tfidf-lexical-faiss"
        self._idf: Dict[str, float] = {}
        self._vocab: Dict[str, int] = {}
        # Okapi BM25 state (reuses tokenize_code; zero external deps)
        self._bm25_tfs: List[Counter] = []
        self._bm25_lens: List[int] = []
        self._bm25_df: Counter = Counter()
        self._bm25_avgdl: float = 0.0

        if os.getenv("DEVLENSX_ENABLE_ST", "0") == "1":
            try:
                from sentence_transformers import SentenceTransformer
                self.embedding_model = SentenceTransformer(self.model_name)
                self.dimension = self.embedding_model.get_sentence_embedding_dimension()
                self.backend_name = f"sentence-transformers:{self.model_name}"
            except Exception:
                self.embedding_model = None

        self.index = faiss.IndexFlatIP(self.dimension)
        self.documents: List[dict] = []

    def _fit_tfidf(self, text_list: List[str]) -> None:
        tokenized = [tokenize_code(t) for t in text_list]
        df: Counter = Counter()
        for toks in tokenized:
            for tok in set(toks):
                df[tok] += 1
        n = max(1, len(tokenized))
        # Sort by document frequency (descending) then token for deterministic slots.
        ordered = sorted(df.items(), key=lambda kv: (-kv[1], kv[0]))
        self._vocab = {tok: idx % self.dimension for idx, (tok, _) in enumerate(ordered)}
        self._idf = {tok: math.log((1.0 + n) / (1.0 + count)) + 1.0 for tok, count in df.items()}

    def _encode_tfidf(self, text_list: List[str]) -> np.ndarray:
        vectors = np.zeros((len(text_list), self.dimension), dtype=np.float32)
        for row_idx, text in enumerate(text_list):
            counts = Counter(tokenize_code(text))
            for tok, tf in counts.items():
                slot = self._vocab.get(tok)
                if slot is None:
                    # Signed hashing trick fallback for out-of-vocab query terms
                    slot = (sum((i + 1) * ord(c) for i, c in enumerate(tok)) % self.dimension)
                    idf = 1.0
                else:
                    idf = self._idf.get(tok, 1.0)
                vectors[row_idx, slot] += (1.0 + math.log(tf)) * idf
            norm = np.linalg.norm(vectors[row_idx])
            if norm > 0:
                vectors[row_idx] /= norm
        return vectors

    def _encode_text(self, text_list: List[str]) -> np.ndarray:
        """Encodes texts into L2-normalized vectors for inner-product (cosine) FAISS search."""
        if self.embedding_model is not None:
            embeddings = np.asarray(
                self.embedding_model.encode(text_list, show_progress_bar=False),
                dtype=np.float32,
            )
            norms = np.linalg.norm(embeddings, axis=1, keepdims=True)
            norms[norms == 0] = 1.0
            return embeddings / norms
        return self._encode_tfidf(text_list)

    def reset(self) -> None:
        self.index = faiss.IndexFlatIP(self.dimension)
        self.documents = []
        self._idf = {}
        self._vocab = {}
        self._bm25_tfs = []
        self._bm25_lens = []
        self._bm25_df = Counter()
        self._bm25_avgdl = 0.0

    def _index_bm25(self, contents: List[str]) -> None:
        for text in contents:
            toks = tokenize_code(text)
            tf = Counter(toks)
            self._bm25_tfs.append(tf)
            self._bm25_lens.append(len(toks))
            for tok in tf:
                self._bm25_df[tok] += 1
        self._bm25_avgdl = (sum(self._bm25_lens) / len(self._bm25_lens)) if self._bm25_lens else 0.0

    def search_bm25(self, query: str, top_k: int = 5, k1: float = 1.5, b: float = 0.75) -> List[dict]:
        """Exact Okapi BM25 lexical search over identifier-tokenized documents."""
        n = len(self.documents)
        if n == 0 or not self._bm25_tfs:
            return []
        q_toks = tokenize_code(query)
        if not q_toks:
            return []
        avgdl = self._bm25_avgdl or 1.0
        scored = []
        for idx, (tf, dl) in enumerate(zip(self._bm25_tfs, self._bm25_lens)):
            score = 0.0
            for tok in q_toks:
                f = tf.get(tok, 0)
                if f == 0:
                    continue
                df = self._bm25_df.get(tok, 0)
                idf = math.log(1.0 + (n - df + 0.5) / (df + 0.5))
                denom = f + k1 * (1.0 - b + b * (dl / avgdl))
                score += idf * ((f * (k1 + 1.0)) / denom)
            if score > 0.0:
                scored.append((score, idx))
        scored.sort(key=lambda x: x[0], reverse=True)
        max_s = scored[0][0] if scored else 1.0
        return [
            {
                "id": self.documents[idx].get("id"),
                "content": self.documents[idx].get("content"),
                "metadata": self.documents[idx].get("metadata"),
                "score": float(round(s / max_s, 4)),
                "raw_bm25": float(round(s, 4)),
            }
            for s, idx in scored[:top_k]
        ]

    def add_documents(self, docs):
        """
        docs: List of dicts with 'id', 'content', 'metadata'
        """
        if not docs:
            return
        contents = [doc.get("content", "") for doc in docs]
        if self.embedding_model is None and not self._vocab:
            self._fit_tfidf(contents)
        vectors = self._encode_text(contents)
        self._index_bm25(contents)

        for doc in docs:
            self.documents.append(doc)

        self.index.add(vectors)

    def build_index(self, docs):
        """Rebuilds the index cleanly from docs (avoids duplicate entries on re-index)."""
        self.reset()
        if not docs:
            return
        if self.embedding_model is None:
            self._fit_tfidf([doc.get("content", "") for doc in docs])
        self.add_documents(docs)

    def search(self, query, top_k=5):
        if self.index.ntotal == 0:
            return []
        query_vec = self._encode_text([query])
        scores, indices = self.index.search(query_vec, min(top_k, self.index.ntotal))

        results = []
        for cos_sim, idx in zip(scores[0], indices[0]):
            if 0 <= idx < len(self.documents):
                doc = self.documents[idx]
                results.append({
                    "id": doc.get("id"),
                    "content": doc.get("content"),
                    "metadata": doc.get("metadata"),
                    "score": float(max(0.0, min(1.0, cos_sim))),
                })
        return results

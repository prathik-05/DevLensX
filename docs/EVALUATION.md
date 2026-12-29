# Evaluation

## Golden Regression Suite (33 cases)
`GOLDEN_EVALUATION_DATASET.json` + `GOLDEN_EVALUATION_REPORT.json`. Categories: structural, relationship, architecture, cross-repo, adversarial (Redis/Kafka/Mongo/Kubernetes → `INSUFFICIENT_EVIDENCE`), suggestion (`AI_SUGGESTION`). Run: `python -m devlensx.evaluation.runner`.

## Real Executable A–E Ablation Benchmark
`python -m devlensx.evaluation.experiment_runner` generates `RESEARCH_EXPERIMENT_REPORT.json` with **zero hardcoded metrics** by running:
- **Condition A:** Pass-through baseline (no retrieval, no verifier)
- **Condition B:** Vector-only retrieval (`FAISSVectorStore` — `all-MiniLM-L6-v2` when `DEVLENSX_ENABLE_ST=1`, else identifier-aware TF-IDF cosine FAISS)
- **Condition C:** Hybrid retrieval (`HybridContextRetriever` weighted linear + RRF fusion)
- **Condition D:** Condition C + `ClaimVerifierEngine` (`threshold=0.90`, direct edges only)
- **Condition E:** Condition D + Calibrated Abstention (`threshold=0.65`, transitive BFS + manifest-backed negative proofs)

Reports exact confusion matrices, precision/recall/F1/FRR/UAR/balanced accuracy, Wilson 95% CIs, and paired McNemar's test p-values over real parsed repository facts + mutation-injected hallucinations (inverted edges, false inheritance, phantom symbols, absent infrastructure).

Use `--quick` for fast CI smoke checks.

## Polyglot Validation Scope
Only languages marked `VALIDATED` in `POLYGLOT_VALIDATION_MATRIX.json` (currently Java, TypeScript, Python) have end-to-end real-repository evidence. JavaScript, Go, Rust, C#, and C++ remain `VALIDATION_PENDING`.

## GitNexus / `pi-gitnexus` Interoperability
- `pi-gitnexus` is an extension for the `pi` coding agent (not installed in this environment).
- `gitnexus` (`npx gitnexus`) is conceptually complementary (Tree-sitter + graph + MCP) and can serve as an external comparative baseline alongside DevLensX's snapshot-bound `ClaimVerifier` and governance engine.

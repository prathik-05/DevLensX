---
abstract: |
  Software-engineering assistants built on large language models (LLMs)
  are increasingly tasked with reasoning over entire repositories:
  identifying which component calls which, determining cross-module
  dependencies, and verifying whether interface changes break downstream
  consumers. Such statements can be fluent yet unsupported by the
  underlying code. This paper presents **DevLensX**, a systems
  architecture that strictly separates a deterministic evidence plane
  from a probabilistic reasoning plane. Source code is parsed into a
  language-neutral Universal Repository Model (URM) of symbols and typed
  relationships, which also feeds a property graph and a vector index.
  Text produced by the language model is then checked by a deterministic
  verifier: claims of the form *subject verb object* are accepted only
  when a relationship of the matching type and direction, or a matching
  declaration, exists for those symbols. Other text is not checked and
  is not presented as verified. The same model also supports
  architectural rules, dependency-cycle detection and producer–consumer
  contract checks. We describe the design and its limits, and specify a
  frozen evaluation on three third-party repositories with two
  independent human annotators. **\[Results sentence to be added after
  annotation.\]**
author:
- S. Prathik
title: "DevLensX: An Evidence-Grounded Architecture for Repository
  Intelligence with Snapshot-Bound Verification and Architectural
  Governance"
---

# Introduction

Large language models (LLMs) are increasingly used to explain
repositories, review pull requests, generate documentation, and plan
changes. These tasks differ fundamentally from single-function code
completion because the correctness of an answer depends on the state of
an entire repository: which component calls which, which package depends
on which, and whether an interface change breaks a consumer. Fluent
generation can nonetheless be unsupported by the underlying source of
truth , and a statement such as *“class A calls method B”* is only
meaningful relative to one particular source state.

Retrieval-augmented generation and its repository-level variants supply
better context, and graph-structured retrieval can expose relations that
lexical similarity misses. Retrieval, however, only shapes what the
model sees; it does not decide whether a sentence the model produces is
true of the repository. DevLensX therefore treats repository assistance
as two distinct problems: retrieving structurally rich context, and
verifying what is said about it.

DevLensX is organized around one core invariant: **the LLM is an
interpreter and synthesizer of evidence, never the source of repository
truth**. A deterministic evidence plane parses code, builds graph and
vector representations, and records exact source spans. A reasoning
plane interprets that evidence. An independent `ClaimVerifier` then
decides which claims may be presented as `VERIFIED` for one specific
repository snapshot. This is a design and systems paper. Its
contributions are:

1.  A language-neutral **Universal Repository Model (URM)**, populated
    from Tree-sitter syntax trees for Java, Python, TypeScript and
    JavaScript, Go, Rust, C#, and C/C++, and stored jointly as an
    embedded property graph and a vector index.

2.  An evidence-bound, three-state **claim-verification boundary**
    (`VERIFIED`, `AI_SUGGESTION`, `INSUFFICIENT_EVIDENCE`) defined over
    a canonical snapshot identity:
    $(\text{repository}, \text{analysis run}, \text{commit})$.

3.  An extension of the same identity and evidence model to
    **declarative architectural rules**, three classes of dependency
    cycles, and **fail-closed producer–consumer contract verification**
    across federated repositories.

4.  A description of the implemented platform and a frozen,
    human-annotated evaluation method for the verifier.

Section <a href="#sec:implementation" data-reference-type="ref"
data-reference="sec:implementation">7</a> reports the implementation,
Section <a href="#sec:evaluation" data-reference-type="ref"
data-reference="sec:evaluation">8</a> the evaluation method and results,
and Section <a href="#sec:limitations" data-reference-type="ref"
data-reference="sec:limitations">10</a> the limitations.

# Related Work

## Retrieval-Augmented and Graph-Based Generation

Retrieval-augmented generation (RAG) combines a parametric language
model with a non-parametric retrieval component so that answers can draw
on an external, updatable knowledge source. GraphRAG builds an entity
graph from a text corpus, using an LLM to extract entities and
relations, and answers query-focused summarization questions over graph
communities. RepoCoder targets repository-level code completion with an
iterative retrieve-and-generate loop. These works improve the context
supplied to a generator. None binds the generator’s claims to a
deterministic check. DevLensX applies the graph idea to a program graph
derived from syntax rather than from LLM extraction, so that a claim can
be traced back to source locations.

## Citation-Supported Generation and Factuality

ALCE is a benchmark for LLMs that generate text with citations,
evaluating fluency, correctness, and citation quality. Self-RAG trains a
model to retrieve on demand and to critique its own output with
reflection tokens. In both, support for a statement is judged over text,
by models or by model-assisted evaluation. DevLensX has a narrower scope
and a different mechanism: it only verifies claims expressible as
relations over program entities, but it checks them against structural
facts computed by program analysis outside the model.

## Static Analysis and Architecture Rules

Code property graphs merge syntax trees, control-flow graphs, and
program-dependence graphs into one queryable structure for vulnerability
discovery. CodeQL extracts a relational representation of source code
that analysts query with a dedicated language. ArchUnit lets Java
architecture rules, such as layer constraints, package dependencies, and
cycle freedom, be written and run as tests over analyzed bytecode using
ASM. These systems analyze more deeply than the lightweight syntactic
model used here; DevLensX does not currently model data flow. Its aim is
different: a graph that is cheap to build across many languages, used to
ground LLM statements and to run architectural rules and cycle checks
over the same evidence store.

## Contract Verification

Pact implements consumer-driven contract testing: consumers record
expectations, which are then verified against the provider. DevLensX
instead derives endpoint facts statically from the URM and compares
producer and consumer snapshots under an explicit compatibility policy.
It does not replace runtime contract tests.

<div id="tab:positioning">

| **Approach**          | **Grounding artifact**             | **Treatment of model claims**                                  |
|:----------------------|:-----------------------------------|:---------------------------------------------------------------|
| RAG, GraphRAG         | Text passages; LLM-extracted graph | Retrieved as context; output unverified                        |
| RepoCoder             | Repository code chunks             | Evaluated post-hoc on completion benchmark                     |
| ALCE, Self-RAG        | Passages with citations            | Support judged over text by models / tokens                    |
| CPG, CodeQL, ArchUnit | Code graph, database, or bytecode  | No LLM claims; analyst queries or unit tests                   |
| Pact                  | Consumer & provider interactions   | No LLM claims; runtime contract tests                          |
| **DevLensX (Ours)**   | **URM graph + evidence spans**     | **Pattern-matched claims checked against typed relationships** |

Positioning of DevLensX relative to related approaches.

</div>

## Existing Systems and Limitations

Related work in repository-level code intelligence and retrieval leaves
a common gap: while structural chunking and graph retrieval improve
context richness, downstream generative models remain vulnerable to
structural hallucination unless gated by deterministic verification.
Table <a href="#tab:existing_systems" data-reference-type="ref"
data-reference="tab:existing_systems">[tab:existing_systems]</a>
summarizes key existing systems, their technologies, and their core
limitations.

<div class="table*">

| **\#** | **Title**                                                                                                               | **Technology**                                                                                 | **Limitations**                                                                                                                             | **Authors**       | **Year** |
|:------:|:------------------------------------------------------------------------------------------------------------------------|:-----------------------------------------------------------------------------------------------|:--------------------------------------------------------------------------------------------------------------------------------------------|:------------------|:--------:|
|   1    | Do Not Treat Code as Natural Language: Implications for Repository-Level Code Generation and Beyond                     | Dependency-aware structural retrieval treating code as graph-structured rather than token text | Improves retrieval structure-awareness only; does not verify generated claims against evidence — retrieval quality $\neq$ claim correctness | Le-Anh et al.     |   2026   |
|        | Effective and Efficient Context Retrieval via Partial Dependency Graph for Repository-Level Code Generation             | On-demand partial dependency graph built from a small set of entry points                      | Graph is used only to build LLM context; no verification stage checks whether the generated output matches the graph                        | Liu et al.        |   2026   |
|        | cAST: Enhancing Code Retrieval-Augmented Generation with Structural Chunking via Abstract Syntax Tree                   | AST-guided structural chunking for retrieval boundaries                                        | Improves chunk granularity only; downstream claims from the LLM remain unverified                                                           | Zhang et al.      |   2025   |
|        | Citation-Grounded Code Comprehension: Preventing LLM Hallucination Through Hybrid Retrieval and Graph-Augmented Context | Hybrid lexical + dense + graph retrieval with citations                                        | Citing a source doesn’t guarantee the asserted relationship actually exists in the graph; no deterministic pass/fail verdict                | Arafat            |   2025   |
|        | Knowledge Graph Based Repository-Level Code Generation                                                                  | Knowledge-graph-enriched context for code generation                                           | Graph enriches context only; no separate boundary distinguishing verified fact from plausible suggestion                                    | Athale & Vaddina  |   2025   |
|        | An Empirical Study of Retrieval-Augmented Code Generation: Challenges and Opportunities                                 | Empirical benchmarking of RAG across granularities and repo scales                             | A measurement study, not a system; finds inconsistent gains but proposes no verification mechanism                                          | Yang et al.       |   2025   |
|        | SWE-bench: Can Language Models Resolve Real-World GitHub Issues?                                                        | Benchmark of real-world multi-file GitHub issue resolution                                     | A benchmark only; measures end-task success, not hallucination prevention or evidence grounding                                             | Jimenez et al.    |   2024   |
|        | Self-RAG: Learning to Retrieve, Generate, and Critique through Self-Reflection                                          | Model self-critiques its own retrieval and generation via reflection tokens                    | Verification is performed by the same model that generated the claim — still probabilistic, shares generator’s blind spots                  | Asai et al.       |   2024   |
|        | Survey of Hallucination in Natural Language Generation                                                                  | Taxonomy/survey of hallucination causes and mitigation classes                                 | Descriptive only; proposes no concrete architecture or verification mechanism for code/repositories                                         | Ji et al.         |   2023   |
|        | Enabling Large Language Models to Generate Text with Citations                                                          | Citation-supported generation over text passages (ALCE)                                        | Evaluates citation attribution for prose passages, not program structure — correct citation $\neq$ a verified code relationship             | Gao et al.        |   2023   |
|        | Characterizing the Architectural Erosion Metrics: A Systematic Mapping Study                                            | Systematic survey of architectural-erosion metrics                                             | Catalogues metrics only; no automated, evidence-grounded enforcement tool                                                                   | Baabad et al.     |   2022   |

</div>

# Formal Model and Design Questions

## Snapshot Identity, Evidence, and Verdicts

A repository state is identified by a snapshot triple: $$S = (r, a, c)$$
where $r$ is the repository identifier, $a$ is the analysis-run
identifier, and $c$ is the commit hash. An evidence reference:
$$e = (S, p, l_1, l_2, \beta, h)$$ extends the snapshot with a file path
$p$, a line range $[l_1, l_2]$, a byte span $\beta$, and a content hash
$h$. A claim is an atomic proposition:
$$(\text{subject}, \text{predicate}, \text{object})$$ for example,
`(OwnerController, INJECTS, OwnerRepository)`. Names are compared by
their short form. The verifier returns one of three verdicts:

- **`VERIFIED`**: a relationship of the required type and direction (or,
  for inheritance, implementation, injection and imports, a matching
  declaration) links the subject to the object, and the subject’s file
  hash still matches when a hash was recorded.

- **`AI_SUGGESTION`**: at least one of the named symbols exists, but the
  stated relationship was not found. This label does not mean that the
  claim is likely to be true.

- **`INSUFFICIENT_EVIDENCE`**: the symbols cannot be matched, or the
  evidence fails the snapshot or hash check.

A verified claim carries file and line information when the parser
recorded it; line numbers are never invented.

## Design Invariants

- **Typed, directed evidence:** a relationship of one type never
  verifies a claim of another, and a reversed edge does not verify.

- **No silent upgrade:** indirect call paths are not accepted by
  default, and text the verifier cannot parse is never labelled
  verified.

- **Fail-closed behavior:** an unknown analysis run or a changed source
  file yields no verified verdict. When the interactive endpoint
  receives no run identifier, it uses the currently loaded run and
  returns that identifier with the answer.

- **Isolation:** federated repositories keep separate analysis state,
  and cross-repository operations name source and target snapshots.

- **Severity independent of verdict:** how bad a violation would be is
  separate from whether it is proven.

- **No silent writes:** suggestions require explicit user action;
  external tool interfaces are read-only.

## Design Questions

- How can syntax-derived program topology and dense semantic retrieval
  be combined to give an LLM structural context for repository-level
  questions?

- How can a deterministic boundary keep claims without resolvable
  evidence from being presented as verified, without treating model
  confidence as truth?

- Can one snapshot identity and evidence model support architectural
  governance and producer–consumer contract checking while preserving
  isolation and fail-closed behavior?

# DevLensX Architecture

## Polyglot Ingestion and the URM

Ingestion accepts a local folder, a Git source, or a ZIP archive.
Tree-sitter adapters build syntax trees for Java, Python, TypeScript and
JavaScript, Go, Rust, C#, and C/C++. The depth of relationship
extraction differs between languages. The URM normalizes
language-specific constructs into common entities: classes and
interfaces, methods and functions, fields and properties, dependencies
(imports, packages, includes), and calls. Every entity retains its
source location so that later evidence resolution can map it to a
physical file and range. One pipeline serves these languages.

## Dual Storage

Entities and relations are persisted in the Kùzu embedded property graph
as nodes and directed edges for imports, calls, inheritance,
implementations, and routes. In parallel, docstrings, signatures, and
implementation blocks are embedded and indexed in a FAISS vector index
for semantic discovery. An evidence store records snapshot identity and
source coordinates for parsed symbols.

## Dual-Retrieval Context Construction

For a natural-language question, the vector index proposes semantically
related code regions as entry points. The traversal engine then expands
the graph neighborhood around them: callers, callees, superclasses,
implementations, and dependencies, to a bounded depth. The LLM receives
semantic passages together with the explicit topological subgraph and
evidence references.

## ClaimVerifier

The verifier is separate from generation and uses no language model. A
regular expression extracts claims of the form *subject verb object* for
eleven verbs: *calls, invokes, depends on, uses, injects, extends,
inherits, implements, routes to, imports,* and *references*. Each verb
maps to one relationship type, which is looked up in the parser’s
relationship list in the stated direction. Sentences that do not match
the pattern, including most free-form prose, are not checked. The user
interface lists them as *Not checked*.

## Illustrative Example

*The following example is constructed for exposition and is not an
experimental result.* Asked how authentication reaches persistence, a
model might assert: (a) `AuthService.login` calls
`UserRepository.findByEmail`; (b) sessions are cached for performance;
(c) `AuthService` calls `TokenStore.purge`. Claim (a) is `VERIFIED` if
the call relationship exists in the snapshot. Sentence (b) matches no
claim pattern, so it is not checked. Claim (c) is
`INSUFFICIENT_EVIDENCE` if neither symbol can be matched, and
`AI_SUGGESTION` if `AuthService` exists without that call.

# Architectural Governance and Contract Verification

## Declarative Rule Model

A rule has a type, scope, selectors, constraint, severity, and
description. Selectors can match stereotypes, packages, names, file
prefixes, and annotations. The initial catalog is intentionally small
and explicit:

- **`ARCH-001`:** Controller-to-repository boundary bypass (layers must
  not be skipped).

- **`ARCH-002`:** Domain-to-web dependency inversion (domain entities
  must not depend on web controllers).

- **`ARCH-003`:** Dependency cycles, split into `IMPORT`, `INHERITANCE`,
  and `CALL` variants.

- **`ARCH-004`:** Required authorization annotations on configured
  secured endpoints.

## Cycle Classification

Cycles are classified separately because their meaning differs: import
cycles are module or package dependency loops, inheritance cycles are
extends or implements loops, and call-graph cycles are directed
recursive call sequences. Elementary cycles are enumerated with
Johnson’s algorithm and deduplicated by canonical rotation before
evidence resolution.

## Grounded Rule Evaluation

A governance check starts from a selected snapshot and a declared rule
set. Selectors narrow the candidate entities and edges, which the
evaluator inspects. A candidate such as a controller-to-repository
dependency is not exposed as a violation directly: it first passes
through evidence resolution, which confirms that its graph endpoints and
source locations belong to the requested snapshot. Only then may it be
reported as `VERIFIED`. The evaluator cannot assign `VERIFIED` to
itself, which keeps the policy engine from manufacturing evidence.

## Cross-Service Contract Verification

The verifier compares a producer snapshot $S_p = (r_p, a_p, c_p)$ with a
consumer snapshot $S_c = (r_c, a_c, c_c)$. It first checks workspace
association, repository membership, snapshot availability, and equality
of the requested and analyzed commits; any failure ends the check
without a verdict. Otherwise it compares endpoint shape and schema
properties under the compatibility policy in
Table <a href="#tab:contracts" data-reference-type="ref"
data-reference="tab:contracts">2</a>. Because producer and consumer
evidence remain separate, each reported fact can be attributed to one
side of the federation.

<div id="tab:contracts">

| **Contract change**                                               | **Classification** |
|:------------------------------------------------------------------|:-------------------|
| Endpoint removed; HTTP method changed                             | Breaking           |
| Required parameter added; parameter type changed                  | Breaking           |
| Response type changed; required response field removed or retyped | Breaking           |
| Enum value removed; relevant status-code contract changed         | Breaking           |
| Optional parameter added; additional non-required response field  | Non-breaking       |

Contract compatibility policy.

</div>

Findings carry a severity and, separately, a verdict (Invariant I5);
remediation is proposed but never applied automatically.

# Delivery Surfaces

The evidence model is shared by all user-facing surfaces:

- **Ask screen:** shows an answer with a status for each checked claim,
  lists unchecked sentences, and opens the source lines.

- **Documentation pages:** generated from the analysis run. They use a
  separate, simpler claim check that is not part of the evaluation in
  this paper.

- **CodeTurtle Review:** Processes a pull-request diff through snapshot
  resolution, rule guidance, LLM reasoning, candidate filtering, line
  relocation, `ClaimVerifier` verification, and suggestion-diff
  generation; suggestions remain separate from verified findings and
  require explicit user action.

- **Federated Workspaces:** Routes queries across repositories without
  merging them; each repository keeps its own URM, graph partition,
  vector index, and evidence tree.

- **Read-Only Model Context Protocol (MCP) Server:** Exposes read-only
  repository and governance tools to external IDE and agent clients. The
  server is strictly confined to the repository root and offers no
  arbitrary shell or code execution.

# Implementation and Validation Status

The backend is implemented in Python 3.13 with FastAPI, Uvicorn, and
Pydantic. Tree-sitter adapters and the URM handle parsing, Kùzu and
NetworkX provide graph storage and cycle analysis, and FAISS provides
dense retrieval. A multi-provider LLM gateway supplies synthesis. The
frontend uses React 19, TypeScript, Vite, and Mermaid for interactive
views and diagrams, and the OCR and MCP components use Tesseract,
PyMuPDF, and the official MCP SDK.

## Tests

Unit and regression tests check specified behaviour on constructed
cases, including typed and reversed relationships in the verifier. At
the time of writing a small number of tests outside the verifier’s own
suite fail. These tests are internal and say nothing about accuracy on
unseen repositories.

# Evaluation

- **RQ1:** How often does the verifier accept claims that human
  annotators judge false?

- **RQ2:** How often does it reject claims that annotators judge true?

- **RQ3:** What share of model-written sentences can it check at all?

## Frozen Verifier and Baseline

The verifier was frozen (tag `verifier-v1`, commit `1b7a0b3`) before the
evaluation claims were collected. The baseline reconstructs the authors’
earlier verifier, which accepted a claim if any relationship of any type
linked the subject to the object.

## Subjects and Claim Collection

We use three third-party repositories at fixed commits: a Java web
application (`jaygajera17/E-commerce-project-springBoot`, `5e74a46`), a
TypeScript library (`sindresorhus/ky`, `1feef4d`) and a Python library
(`pallets/click`, `fb0a8e1`). Claims were written by a local model,
`qwen2.5-coder:1.5b`. *Set A* (149 sentences, temperature 0.3) keeps all
deduplicated sentences from free-form answers. *Set B* (120 claims,
temperature 0.2) was collected after we saw how few Set A sentences
could be parsed: the prompt asks for one *subject verb object* line per
claim using the supported verbs. Only blank lines, exact duplicates and
prompt echoes were removed. The two sets are reported separately.

## Annotation

Two annotators independently label each sentence as true (1), false (0)
or not checkable (x) by reading the source, without seeing verifier
output. We report Cohen’s $\kappa$ before disagreements are resolved
jointly.

## Scoring

A sentence counts as accepted by `verifier-v1` if at least one claim in
it is verified and none is rejected or marked as a suggestion. Sentences
labelled x are excluded from accuracy measures. We report precision,
recall, F1, false rejection rate and unsupported acceptance rate with
Wilson 95% intervals, and McNemar’s test against the baseline. Each is
reported for all checkable sentences and, separately, for those that
match the claim pattern, so that parsing failures are not confused with
verification failures.

## Results

Table <a href="#tab:coverage" data-reference-type="ref"
data-reference="tab:coverage">3</a> shows parsing coverage, which does
not depend on the human labels. No Python claim in Set B matched the
pattern, so this evaluation says nothing about verification accuracy on
that Python repository for Set B.

<div id="tab:coverage">

| **Repository**    | **Set A** | **Set B** |
|:------------------|:---------:|:---------:|
| E-commerce (Java) |   13/50   |   19/40   |
| ky (TypeScript)   |   10/49   |   31/40   |
| click (Python)    |   15/50   |   0/40    |
| Total             |  38/149   |  50/120   |

Sentences matching the claim pattern, as written.

</div>

<div id="tab:results">

| **Set** | **Verifier** | **Precision** | **Recall** | **F1** | **FRR** | **UAR** |
|:--------|:-------------|:-------------:|:----------:|:------:|:-------:|:-------:|
| A       | Baseline     |       –       |     –      |   –    |    –    |    –    |
| A       | verifier-v1  |       –       |     –      |   –    |    –    |    –    |
| B       | Baseline     |       –       |     –      |   –    |    –    |    –    |
| B       | verifier-v1  |       –       |     –      |   –    |    –    |    –    |

Verification results (pending human annotation).

</div>

# Discussion

## Retrieval and Verification Decoupling

Retrieval and verification solve fundamentally different problems. Graph
and vector retrieval improve the context available to a model, but
neither determines whether a generated sentence is a repository fact. A
separate verifier also clarifies failure behavior: retrieval can be
incomplete and the model uncertain, and the label states only what the
parsed relationships support.

## Temporal Scope of Snapshots

Snapshots give claims temporal scope. *“Class A calls method B”* holds
relative to a specific source state. Binding analysis results to a
repository, run, and commit helps keep a finding from silently changing
meaning as the code evolves, and in federated checks lets producer and
consumer move independently. Likewise, the graph establishes that a
controller depends on a repository while the rule catalog decides
whether that is a violation, providing a clearer audit trail than asking
an LLM to infer both.

## Operational Trade-offs

Dual retrieval requires more infrastructure than a vector-only
assistant. A separate verification stage adds latency and implementation
effort compared with displaying the model’s answer directly. We have not
measured these costs in this study.

# Limitations and Threats to Validity

- **Narrow claim language:** only eleven verbs in a fixed word order are
  checked. Backticks and other formatting can prevent a match.

- **Parser completeness:** the verifier is only as good as the extracted
  relationships. Static parsing misses reflection, runtime injection,
  dynamic dispatch and some uses inside method bodies, so true claims
  can be rejected.

- **Name matching:** symbols are matched by short name, so different
  symbols with the same name can be confused.

- **Injection heuristic:** the Java adapter treats non-primitive
  constructor parameters as injected dependencies, which can over-count.

- **Snapshot metadata:** parsed symbols do not carry a per-symbol
  repository identifier.

- **Small evaluation:** three repositories, one small model, one
  collection run per set. Set B’s prompt was shaped by the verifier’s
  pattern and favours it.

- **Weak baseline:** the baseline is the authors’ earlier verifier, not
  an external system.

- **Graph engine:** the Kùzu project was archived in October 2025.

# Conclusion

DevLensX separates what a language model says about a repository from
what a deterministic check can confirm. Only claims that match typed
relationships extracted from the source are marked verified, and
unchecked text is shown as such. **\[Findings to be added after
annotation.\]** Future work includes a wider claim language, better
relationship extraction, and evaluation with more repositories and
models.

### Disclosure of AI Assistance

Generative AI tools were used to assist with drafting and language
editing of this manuscript. The authors reviewed and edited all content
and take full responsibility for the integrity and claims of this
publication.

<div class="thebibliography">

10

Ji, Z., Lee, N., Frieske, R., Yu, T., Su, D., Xu, Y., Ishii, E., Bang,
Y.J., Madotto, A., Fung, P.: Survey of hallucination in natural language
generation. ACM Comput. Surv. 55(12), Article 248 (2023)

Lewis, P., Perez, E., Piktus, A., Petroni, F., Karpukhin, V., Goyal, N.,
Küttler, H., Lewis, M., Yih, W., Rocktäschel, T., Riedel, S., Kiela, D.:
Retrieval-augmented generation for knowledge-intensive NLP tasks. In:
Advances in Neural Information Processing Systems 33 (NeurIPS 2020), pp.
9459–9474 (2020)

Edge, D., Trinh, H., Cheng, N., Bradley, J., Chao, A., Mody, A., Truitt,
S., Metropolitansky, D., Ness, R.O., Larson, J.: From local to global: a
graph RAG approach to query-focused summarization. arXiv:2404.16130
(2024)

Zhang, F., Chen, B., Zhang, Y., Keung, J., Liu, J., Zan, D., Mao, Y.,
Lou, J.-G., Chen, W.: RepoCoder: repository-level code completion
through iterative retrieval and generation. In: Proceedings of the 2023
Conference on Empirical Methods in Natural Language Processing (EMNLP),
pp. 2471–2484 (2023)

Gao, T., Yen, H., Yu, J., Chen, D.: Enabling large language models to
generate text with citations. In: Proceedings of the 2023 Conference on
Empirical Methods in Natural Language Processing (EMNLP), pp. 6465–6488
(2023)

Asai, A., Wu, Z., Wang, Y., Sil, A., Hajishirzi, H.: Self-RAG: learning
to retrieve, generate, and critique through self-reflection. In:
International Conference on Learning Representations (ICLR) (2024)

Yamaguchi, F., Golde, N., Arp, D., Rieck, K.: Modeling and discovering
vulnerabilities with code property graphs. In: IEEE Symposium on
Security and Privacy (S&P), pp. 590–604 (2014)

GitHub: CodeQL documentation and query language specification.
<https://codeql.github.com/docs/> (2024)

TNG Technology Consulting GmbH: ArchUnit user guide: unit testing Java
architecture. <https://www.archunit.org/> (2024)

Pact Foundation: Pact documentation: consumer-driven contract testing.
<https://docs.pact.io/> (2024)

Feng, X., Jin, G., Chen, Z., Liu, C., Salihoğlu, S.: Kùzu graph database
management system. In: Conference on Innovative Data Systems Research
(CIDR) (2023)

Johnson, D.B.: Finding all the elementary circuits of a directed graph.
SIAM J. Comput. 4(1), 77–84 (1975)

Le-Anh, M., Nguyen, H., Tran, A.K., Le Hai, N., Ngo Van, L., Bui,
N.D.Q., Le, B.: Do not treat code as natural language: implications for
repository-level code generation and beyond. Proc. ACM Softw. Eng.
3(FSE), Article FSE017 (2026)

Liu, Z., Wang, H., Jiang, Z., Liu, J., Ye, Z., Ren, X.: Effective and
efficient context retrieval via partial dependency graph for
repository-level code generation. In: Proceedings of the 41st IEEE/ACM
International Conference on Automated Software Engineering (ASE) (2026).
<https://doi.org/10.1145/3832783.3834350>

Zhang, Y., Zhao, X., Wang, Z.Z., Yang, C., Wei, J., Wu, T.: cAST:
Enhancing code retrieval-augmented generation with structural chunking
via abstract syntax tree. In: Findings of the Association for
Computational Linguistics: EMNLP 2025, pp. 8106–8116 (2025)

Arafat, J.: Citation-grounded code comprehension: preventing LLM
hallucination through hybrid retrieval and graph-augmented context.
arXiv preprint arXiv:2512.12117 (2025)

Athale, M., Vaddina, V.: Knowledge graph based repository-level code
generation. In: International Workshop on Large Language Models for Code
(LLM4Code), arXiv:2505.14394 (2025)

Yang, Z., Chen, S., Gao, C., Li, Z., Hu, X., Liu, K., Xia, X.: An
empirical study of retrieval-augmented code generation: challenges and
opportunities. arXiv preprint arXiv:2501.13742 (2025)

Jimenez, C.E., Yang, J., Wettig, A., Yao, S., Pei, K., Press, O.,
Narasimhan, K.: SWE-bench: Can language models resolve real-world GitHub
issues? In: International Conference on Learning Representations (ICLR)
(2024)

Baabad, A., Zulzalil, H., Hassan, S., Baharom, S.: Characterizing the
architectural erosion metrics: A systematic mapping study. IEEE Access
10, 22915–22940 (2022)

</div>

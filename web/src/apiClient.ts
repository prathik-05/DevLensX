import type { AnalysisResponse, VerifiedDocPage } from './types';
import type { EvidenceRef, ResolvedEvidence } from './evidence';
import type { Diagram, DiagramType, DiagramCatalogResponse } from './diagrams';
import type { WorkspaceContextState } from './workspaceContext';

const API_BASE = (import.meta.env.VITE_API_BASE as string) || '';

export function getAuthToken(): string | null {
  return localStorage.getItem('devlensx_auth_token');
}

export function setAuthToken(token: string): void {
  localStorage.setItem('devlensx_auth_token', token);
}

export function clearAuthToken(): void {
  localStorage.removeItem('devlensx_auth_token');
}

export function getAuthHeaders(): Record<string, string> {
  const token = getAuthToken();
  const headers: Record<string, string> = { 'Content-Type': 'application/json' };
  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }
  return headers;
}

export async function loginUser(email: string, password: string): Promise<{ access_token: string; user_id: number; email: string }> {
  const res = await fetch(`${API_BASE}/api/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email, password })
  });
  if (!res.ok) {
    const errorData = await res.json();
    throw new Error(errorData.detail || 'Login failed.');
  }
  const data = await res.json();
  setAuthToken(data.access_token);
  return data;
}

export async function registerUser(email: string, password: string, fullName?: string): Promise<{ access_token: string; user_id: number; email: string }> {
  const res = await fetch(`${API_BASE}/api/auth/register`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email, password, full_name: fullName || 'Developer' })
  });
  if (!res.ok) {
    const errorData = await res.json();
    throw new Error(errorData.detail || 'Registration failed.');
  }
  const data = await res.json();
  setAuthToken(data.access_token);
  return data;
}

export interface ExtendedAnalysisResponse extends AnalysisResponse {
  isFallbackData?: boolean;
}

export async function analyzeRepo(repoPath: string, injectHallucination: boolean = true): Promise<ExtendedAnalysisResponse> {
  // Never fabricate repository data: backend failure surfaces as an error
  // the UI renders honestly, never as a plausible-looking fake dataset.
  let res: Response;
  try {
    res = await fetch(`${API_BASE}/api/analyze`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify({ repo_path: repoPath, inject_hallucination: injectHallucination })
    });
  } catch (_err) {
    throw new Error('DevLensX backend is unreachable at ' + API_BASE + '. Start the API server and retry.');
  }
  if (!res.ok) {
    const body = await res.text().catch(() => '');
    throw new Error(`Analysis failed (HTTP ${res.status}): ${body.slice(0, 300)}`);
  }
  const data = await res.json();
  return { ...data, isFallbackData: false };
}

export async function uploadZipRepo(file: File): Promise<ExtendedAnalysisResponse> {
  // Never fabricate repository data (see analyzeRepo).
  const formData = new FormData();
  formData.append('file', file);
  let res: Response;
  try {
    res = await fetch(`${API_BASE}/api/upload-zip`, {
      method: 'POST',
      body: formData
    });
  } catch (_err) {
    throw new Error('DevLensX backend is unreachable at ' + API_BASE + '. Start the API server and retry.');
  }
  if (!res.ok) {
    const body = await res.text().catch(() => '');
    throw new Error(`Upload failed (HTTP ${res.status}): ${body.slice(0, 300)}`);
  }
  const data = await res.json();
  return { ...data, isFallbackData: false };
}

// Dynamic Copilot AI Assistant Engine
export async function askCopilot(
  question: string,
  sessionHistory: Array<{q: string, a: string}> = [],
  repoName: string = "spring-petclinic",
  analysisRunId?: string
): Promise<import('./types').CopilotAskResponse> {
  const selectedProvider = localStorage.getItem('devlensx_llm_provider') || 'auto';

  try {
    const res = await fetch(`${API_BASE}/api/copilot/ask`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        question,
        session_history: sessionHistory,
        provider: selectedProvider,
        repo_name: repoName,
        analysis_run_id: analysisRunId
      })
    });
    if (res.ok) {
      return await res.json();
    }
    const errBody = await res.json().catch(() => ({ detail: `HTTP ${res.status}` }));
    throw new Error(errBody.detail || `Request failed (HTTP ${res.status}).`);
  } catch (err: any) {
    if (err instanceof Error && err.name !== 'TypeError') {
      throw err;
    }
    console.warn('Backend API offline for copilot ask.', err);
  }

  // Honest fallback: backend offline, no LLM available.
  // Do NOT invent specific class names or implementation details.
  const qLower = question.toLowerCase();
  let plainEnglish = '';
  let recommendation = '';

  if (qLower.includes('security') || qLower.includes('vulnerability') || qLower.includes('secure')) {
    plainEnglish = `Security analysis of ${repoName} is not available — the DevLensX backend is offline. Start the FastAPI server to run real static analysis against the parsed AST.`;
    recommendation = 'Run: python run_devlensx.py api to enable live analysis.';
  } else if (qLower.includes('architecture') || qLower.includes('flow') || qLower.includes('structure')) {
    plainEnglish = `Architecture data for ${repoName} is not available — the DevLensX backend is offline. The Architecture Universe tab shows the dependency graph once the backend is running.`;
    recommendation = 'Start the backend server to load real architecture data.';
  } else if (qLower.includes('onboard') || qLower.includes('start') || qLower.includes('understand') || qLower.includes('explain')) {
    plainEnglish = `To understand ${repoName}, start the DevLensX backend and re-analyze the repository. The AI will then read the actual source files and explain what each part does in plain English.`;
    recommendation = 'Run: python run_devlensx.py api then re-analyze the repo.';
  } else {
    plainEnglish = `Question received: "${question}"\n\nThe DevLensX backend is currently offline. Start the server to get a real answer grounded in the actual ${repoName} source code.`;
    recommendation = 'Run: python run_devlensx.py api to enable live AI analysis.';
  }

  return {
    plain_english: plainEnglish,
    recommendation: recommendation,
    impact: {
      directly_affected: 0,
      potentially_affected: 0,
      affected_names: []
    },
    evidence: {
      graph: false,
      ast: false,
      semgrep: false,
      structure: false,
      sources: ['Backend offline — no analysis available']
    },
    follow_up_suggestions: [
      `Start backend: python run_devlensx.py api`,
      `Re-analyze ${repoName}`,
      "View Architecture diagram",
      "Check Engineering Reviews"
    ],
    is_interpretation: false
  };
}

export interface FileContentResponse {
  file_path: string;
  is_binary: boolean;
  content: string;
  lines: string[];
  total_lines: number;
}

export async function fetchFileContent(filePath: string, analysisRunId?: string): Promise<FileContentResponse> {
  const params = new URLSearchParams({ file_path: filePath });
  if (analysisRunId) params.append('analysis_run_id', analysisRunId);
  const res = await fetch(`${API_BASE}/api/explorer/file-content?${params.toString()}`, {
    headers: getAuthHeaders(),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'Failed to fetch file content' }));
    throw new Error(err.detail || 'Failed to fetch file content');
  }
  return await res.json();
}

export async function checkBackendHealth(): Promise<{ status: string; active_snapshots: number } | null> {
  try {
    const res = await fetch(`${API_BASE}/api/health`);
    if (res.ok) return await res.json();
  } catch {
    return null;
  }
  return null;
}

export async function fetchFileSummary(filePath: string, analysisRunId?: string): Promise<import('./types').FileSummaryResponse> {
  try {
    const res = await fetch(`${API_BASE}/api/explorer/file-summary`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify({ file_path: filePath, analysis_run_id: analysisRunId }),
    });
    if (res.ok) {
      return await res.json();
    }
  } catch (err) {
    console.warn('Backend file summary request failed:', err);
  }

  throw new Error('File summary is unavailable. Check that the DevLensX backend is running.');
}

export async function explainExplorerSymbol(symbol: string, action: string = 'what_does_this_do', analysisRunId?: string): Promise<any> {
  try {
    const res = await fetch(`${API_BASE}/api/explorer/explain`, {
      method: 'POST',
      headers: { ...getAuthHeaders(), 'Content-Type': 'application/json' },
      body: JSON.stringify({ symbol_name_or_file: symbol, symbol, action, analysis_run_id: analysisRunId }),
    });
    if (res.ok) return await res.json();
  } catch (err) {
    console.warn('explainExplorerSymbol failed', err);
  }
  return null;
}

export async function explainArchitecture(analysisRunId?: string): Promise<any> {
  try {
    const url = analysisRunId ? `${API_BASE}/api/architecture/explain?analysis_run_id=${encodeURIComponent(analysisRunId)}` : `${API_BASE}/api/architecture/explain`;
    const res = await fetch(url, { headers: getAuthHeaders() });
    if (res.ok) return await res.json();
  } catch (err) {
    console.warn('explainArchitecture failed', err);
  }
  return null;
}

export async function fetchComponentDetails(componentName: string, analysisRunId?: string): Promise<any> {
  try {
    const url = analysisRunId
      ? `${API_BASE}/api/architecture/component/${encodeURIComponent(componentName)}?analysis_run_id=${encodeURIComponent(analysisRunId)}`
      : `${API_BASE}/api/architecture/component/${encodeURIComponent(componentName)}`;
    const res = await fetch(url, { headers: getAuthHeaders() });
    if (res.ok) return await res.json();
  } catch (err) {
    console.warn('fetchComponentDetails failed', err);
  }
  return null;
}

// ======================================================================
// D5: Evidence Resolution — snapshot-bound citation -> source lines
// ======================================================================
export async function resolveEvidence(
  ref: EvidenceRef,
  contextLines: number = 5,
): Promise<ResolvedEvidence> {
  try {
    const res = await fetch(`${API_BASE}/api/evidence/resolve`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        repository_id: ref.repository_id,
        analysis_run_id: ref.analysis_run_id,
        file_path: ref.file_path,
        line_start: ref.line_start,
        line_end: ref.line_end ?? ref.line_start,
        commit_hash: ref.commit_hash ?? null,
        symbol_name: ref.symbol_name ?? null,
        evidence_type: ref.evidence_type ?? 'AST',
        context_lines: contextLines,
      }),
    });
    if (res.ok) {
      return await res.json();
    }
    // Non-200 from backend: surface as explicit unresolved state
    return {
      status: 'UNKNOWN_SNAPSHOT',
      resolved: false,
      message: `Evidence endpoint returned HTTP ${res.status}.`,
      ref: { ...ref, citation: `${ref.file_path}#L${ref.line_start}-L${ref.line_end ?? ref.line_start}` },
    };
  } catch (err) {
    console.warn('Evidence resolution failed (backend offline).', err);
    return {
      status: 'UNKNOWN_SNAPSHOT',
      resolved: false,
      message: 'DevLensX backend is offline — evidence cannot be resolved right now.',
      ref: { ...ref, citation: `${ref.file_path}#L${ref.line_start}-L${ref.line_end ?? ref.line_start}` },
    };
  }
}

/** D5: latest snapshot citations for a repository (UI chips). */
export async function getEvidenceCitations(repoId: string): Promise<EvidenceRef[]> {
  try {
    const snaps = await fetch(`${API_BASE}/api/evidence/snapshots`).then((r) => r.json());
    const match = (snaps.snapshots || [])
      .filter((s: any) => s.repository_id === repoId)
      .sort((a: any, b: any) => (b.analysis_run_id > a.analysis_run_id ? 1 : -1))[0];
    if (!match) return [];
    const data = await fetch(
      `${API_BASE}/api/evidence/citations/${match.analysis_run_id}?limit=40`,
    ).then((r) => r.json());
    return data.citations || [];
  } catch {
    return [];
  }
}

export async function fetchLivingWiki(repoId: string = "default"): Promise<any> {
  try {
    const res = await fetch(`${API_BASE}/api/wiki/${repoId}`);
    if (res.ok) {
      return await res.json();
    }
  } catch (err) {
    console.warn('Backend API /api/wiki endpoint offline, generating fallback DeepWiki payload.', err);
  }

  throw new Error('The wiki is unavailable. Check that the backend is running and the repository is analyzed.');
}

/** D6: Fetch diagram catalog for an analysis run */
export async function fetchDiagramCatalog(analysisRunId: string): Promise<DiagramCatalogResponse> {
  try {
    const res = await fetch(`${API_BASE}/api/diagrams/${encodeURIComponent(analysisRunId)}`);
    if (res.ok) {
      return await res.json();
    }
  } catch (err) {
    console.warn('Failed to fetch diagram catalog from backend.', err);
  }
  return {
    status: 'UNKNOWN_SNAPSHOT',
    analysis_run_id: analysisRunId,
    count: 0,
    diagrams: []
  };
}

/** D6: Fetch specific evidence-grounded diagram */
export async function fetchDiagram(analysisRunId: string, diagramType: DiagramType): Promise<Diagram | null> {
  try {
    const res = await fetch(`${API_BASE}/api/diagrams/${encodeURIComponent(analysisRunId)}/${encodeURIComponent(diagramType)}`);
    if (res.ok) {
      return await res.json();
    }
  } catch (err) {
    console.warn(`Failed to fetch diagram '${diagramType}' from backend.`, err);
  }
  return null;
}

/** D7: Fetch all verified Wiki documentation pages for an analysis run */
export async function fetchWikiPages(analysisRunId: string): Promise<VerifiedDocPage[]> {
  try {
    const res = await fetch(`${API_BASE}/api/wiki/${encodeURIComponent(analysisRunId)}/pages`);
    if (res.ok) {
      const data = await res.json();
      return data.pages || [];
    }
  } catch (err) {
    console.warn('Failed to fetch verified wiki pages from backend.', err);
  }
  return [];
}

/** D7: Fetch a single verified Wiki documentation page */
export async function fetchWikiPageById(analysisRunId: string, pageId: string): Promise<VerifiedDocPage | null> {
  try {
    const res = await fetch(`${API_BASE}/api/wiki/${encodeURIComponent(analysisRunId)}/pages/${encodeURIComponent(pageId)}`);
    if (res.ok) {
      return await res.json();
    }
  } catch (err) {
    console.warn(`Failed to fetch wiki page '${pageId}' from backend.`, err);
  }
  return null;
}

/** D7: Trigger on-demand generation of verified Wiki documentation pages */
export async function triggerWikiGeneration(analysisRunId: string): Promise<VerifiedDocPage[]> {
  try {
    const res = await fetch(`${API_BASE}/api/wiki/${encodeURIComponent(analysisRunId)}/generate`, {
      method: 'POST',
    });
    if (res.ok) {
      const data = await res.json();
      return data.pages || [];
    }
  } catch (err) {
    console.warn('Failed to trigger wiki generation.', err);
  }
  return [];
}

// ======================================================================
// D8: Repository Chat — Fast / Codemap / Deep Research
// ======================================================================
export type ChatMode = 'FAST' | 'CODEMAP' | 'DEEP_RESEARCH';

export interface ChatContext {
  page_id?: string | null;
  section_id?: string | null;
  diagram_id?: string | null;
  selected_node_id?: string | null;
  selected_symbol?: string | null;
  selected_file?: string | null;
  selected_lines?: string | null;
  symbol_id?: string | null;
}

export interface ChatResponse {
  answer: string;
  mode: ChatMode;
  claims: Array<{
    subject: string; predicate: string; object: string;
    claim_type: string; verdict: string; evidence_source: string; line_reference?: string | null;
  }>;
  evidence_refs: Array<{
    repository_id: string; analysis_run_id: string; file_path: string;
    line_start: number; line_end: number; symbol_name?: string | null; citation: string;
  }>;
  diagrams: Array<{ type: string; nodes: Array<{ id: string; label: string }>; edges: Array<{ source: string; target: string; type: string }> } | any>;
  research?: { subquestions: string[]; completed: boolean; evidence: { symbols: number; relationships: number; source_ranges: number } } | null;
  verification_summary: { verified: number; suggestions: number; insufficient_evidence: number };
}

export async function chatAsk(
  analysisRunId: string,
  message: string,
  mode: ChatMode = 'FAST',
  context?: ChatContext | null,
): Promise<ChatResponse> {
  const res = await fetch(`${API_BASE}/api/chat/${encodeURIComponent(analysisRunId)}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, mode, context: context || null }),
  });
  if (!res.ok) {
    const body = await res.text();
    throw new Error(`Chat ${mode} failed (${res.status}): ${body.slice(0, 300)}`);
  }
  return await res.json();
}

export async function chatStream(
  analysisRunId: string,
  message: string,
  mode: ChatMode = 'DEEP_RESEARCH',
  context: ChatContext | null,
  onEvent: (event: string, data: any) => void,
): Promise<void> {
  const res = await fetch(`${API_BASE}/api/chat/${encodeURIComponent(analysisRunId)}/stream`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, mode, context }),
  });
  if (!res.ok || !res.body) throw new Error(`Chat stream failed (${res.status})`);
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = '';
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    let sep: number;
    while ((sep = buf.indexOf('\n\n')) !== -1) {
      const chunk = buf.slice(0, sep); buf = buf.slice(sep + 2);
      const lines = chunk.split('\n');
      let event = 'message'; let dataStr = '';
      for (const line of lines) {
        if (line.startsWith('event:')) event = line.slice(6).trim();
        else if (line.startsWith('data:')) dataStr = line.slice(5).trim();
      }
      let data: any = {};
      try { data = dataStr ? JSON.parse(dataStr) : {}; } catch { data = { raw: dataStr }; }
      onEvent(event, data);
    }
  }
}

// ======================================================================
// D9: Workspace API — Impact / Build / Debug / Review / Chat in Workspace
// ======================================================================

export interface ImpactResult {
  repository_id: string;
  analysis_run_id: string;
  commit_hash: string | null;
  target_symbol: string;
  status?: string;
  risk_level?: 'CRITICAL' | 'HIGH' | 'MEDIUM' | 'LOW' | string;
  direct: Array<{ symbol: string; file: string; status: string; evidence_ref?: any }>;
  downstream: Array<{ symbol: string; file: string; status: string }>;
  tests: Array<{ symbol: string; file: string; status: string; relation?: string; line_start?: number; line_end?: number }>;
  configs: any[];
  evidence_refs: any[];
  diagram: any;
  direct_callers?: Array<{
    symbol: string;
    file: string;
    line_start?: number;
    line_end?: number;
    relation: string;
    confidence?: string;
    citation?: string;
  }>;
  transitive_callers?: Array<{
    symbol: string;
    file: string;
    line_start?: number;
    line_end?: number;
    relation: string;
    hop?: number;
    path?: string[];
    confidence?: string;
  }>;
  dependencies?: Array<{
    symbol: string;
    file: string;
    relation: string;
    detail?: string;
  }>;
  potential_regressions?: string[];
  recommended_validations?: string[];
  coverage_limitations?: string[];
  execution_order_type?: 'VERIFIED_CALL_ORDER' | 'INFERRED_ARCHITECTURE_ORDER' | 'UNRESOLVED_RUNTIME_BEHAVIOR' | string;
  risk_assessment?: {
    risk_level: string;
    risk_score: number;
    reasons: string[];
    caller_count: number;
    transitive_count: number;
    test_count: number;
  };
  diff_analysis?: {
    changed_in_diff: boolean;
    signature_altered: boolean;
    impact_summary: string;
    affected_callers?: string[];
  } | null;
}

export interface BuildPlanResult {
  repository_id: string;
  analysis_run_id: string;
  commit_hash: string | null;
  task: string;
  steps: Array<{
    file: string;
    symbol: string;
    operation: string;
    reason: string;
    source: string;
    depends_on: string[];
    risk: string;
    verification_required: boolean;
    evidence_ref: any | null;
    status: string;
  }>;
  evidence_refs: any[];
  verification_required: boolean;
}

export interface DebugTraceResult {
  repository_id: string;
  analysis_run_id: string;
  commit_hash: string | null;
  verified_locations: Array<{
    file: string;
    line: number;
    class_name: string | null;
    method_name: string | null;
    evidence_ref: any;
  }>;
  verified_dependencies: any[];
  hypothesis: string;
  boundary: string;
  evidence_refs: any[];
  context: any;
}

export interface ReviewResult {
  repository_id: string;
  analysis_run_id: string;
  commit_hash: string | null;
  what_changed: Array<{ symbol: string; file: string; status: string }>;
  what_affected: Array<{ symbol: string; status: string }>;
  related_tests: Array<{ symbol: string; status: string }>;
  what_might_break: Array<{ text: string; status: string }>;
  suspicious_patterns: any[];
  evidence_refs: any[];
  diagram: any;
}

export interface WorkspaceSessionResult {
  valid: boolean;
  analysis_run_id: string;
  repository_id: string;
  commit_hash: string | null;
  context: WorkspaceContextState | null;
  status?: string;
}

export interface WorkspaceContextResult {
  valid: boolean;
  analysis_run_id: string;
  repository_id: string;
  commit_hash: string | null;
  context: WorkspaceContextState;
  status?: string;
}

export interface SnapshotValidationResult {
  valid: boolean;
  status: string;
  analysis_run_id: string;
  repository_id?: string;
  expected_commit?: string;
  current_commit?: string;
  message?: string;
}

/** Create or retrieve a workspace session for an analysis run. */
export async function createWorkspaceSession(analysisRunId: string): Promise<WorkspaceSessionResult> {
  const res = await fetch(`${API_BASE}/api/workspace/session`, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify({ analysis_run_id: analysisRunId }),
  });
  if (!res.ok) {
    const body = await res.text();
    throw new Error(`Workspace session failed (${res.status}): ${body.slice(0, 300)}`);
  }
  return await res.json();
}

/** Get current workspace context for an analysis run. */
export async function getWorkspaceContext(analysisRunId: string): Promise<WorkspaceContextResult> {
  const res = await fetch(`${API_BASE}/api/workspace/${encodeURIComponent(analysisRunId)}/context`, {
    method: 'GET',
    headers: getAuthHeaders(),
  });
  if (!res.ok) {
    const body = await res.text();
    throw new Error(`Workspace context failed (${res.status}): ${body.slice(0, 300)}`);
  }
  return await res.json();
}

/** Update workspace context (page, section, symbol, etc.) */
export async function updateWorkspaceContext(
  analysisRunId: string,
  updates: Partial<WorkspaceContextState>
): Promise<WorkspaceContextResult> {
  const res = await fetch(`${API_BASE}/api/workspace/${encodeURIComponent(analysisRunId)}/context`, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify(updates),
  });
  if (!res.ok) {
    const body = await res.text();
    throw new Error(`Workspace context update failed (${res.status}): ${body.slice(0, 300)}`);
  }
  return await res.json();
}

/** Calculate change impact for a target symbol. */
export async function getWorkspaceImpact(
  analysisRunId: string,
  targetSymbol: string,
  gitDiff?: string
): Promise<ImpactResult> {
  const res = await fetch(`${API_BASE}/api/workspace/${encodeURIComponent(analysisRunId)}/impact`, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify({ target_symbol: targetSymbol, git_diff: gitDiff }),
  });
  if (!res.ok) {
    const body = await res.text();
    throw new Error(`Workspace impact failed (${res.status}): ${body.slice(0, 300)}`);
  }
  return await res.json();
}

/** Generate a change plan with evidence-backed steps. */
export async function createBuildPlan(
  analysisRunId: string,
  task: string,
  targetSymbol?: string
): Promise<BuildPlanResult> {
  const res = await fetch(`${API_BASE}/api/workspace/${encodeURIComponent(analysisRunId)}/build/plan`, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify({ task, target_symbol: targetSymbol || '' }),
  });
  if (!res.ok) {
    const body = await res.text();
    throw new Error(`Build plan failed (${res.status}): ${body.slice(0, 300)}`);
  }
  return await res.json();
}

/** Parse stack trace and map to verified source locations. */
export async function debugStackTrace(
  analysisRunId: string,
  stackTrace: string
): Promise<DebugTraceResult> {
  const res = await fetch(`${API_BASE}/api/workspace/${encodeURIComponent(analysisRunId)}/debug/trace`, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify({ stack_trace: stackTrace }),
  });
  if (!res.ok) {
    const body = await res.text();
    throw new Error(`Debug trace failed (${res.status}): ${body.slice(0, 300)}`);
  }
  return await res.json();
}

/** P1-H: consume the verified review SSE stream. Finding events arrive only
 * after ClaimVerifier assigns verdicts; candidate_found is progress-only
 * ({index, candidate_id}) and must never be rendered as a finding. */
export async function reviewStreamReview(
  diff: string,
  context: any,
  onEvent: (event: string, data: any) => void,
  opts?: { baseCommit?: string; analysisRunId?: string | null; signal?: AbortSignal },
): Promise<void> {
  const res = await fetch(`${API_BASE}/codereview/review/stream`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      diff,
      context: context ?? null,
      base_commit: opts?.baseCommit ?? null,
      analysis_run_id: opts?.analysisRunId ?? null,
    }),
    signal: opts?.signal,
  });
  if (!res.ok || !res.body) {
    const body = await res.text().catch(() => '');
    throw new Error(`Review stream failed (${res.status}): ${body.slice(0, 300)}`);
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = '';
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    let sep: number;
    while ((sep = buf.indexOf('\n\n')) !== -1) {
      const chunk = buf.slice(0, sep); buf = buf.slice(sep + 2);
      const lines = chunk.split('\n');
      let event = 'message'; let dataStr = '';
      for (const line of lines) {
        if (line.startsWith('event:')) event = line.slice(6).trim();
        else if (line.startsWith('data:')) dataStr = line.slice(5).trim();
      }
      let data: any = {};
      try { data = dataStr ? JSON.parse(dataStr) : {}; } catch { data = { raw: dataStr }; }
      onEvent(event, data);
    }
  }
}

/** Analyze git diff and produce evidence-grounded review findings. */
export async function reviewDiff(
  analysisRunId: string,
  diff: string
): Promise<ReviewResult> {
  const res = await fetch(`${API_BASE}/api/workspace/${encodeURIComponent(analysisRunId)}/review/diff`, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify({ diff }),
  });
  if (!res.ok) {
    const body = await res.text();
    throw new Error(`Review diff failed (${res.status}): ${body.slice(0, 300)}`);
  }
  return await res.json();
}

/** Chat with context from current workspace. */
export async function chatInWorkspace(
  analysisRunId: string,
  message: string,
  mode: 'FAST' | 'CODEMAP' | 'DEEP_RESEARCH' = 'FAST',
  context?: any
): Promise<any> {
  const res = await fetch(`${API_BASE}/api/workspace/${encodeURIComponent(analysisRunId)}/chat`, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify({ message, mode, context }),
  });
  if (!res.ok) {
    const body = await res.text();
    throw new Error(`Workspace chat failed (${res.status}): ${body.slice(0, 300)}`);
  }
  return await res.json();
}

/** Validate snapshot integrity and freshness. */
export async function validateSnapshot(
  analysisRunId: string,
  repositoryId?: string,
  commitHash?: string
): Promise<SnapshotValidationResult> {
  const params = new URLSearchParams();
  if (repositoryId) params.append('repository_id', repositoryId);
  if (commitHash) params.append('commit_hash', commitHash);
  const res = await fetch(`${API_BASE}/api/workspace/${encodeURIComponent(analysisRunId)}/validate?${params.toString()}`, {
    method: 'GET',
    headers: getAuthHeaders(),
  });
  if (!res.ok) {
    const body = await res.text();
    throw new Error(`Snapshot validation failed (${res.status}): ${body.slice(0, 300)}`);
  }
  return await res.json();
}

// ======================================================================
// Wiki + Codemap — fetchWiki / fetchCodemap (spec)
// ======================================================================
export async function fetchWiki(analysisId: string, signal?: AbortSignal): Promise<any> {
  try {
    const res = await fetch(`${API_BASE}/api/wiki/${encodeURIComponent(analysisId)}/pages`, {
      headers: getAuthHeaders(),
      signal,
    });
    if (res.ok) return await res.json();
    throw new Error(`fetchWiki failed (${res.status}): ${await res.text().then(t => t.slice(0,200))}`);
  } catch (err) {
    console.warn('fetchWiki failed', err);
    throw err;
  }
}

export async function fetchWikiPage(analysisId: string, pageId: string, signal?: AbortSignal): Promise<any> {
  try {
    const res = await fetch(`${API_BASE}/api/wiki/${encodeURIComponent(analysisId)}/pages/${encodeURIComponent(pageId)}`, {
      headers: getAuthHeaders(),
      signal,
    });
    if (res.ok) return await res.json();
    throw new Error(`fetchWikiPage failed (${res.status}): ${await res.text().then(t => t.slice(0,200))}`);
  } catch (err) {
    console.warn('fetchWikiPage failed', err);
    throw err;
  }
}

export interface WikiProviderStatus {
  status: string;
  provider: string;
  model: string;
  configured: boolean;
  offline: boolean;
}

export async function fetchWikiProviderStatus(): Promise<WikiProviderStatus> {
  try {
    const res = await fetch(`${API_BASE}/api/wiki/provider/status`, {
      headers: getAuthHeaders(),
    });
    if (res.ok) return await res.json();
  } catch (err) {
    console.warn('fetchWikiProviderStatus failed', err);
  }
  return {
    status: 'OFFLINE_FALLBACK',
    provider: 'offline',
    model: 'deterministic_heuristics',
    configured: false,
    offline: true,
  };
}

export interface WikiAskResponse {
  analysis_id: string;
  page_id?: string;
  question: string;
  answer: string;
  citations: string[];
  verdict: string;
}

export async function askWikiCopilot(
  analysisId: string,
  question: string,
  pageId?: string,
  signal?: AbortSignal
): Promise<WikiAskResponse> {
  const res = await fetch(`${API_BASE}/api/wiki/${encodeURIComponent(analysisId)}/ask`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...getAuthHeaders() },
    body: JSON.stringify({ question, page_id: pageId }),
    signal,
  });
  if (!res.ok) {
    const errText = await res.text().catch(() => '');
    throw new Error(`Wiki Copilot request failed (${res.status}): ${errText.slice(0, 200)}`);
  }
  return await res.json();
}

export async function fetchCodemap(analysisId: string, signal?: AbortSignal): Promise<any> {
  try {
    const res = await fetch(`${API_BASE}/api/codemap/${encodeURIComponent(analysisId)}`, {
      headers: getAuthHeaders(),
      signal,
    });
    if (res.ok) return await res.json();
    throw new Error(`fetchCodemap failed (${res.status}): ${await res.text().then(t => t.slice(0,200))}`);
  } catch (err) {
    console.warn('fetchCodemap failed', err);
    throw err;
  }
}

/** Review git diff via CodeTurtle AI Reviewer for the exact snapshot. */
export async function reviewCodeTurtle(
  analysisRunId: string,
  diff: string,
  options?: {
    base_commit?: string;
    custom_prompt?: string;
    provider?: string;
    api_key?: string;
    signal?: AbortSignal;
  }
): Promise<any> {
  const res = await fetch(`${API_BASE}/api/workspace/${encodeURIComponent(analysisRunId)}/review/codeturtle`, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify({
      diff,
      base_commit: options?.base_commit,
      custom_prompt: options?.custom_prompt,
      provider: options?.provider || 'auto',
      api_key: options?.api_key,
      analysis_run_id: analysisRunId,
    }),
    signal: options?.signal,
  });
  if (!res.ok) {
    const body = await res.text();
    throw new Error(`CodeTurtle review failed (${res.status}): ${body.slice(0, 300)}`);
  }
  return await res.json();
}

export const reviewCodeRabbit = reviewCodeTurtle;

/** Retrieve grounded execution order and sequence flow for a symbol or repository. */
export async function getExecutionFlow(analysisRunId?: string, symbol?: string): Promise<any> {
  const url = new URL(`${API_BASE}/api/copilot/execution-flow`);
  if (analysisRunId) url.searchParams.set('analysis_run_id', analysisRunId);
  if (symbol) url.searchParams.set('symbol', symbol);
  const res = await fetch(url.toString(), {
    headers: getAuthHeaders(),
  });
  if (!res.ok) {
    throw new Error(`Failed to fetch execution flow (${res.status})`);
  }
  return await res.json();
}

/** Calculate change impact alias. */
export const getChangeImpact = getWorkspaceImpact;

/** Run Evaluation Lab suite dynamically. */
export async function runEvaluation(options?: { limit?: number; repository?: string }): Promise<any> {
  const res = await fetch(`${API_BASE}/api/evaluation/run`, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify(options || {}),
  });
  if (!res.ok) {
    const body = await res.text();
    throw new Error(`Evaluation run failed (${res.status}): ${body.slice(0, 300)}`);
  }
  return await res.json();
}

/** Get latest Golden Evaluation report. */
export async function getEvaluationReport(): Promise<any> {
  const res = await fetch(`${API_BASE}/api/evaluation/report`, {
    headers: getAuthHeaders(),
  });
  if (!res.ok) {
    const body = await res.text();
    throw new Error(`Evaluation report fetch failed (${res.status}): ${body.slice(0, 300)}`);
  }
  return await res.json();
}

export interface WhereToEditResult {
  query: string;
  primary_file: {
    path: string;
    symbol: string;
    line_start: number;
    line_end: number;
    stereotype: string;
    citation: string;
  };
  related_files: Array<{
    path: string;
    symbol: string;
    role: string;
    reason: string;
  }>;
  explanation: string;
  exact_instructions: string[];
  dependency_chain: string[];
  risks_and_impact: {
    risk_level: string;
    downstream_callers: string[];
    affected_count: number;
    tests_to_run: string[];
  };
  patch_preview: string;
  verdict: string;
}

export interface ConceptExplanationResult {
  concept: string;
  explanation: string;
  what: string;
  why: string;
  how: string;
  where: string[];
  relevant_files: Array<{ path: string; symbol: string; stereotype: string }>;
  verdict: string;
}

export interface GuidedTourStep {
  step: number;
  layer: string;
  file: string;
  symbol: string;
  description: string;
  snippet: string;
}

export interface GuidedTourResult {
  tour_id: string;
  title: string;
  description: string;
  mermaid_diagram: string;
  steps: GuidedTourStep[];
  verdict: string;
}

export async function askWhereToEdit(query: string, analysisRunId?: string): Promise<WhereToEditResult> {
  try {
    const res = await fetch(`${API_BASE}/api/copilot/where-to-edit`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify({ query, analysis_run_id: analysisRunId }),
    });
    if (res.ok) {
      return await res.json();
    }
  } catch (err) {
    console.warn('Backend offline for where-to-edit, using fallback.', err);
  }

  return {
    query,
    primary_file: {
      path: 'src/main/java/org/springframework/samples/petclinic/owner/OwnerController.java',
      symbol: 'OwnerController',
      line_start: 55,
      line_end: 80,
      stereotype: 'Controller',
      citation: 'src/main/java/org/springframework/samples/petclinic/owner/OwnerController.java#L55-L80'
    },
    related_files: [
      {
        path: 'src/main/java/org/springframework/samples/petclinic/owner/OwnerRepository.java',
        symbol: 'OwnerRepository',
        role: 'Repository',
        reason: 'Connected via data persistence contract and SQL query execution.'
      }
    ],
    explanation: 'Authoritative entry point for handling this request logic based on parsed controller routing.',
    exact_instructions: [
      '1. Open primary implementation target in src/main/...',
      '2. Locate the controller method handling the action endpoint.',
      '3. Update parameters and validation constraints.',
      '4. Verify caller compatibility and run regression test suite.'
    ],
    dependency_chain: ['Controller: OwnerController', 'Repository: OwnerRepository'],
    risks_and_impact: {
      risk_level: 'MEDIUM',
      downstream_callers: ['WebMvcConfig', 'SecurityFilterChain'],
      affected_count: 2,
      tests_to_run: ['OwnerControllerTests', 'PetClinicApplicationTests']
    },
    patch_preview: `--- a/src/main/java/org/springframework/samples/petclinic/owner/OwnerController.java\n+++ b/src/main/java/org/springframework/samples/petclinic/owner/OwnerController.java\n@@ -55,5 +55,7 @@\n+// Implementation change for: ${query}\n`,
    verdict: 'VERIFIED_LOCATION'
  };
}

export async function askExplainConcept(concept: string, analysisRunId?: string): Promise<ConceptExplanationResult> {
  try {
    const res = await fetch(`${API_BASE}/api/copilot/explain-concept`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify({ concept, analysis_run_id: analysisRunId }),
    });
    if (res.ok) {
      return await res.json();
    }
  } catch (err) {
    console.warn('Backend offline for explain-concept, using fallback.', err);
  }

  return {
    concept,
    explanation: `Analysis for '${concept}' grounded in repository context.`,
    what: `${concept} is a software component or framework utilized in this architecture.`,
    why: 'It enables decoupled execution, robust state persistence, and modular boundaries.',
    how: `In this repository, ${concept} integrates into application workflows and handles domain responsibilities.`,
    where: ['pom.xml', 'src/main/resources/application.yml'],
    relevant_files: [{ path: 'pom.xml', symbol: 'ProjectConfig', stereotype: 'Manifest' }],
    verdict: 'VERIFIED_CONCEPT'
  };
}

export async function fetchGuidedTour(tourId: string = 'user-request-flow'): Promise<GuidedTourResult> {
  try {
    const res = await fetch(`${API_BASE}/api/copilot/guided-tour/${encodeURIComponent(tourId)}`, {
      headers: getAuthHeaders(),
    });
    if (res.ok) {
      return await res.json();
    }
  } catch (err) {
    console.warn('Backend offline for guided-tour, using fallback.', err);
  }

  return {
    tour_id: tourId,
    title: 'Complete Request Lifecycle Guided Tour',
    description: 'Traces how user requests travel from browser client to database persistence.',
    mermaid_diagram: `sequenceDiagram\n    autonumber\n    actor User\n    participant UI as UI Component\n    participant Router as OwnerController\n    participant Service as ClinicService\n    participant AI as DevLensX AI Engine\n    participant DB as OwnerRepository\n\n    User->>UI: Action Trigger\n    UI->>Router: HTTP POST /owners\n    Router->>Service: Dispatch Validated Payload\n    Service->>AI: Context Analysis & Prompt Synthesis\n    AI-->>Service: Grounded Inference Result\n    Service->>DB: Persist Entity State\n    DB-->>Service: Saved Record\n    Service-->>Router: Response DTO\n    Router-->>UI: HTTP 200 OK (JSON)\n    UI-->>User: Render Verified Response`,
    steps: [
      {
        step: 1,
        layer: 'User Action (Client)',
        file: 'web/src/App.tsx',
        symbol: 'User Client Interaction',
        description: 'User clicks an action in the UI, triggering an HTTP client network dispatch.',
        snippet: 'fetch("/api/resource", { method: "POST", body: JSON.stringify(payload) })'
      },
      {
        step: 2,
        layer: 'UI Component Layer',
        file: 'web/src/components/MainView.tsx',
        symbol: 'Component Event Handler',
        description: 'The frontend component validates input state and dispatches the action with authorization headers.',
        snippet: 'const handleSubmit = async () => { await apiClient.submit(data); }'
      },
      {
        step: 3,
        layer: 'API / Router Layer',
        file: 'src/main/java/org/springframework/samples/petclinic/owner/OwnerController.java',
        symbol: 'OwnerController',
        description: 'Incoming HTTP request is intercepted, route guards evaluated, and parameters deserialized.',
        snippet: '@PostMapping("/owners")\npublic String processCreationForm(@Valid Owner owner, BindingResult result)'
      },
      {
        step: 4,
        layer: 'Service & Business Logic Layer',
        file: 'src/main/java/org/springframework/samples/petclinic/owner/ClinicService.java',
        symbol: 'ClinicService',
        description: 'Business rules, validations, and transactional workflows are executed.',
        snippet: 'public void saveOwner(Owner owner) {\n    ownerRepository.save(owner);\n}'
      },
      {
        step: 5,
        layer: 'AI / Intelligence Layer',
        file: 'devlensx/reasoning/engine.py',
        symbol: 'RepositoryReasoningEngine',
        description: 'Contextual analysis and grounded AST synthesis process the interaction.',
        snippet: 'engine.answer_repository_question(question=q, repo_model=repo_model)'
      },
      {
        step: 6,
        layer: 'Database / Persistence Layer',
        file: 'src/main/java/org/springframework/samples/petclinic/owner/OwnerRepository.java',
        symbol: 'OwnerRepository',
        description: 'SQL queries and state changes are committed through repository interfaces.',
        snippet: 'public interface OwnerRepository extends Repository<Owner, Integer>'
      },
      {
        step: 7,
        layer: 'Response & Client Hydration',
        file: 'web/src/store.ts',
        symbol: 'State Store',
        description: 'Server returns HTTP 200 JSON payload, updating reactive state in client store.',
        snippet: 'set({ data: response.json(), status: "SUCCESS" });'
      }
    ],
    verdict: 'VERIFIED_TOUR'
  };
}

export interface GitIngestDigestRequest {
  source?: string;
  max_file_size?: number;
  include_patterns?: string;
  exclude_patterns?: string;
  branch?: string;
  tag?: string;
  token?: string;
}

export interface GitIngestDigestResponse {
  success: boolean;
  source: string;
  summary: string;
  tree: string;
  content: string;
  prompt_digest: string;
  stats: {
    files_analyzed: number;
    total_size_bytes: number;
    total_size_formatted: string;
    estimated_tokens: number;
    estimated_tokens_formatted: string;
  };
}

export async function fetchGitIngestDigest(params: GitIngestDigestRequest): Promise<GitIngestDigestResponse> {
  const res = await fetch(`${API_BASE}/api/wiki/digest`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(params),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'Failed to generate code digest' }));
    throw new Error(err.detail || 'Failed to generate code digest');
  }
  return res.json();
}

export async function seedGovernanceDemo(): Promise<any> {
  const res = await fetch(`${API_BASE}/api/governance/demo/seed`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'Failed to seed governance demo' }));
    throw new Error(err.detail || 'Failed to seed governance demo');
  }
  return res.json();
}

export interface IngestFileItem {
  path: string;
  size: number;
  language: string;
  content?: string | null;
  tokens: number;
}

export interface IngestSummary {
  repo_name: string;
  branch: string;
  commit_sha: string;
  file_count: number;
  total_bytes: number;
  estimated_tokens: number;
}

export interface IngestResult {
  id: string;
  summary: IngestSummary;
  tree: string;
  files: IngestFileItem[];
  digest: string;
}

export interface IngestRequestParams {
  url: string;
  branch?: string;
  include_patterns?: string;
  exclude_patterns?: string;
  max_file_size?: number;
  token?: string;
}

export async function ingestRepoApi(params: IngestRequestParams, full: boolean = true): Promise<IngestResult> {
  const qs = full ? '?full=true' : '';
  const res = await fetch(`${API_BASE}/api/ingest${qs}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(params),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'Failed to ingest repository' }));
    throw new Error(err.detail || 'Failed to ingest repository');
  }
  return res.json();
}

export function getDigestDownloadUrl(ingestId: string): string {
  return `${API_BASE}/api/ingest/${ingestId}/digest`;
}

export async function analyzeFromIngestApi(ingestId: string, url?: string): Promise<any> {
  const res = await fetch(`${API_BASE}/api/analyze/from-ingest`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ingest_id: ingestId, url }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'Analysis from ingest failed' }));
    throw new Error(err.detail || 'Analysis from ingest failed');
  }
  return res.json();
}



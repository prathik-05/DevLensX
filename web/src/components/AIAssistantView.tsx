import React, { useState } from 'react';
import {
  Search,
  AlertTriangle,
  Send,
  CornerDownRight,
  ShieldCheck,
  MinusCircle,
  Layers,
  HelpCircle,
  Cpu,
  FileCode
} from 'lucide-react';
import { useAppStore } from '../store';
import {
  askCopilot,
  askWhereToEdit,
  askExplainConcept,
  getChangeImpact,
  resolveEvidence
} from '../apiClient';
import type {
  WhereToEditResult,
  ConceptExplanationResult
} from '../apiClient';
import type { AskClaimCheck } from '../types';
import { SourceViewer, useEvidenceResolver } from './SourceViewer';

type AssistantTab = 'ask' | 'where-to-edit' | 'explain' | 'blast-radius';

interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  analysisRunId?: string;
  citations?: string[];
  verdict?: string;
  verificationNotice?: string;
  claimChecks?: AskClaimCheck[];
  partlyCheckedSentences?: string[];
  uncheckedSentences?: string[];
  error?: boolean;
  timestamp: string;
}

const CLAIM_STATUS_META: Record<
  AskClaimCheck['ui_status'],
  { label: string; className: string; icon: 'check' | 'tilde' | 'alert' }
> = {
  VERIFIED: {
    label: 'Verified',
    className: 'bg-emerald-50 text-emerald-800 border-emerald-300 dark:bg-emerald-950/50 dark:text-emerald-300 dark:border-emerald-700',
    icon: 'check',
  },
  SUGGESTION: {
    label: 'Suggestion',
    className: 'bg-amber-50 text-amber-800 border-amber-300 dark:bg-amber-950/50 dark:text-amber-300 dark:border-amber-700',
    icon: 'tilde',
  },
  NOT_ENOUGH_EVIDENCE: {
    label: 'Not enough evidence',
    className: 'bg-rose-50 text-rose-800 border-rose-300 dark:bg-rose-950/50 dark:text-rose-300 dark:border-rose-700',
    icon: 'alert',
  },
};

const starterQuestions = [
  'What is this repository about?',
  'Which files handle incoming requests?',
  'How are the main modules connected?',
  'Where is the data layer defined?'
];

const whereToEditPresets = [
  'Change the login button styling and click handler',
  'Add email notification on owner registration',
  'Add rate limiting to REST API endpoints',
  'Store user profile avatar in S3 or local disk',
  'Validate phone number format in Pet form'
];

const conceptPresets = ['Gemini', 'GPT', 'RAG', 'FAISS', 'Postgres', 'Spring', 'Redis', 'Docker'];

const renderAssistantMessage = (content: string, onCitationClick?: (cite: string) => void) => {
  const lines = (content || '').split('\n');
  const elements: React.ReactNode[] = [];
  let inCode = false;
  let codeBuffer: string[] = [];

  const formatInline = (text: string) => {
    const parts = text.split(/(`[^`]+`|\*\*[^*]+\*\*|\[[^\]]+\]\([^)]*\))/g);
    return parts.map((part, idx) => {
      if (part.startsWith('`') && part.endsWith('`')) {
        let codeText = part.slice(1, -1);
        codeText = codeText.replace(/\s*(?:thr|throw|thro)$/i, '').trim();
        return <code key={idx} className="px-1.5 py-0.5 bg-neutral-100 dark:bg-zinc-800 rounded font-mono text-[11px] text-zinc-800 dark:text-zinc-200">{codeText}</code>;
      }
      if (part.startsWith('**') && part.endsWith('**')) {
        return <strong key={idx} className="font-semibold text-neutral-900 dark:text-white">{part.slice(2, -2)}</strong>;
      }
      const linkMatch = part.match(/^\[(.*?)\]\((.*?)\)$/);
      if (linkMatch) {
        const label = linkMatch[1];
        const rawTarget = linkMatch[2] || label;
        const targetCitation = label.includes('.java') || label.includes('.py') || label.includes('.ts') || label.includes('#L') ? label : (rawTarget || label);
        return (
          <button
            key={idx}
            type="button"
            onClick={() => onCitationClick?.(targetCitation)}
            className="inline-flex items-center gap-1 px-1.5 py-0.5 mx-0.5 rounded font-mono text-[10px] bg-sky-50 hover:bg-sky-100 dark:bg-sky-950/60 dark:hover:bg-sky-900/60 text-sky-700 dark:text-sky-300 border border-sky-300 dark:border-sky-800 transition-colors cursor-pointer"
            title={`Inspect verified source: ${label}`}
          >
            📍 {label}
          </button>
        );
      }
      return part;
    });
  };

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (line.trim().startsWith('```')) {
      if (inCode) {
        elements.push(
          <pre key={`code-${i}`} className="p-2.5 my-2 bg-neutral-900 text-neutral-100 rounded text-[11px] font-mono overflow-x-auto">
            {codeBuffer.join('\n')}
          </pre>
        );
        codeBuffer = [];
        inCode = false;
      } else {
        inCode = true;
      }
      continue;
    }
    if (inCode) {
      codeBuffer.push(line);
      continue;
    }
    if (line.startsWith('### ')) {
      elements.push(<h4 key={`h4-${i}`} className="font-bold text-xs mt-3 mb-1 text-neutral-900 dark:text-zinc-100">{formatInline(line.slice(4))}</h4>);
    } else if (line.startsWith('## ')) {
      elements.push(<h3 key={`h3-${i}`} className="font-bold text-sm mt-3 mb-1 text-neutral-900 dark:text-zinc-100">{formatInline(line.slice(3))}</h3>);
    } else if (line.startsWith('# ')) {
      elements.push(<h2 key={`h2-${i}`} className="font-bold text-sm mt-4 mb-1.5 text-neutral-900 dark:text-zinc-100">{formatInline(line.slice(2))}</h2>);
    } else if (line.trim().startsWith('- ') || line.trim().startsWith('* ')) {
      elements.push(
        <div key={`li-${i}`} className="flex items-start gap-1.5 my-0.5 pl-2 text-neutral-700 dark:text-zinc-300">
          <span className="text-neutral-400 dark:text-zinc-500">•</span>
          <span>{formatInline(line.trim().slice(2))}</span>
        </div>
      );
    } else if (line.trim() === '') {
      elements.push(<div key={`sp-${i}`} className="h-1.5" />);
    } else {
      elements.push(<p key={`p-${i}`} className="my-1 text-neutral-800 dark:text-zinc-200">{formatInline(line)}</p>);
    }
  }

  if (inCode && codeBuffer.length > 0) {
    elements.push(
      <pre key="code-end" className="p-2.5 my-2 bg-neutral-900 text-neutral-100 rounded text-[11px] font-mono overflow-x-auto">
        {codeBuffer.join('\n')}
      </pre>
    );
  }

  return elements;
};

export const AIAssistantView: React.FC = () => {
  const { repoPath, analysisData, analysisId } = useAppStore();
  const repoName = analysisData?.repository || repoPath || 'Repository';

  const [activeTab, setActiveTab] = useState<AssistantTab>('ask');

  // 1. Ask Repository State
  const { evidence, setEvidence, loading: resolvingSource, setLoading: setResolvingSource } = useEvidenceResolver();

  const handleOpenCitation = async (rawCitation: string, messageRunId?: string) => {
    if (!rawCitation || resolvingSource) return;
    setResolvingSource(true);
    setEvidenceError(null);
    const cleaned = rawCitation.replace(/^📍\s*/, '').trim();
    setActiveCitation(cleaned);
    const match = cleaned.match(/^([^#]+)(?:#L?(\d+)(?:-L?(\d+))?)?/);
    const filePath = match ? match[1] : cleaned;
    const lineStart = match && match[2] ? parseInt(match[2], 10) : 1;
    const lineEnd = match && match[3] ? parseInt(match[3], 10) : lineStart + 20;

    const effectiveRunId = messageRunId || analysisId || analysisData?.analysis_run_id || '';
    const effectiveRepo = analysisData?.repository || repoPath || 'Repository';
    if (!effectiveRunId) {
      setEvidence(null);
      setEvidenceError('Analyze a repository first to open source lines.');
      setResolvingSource(false);
      return;
    }

    try {
      const ref = {
        repository_id: effectiveRepo,
        analysis_run_id: effectiveRunId,
        file_path: filePath,
        line_start: lineStart,
        line_end: lineEnd,
        symbol_name: filePath.split('/').pop() || '',
        evidence_type: 'AST' as const,
      };
      const resolved = await resolveEvidence(ref);
      setEvidence(resolved);
    } catch (err: any) {
      setEvidence(null);
      setEvidenceError(err?.message || 'Could not load source evidence from the backend.');
    } finally {
      setResolvingSource(false);
    }
  };
  const [messages, setMessages] = useState<ChatMessage[]>([
    {
      id: 'welcome',
      role: 'assistant',
      content: `Ask a question about **${repoName}**. Each checked claim gets a status label (Verified, Suggestion, or Not enough evidence). Sentences the verifier could not check are marked **Not checked**.`,
      timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    }
  ]);
  const [evidenceError, setEvidenceError] = useState<string | null>(null);
  const [activeCitation, setActiveCitation] = useState<string | null>(null);
  const [inputValue, setInputValue] = useState('');
  const [isAsking, setIsAsking] = useState(false);

  // 2. Where Should I Edit State
  const [editQuery, setEditQuery] = useState('');
  const [editResult, setEditResult] = useState<WhereToEditResult | null>(null);
  const [isLocating, setIsLocating] = useState(false);

  // 3. Concept State
  const [conceptQuery, setConceptQuery] = useState('');
  const [conceptResult, setConceptResult] = useState<ConceptExplanationResult | null>(null);
  const [isExplaining, setIsExplaining] = useState(false);

  // 4. Blast Radius State
  const [targetClass, setTargetClass] = useState('OwnerController');
  const [blastResult, setBlastResult] = useState<any>(null);
  const [isCalculatingBlast, setIsCalculatingBlast] = useState(false);

  // Handle Ask Send
  const handleAskSubmit = async (queryText?: string) => {
    const q = (queryText || inputValue).trim();
    if (!q || isAsking) return;

    const userMsg: ChatMessage = {
      id: `user-${Date.now()}`,
      role: 'user',
      content: q,
      timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    };

    setMessages(prev => [...prev, userMsg]);
    if (!queryText) setInputValue('');
    setIsAsking(true);

    try {
      const history = messages.map(m => ({ q: m.role === 'user' ? m.content : '', a: m.role === 'assistant' ? m.content : '' }));
      const res = await askCopilot(q, history, repoName, analysisId || undefined);

      const resolvedRunId = res.analysis_run_id || '';
      const assistantMsg: ChatMessage = {
        id: `asst-${Date.now()}`,
        role: 'assistant',
        content: res.plain_english || 'No response returned.',
        analysisRunId: resolvedRunId,
        citations: resolvedRunId ? (res.citations || []) : [],
        verdict: res.verdict,
        verificationNotice: resolvedRunId ? res.verification_notice : (res.verification_notice || 'Analyze a repository first'),
        claimChecks: resolvedRunId ? (res.claim_checks || []) : [],
        partlyCheckedSentences: resolvedRunId ? (res.partly_checked_sentences || []) : [],
        uncheckedSentences: res.unchecked_sentences || [],
        timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
      };

      setMessages(prev => [...prev, assistantMsg]);
    } catch (err: any) {
      setMessages(prev => [
        ...prev,
        {
          id: `err-${Date.now()}`,
          role: 'assistant',
          content: err.message || 'Could not reach the backend to answer this question.',
          error: true,
          timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
        }
      ]);
    } finally {
      setIsAsking(false);
    }
  };

  // Handle Where Should I Edit
  const handleLocateEdit = async (queryToRun?: string) => {
    const q = (queryToRun || editQuery).trim();
    if (!q || isLocating) return;
    setIsLocating(true);
    try {
      const runId = analysisId || analysisData?.analysis_run_id;
      const res = await askWhereToEdit(q, runId);
      setEditResult(res);
    } catch (err) {
      console.error(err);
    } finally {
      setIsLocating(false);
    }
  };

  // Handle Explain Concept
  const handleExplain = async (conceptToRun?: string) => {
    const c = (conceptToRun || conceptQuery).trim();
    if (!c || isExplaining) return;
    setIsExplaining(true);
    try {
      const runId = analysisId || analysisData?.analysis_run_id;
      const res = await askExplainConcept(c, runId);
      setConceptResult(res);
    } catch (err) {
      console.error(err);
    } finally {
      setIsExplaining(false);
    }
  };

  // Handle Blast Radius
  const handleCalculateBlast = async () => {
    if (!targetClass.trim() || isCalculatingBlast) return;
    setIsCalculatingBlast(true);
    try {
      const res = await getChangeImpact(analysisData?.analysis_run_id || 'latest', targetClass.trim());
      setBlastResult(res);
    } catch (err) {
      console.error(err);
    } finally {
      setIsCalculatingBlast(false);
    }
  };

  return (
    <div className="max-w-7xl mx-auto space-y-6 pb-12 font-mono">
      {/* Header */}
      <div className="border border-black dark:border-[#26272e] bg-white dark:bg-[#121316] p-6 shadow-sm dark:shadow-none rounded-sm">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div>
            <div className="flex items-center gap-2 mb-1">
              <span className="text-[10px] font-bold uppercase tracking-widest px-2 py-0.5 border border-black dark:border-zinc-700 bg-black dark:bg-zinc-800 text-white dark:text-zinc-200 rounded-sm">
                INTELLIGENCE HUB
              </span>
              <span className="text-xs font-bold text-neutral-500 dark:text-zinc-400 uppercase tracking-wider">
                {repoName}
              </span>
            </div>
            <h1 className="text-2xl font-black uppercase tracking-tight text-black dark:text-zinc-100">
              AI Repository Intelligence & Copilot
            </h1>
            <p className="text-xs text-neutral-600 dark:text-zinc-400 mt-1 font-sans">
              Combines ChatGPT/Claude for codebase deep-dive with precise "Where Should I Edit" pinpointing and verified citations.
            </p>
          </div>

          {/* Tab Selection */}
          <div className="flex flex-wrap gap-1.5 p-1.5 border border-black/20 dark:border-zinc-800 bg-neutral-100 dark:bg-[#18191f] rounded">
            <button
              onClick={() => setActiveTab('ask')}
              className={`px-3.5 py-1.5 text-xs font-bold uppercase transition-all rounded ${
                activeTab === 'ask'
                  ? 'bg-blue-600 text-white shadow-sm border border-blue-500'
                  : 'bg-transparent text-neutral-600 dark:text-zinc-400 hover:bg-neutral-200 dark:hover:bg-zinc-800'
              }`}
            >
              Ask Repository
            </button>
            <button
              onClick={() => setActiveTab('where-to-edit')}
              className={`px-3.5 py-1.5 text-xs font-bold uppercase transition-all rounded ${
                activeTab === 'where-to-edit'
                  ? 'bg-blue-600 text-white shadow-sm border border-blue-500'
                  : 'bg-transparent text-neutral-600 dark:text-zinc-400 hover:bg-neutral-200 dark:hover:bg-zinc-800'
              }`}
            >
              Where Should I Edit?
            </button>
            <button
              onClick={() => setActiveTab('explain')}
              className={`px-3.5 py-1.5 text-xs font-bold uppercase transition-all rounded ${
                activeTab === 'explain'
                  ? 'bg-blue-600 text-white shadow-sm border border-blue-500'
                  : 'bg-transparent text-neutral-600 dark:text-zinc-400 hover:bg-neutral-200 dark:hover:bg-zinc-800'
              }`}
            >
              Explain Concepts
            </button>
            <button
              onClick={() => setActiveTab('blast-radius')}
              className={`px-3.5 py-1.5 text-xs font-bold uppercase transition-all rounded ${
                activeTab === 'blast-radius'
                  ? 'bg-blue-600 text-white shadow-sm border border-blue-500'
                  : 'bg-transparent text-neutral-600 dark:text-zinc-400 hover:bg-neutral-200 dark:hover:bg-zinc-800'
              }`}
            >
              Change Impact
            </button>
          </div>
        </div>
      </div>

      {/* TAB 1: ASK REPOSITORY (Answer left, Source Evidence right) */}
      {activeTab === 'ask' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 font-sans">
          {/* LEFT: Question input, Answer, Per-claim statuses & Unchecked sentences */}
          <div className="lg:col-span-7 flex flex-col gap-4 min-w-0">
            <div className="border border-zinc-200 dark:border-zinc-800 bg-white dark:bg-[#121316] rounded-lg flex flex-col min-h-[540px] max-h-[calc(100vh-220px)]">
              {/* Input bar at top for one clear primary action */}
              <div className="p-4 border-b border-zinc-200 dark:border-zinc-800 bg-zinc-50 dark:bg-[#16171d] rounded-t-lg">
                <form
                  onSubmit={e => {
                    e.preventDefault();
                    handleAskSubmit();
                  }}
                  className="flex gap-2"
                >
                  <input
                    type="text"
                    value={inputValue}
                    onChange={e => setInputValue(e.target.value)}
                    placeholder={`Ask about ${repoName}...`}
                    aria-label="Ask a question about this repository"
                    disabled={isAsking}
                    className="flex-1 px-3.5 py-2.5 text-sm border border-zinc-300 dark:border-zinc-700 bg-white dark:bg-[#0e0f12] text-zinc-900 dark:text-zinc-100 placeholder:text-zinc-400 focus:outline-none focus:ring-2 focus:ring-indigo-500 rounded-md"
                  />
                  <button
                    type="submit"
                    disabled={isAsking || !inputValue.trim()}
                    className="px-5 py-2.5 bg-indigo-600 hover:bg-indigo-500 text-white text-sm font-medium disabled:opacity-40 transition-colors flex items-center gap-1.5 rounded-md focus:outline-none focus:ring-2 focus:ring-indigo-400"
                  >
                    <Send className="w-4 h-4" />
                    <span>Ask</span>
                  </button>
                </form>

                {messages.length <= 1 && (
                  <div className="flex flex-wrap gap-2 mt-3">
                    {starterQuestions.map((q, idx) => (
                      <button
                        key={idx}
                        type="button"
                        onClick={() => {
                          setInputValue(q);
                          handleAskSubmit(q);
                        }}
                        className="px-3 py-1.5 text-xs border border-zinc-200 dark:border-zinc-700 bg-white dark:bg-[#121316] hover:bg-zinc-100 dark:hover:bg-zinc-800 text-zinc-700 dark:text-zinc-300 rounded-md transition-colors focus:outline-none focus:ring-2 focus:ring-indigo-500"
                      >
                        {q}
                      </button>
                    ))}
                  </div>
                )}
              </div>

              {/* Conversation & Claim Verification Stream */}
              <div className="flex-1 overflow-y-auto p-4 space-y-5">
                {messages.map(msg => (
                  <article
                    key={msg.id}
                    className={`rounded-lg border p-4 ${
                      msg.role === 'user'
                        ? 'border-indigo-200 dark:border-indigo-900 bg-indigo-50/50 dark:bg-indigo-950/20 ml-8'
                        : msg.error
                        ? 'border-rose-300 dark:border-rose-800 bg-rose-50/60 dark:bg-rose-950/20'
                        : 'border-zinc-200 dark:border-zinc-800 bg-white dark:bg-[#16171d]'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2 mb-2">
                      <span className="text-xs font-semibold text-zinc-600 dark:text-zinc-400">
                        {msg.role === 'user' ? 'You' : 'Answer'}
                      </span>
                      <span className="text-xs text-zinc-400 dark:text-zinc-500">{msg.timestamp}</span>
                    </div>

                    <div className="text-sm leading-relaxed text-zinc-900 dark:text-zinc-100">
                      {msg.role === 'user' ? (
                        <p className="whitespace-pre-wrap">{msg.content}</p>
                      ) : (
                        renderAssistantMessage(msg.content, (cite) => handleOpenCitation(cite, msg.analysisRunId))
                      )}
                    </div>

                    {/* Per-claim verification statuses */}
                    {msg.role === 'assistant' && !msg.error && msg.id !== 'welcome' && (
                      <div className="mt-4 pt-3 border-t border-zinc-200 dark:border-zinc-800 space-y-3">
                        {!msg.analysisRunId ? (
                          <div className="rounded-md border border-amber-300 dark:border-amber-800 bg-amber-50 dark:bg-amber-950/30 px-3 py-2 text-xs text-amber-800 dark:text-amber-200 flex items-center gap-2">
                            <AlertTriangle className="w-4 h-4 shrink-0" aria-hidden="true" />
                            <span>{msg.verificationNotice || 'Analyze a repository first'}</span>
                          </div>
                        ) : (
                          <div>
                            <h3 className="text-xs font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400 mb-2">
                              Checked claims ({msg.claimChecks?.length || 0})
                            </h3>
                            {msg.claimChecks && msg.claimChecks.length > 0 ? (
                              <ul className="space-y-2">
                                {msg.claimChecks.map((claim, ci) => {
                                  const meta = CLAIM_STATUS_META[claim.ui_status];
                                  const refTarget = claim.line_reference || claim.file_path || '';
                                  return (
                                    <li
                                      key={claim.claim_id || ci}
                                      className="rounded-md border border-zinc-200 dark:border-zinc-800 bg-zinc-50 dark:bg-[#121316] p-3"
                                    >
                                      <div className="flex flex-wrap items-center justify-between gap-2">
                                        <span className={`inline-flex items-center gap-1.5 text-xs font-medium px-2 py-0.5 rounded border ${meta.className}`}>
                                          {meta.icon === 'check' && <ShieldCheck className="w-3.5 h-3.5" aria-hidden="true" />}
                                          {meta.icon === 'tilde' && <HelpCircle className="w-3.5 h-3.5" aria-hidden="true" />}
                                          {meta.icon === 'alert' && <AlertTriangle className="w-3.5 h-3.5" aria-hidden="true" />}
                                          <span>{meta.label}</span>
                                        </span>
                                        {refTarget && (
                                          <button
                                            type="button"
                                            onClick={() => handleOpenCitation(refTarget, msg.analysisRunId)}
                                            title={refTarget}
                                            className="max-w-full min-w-0 text-left break-all text-xs font-mono text-indigo-600 dark:text-indigo-400 hover:underline focus:outline-none focus:ring-2 focus:ring-indigo-500 rounded"
                                          >
                                            {refTarget.split('/').pop() || refTarget}
                                          </button>
                                        )}
                                      </div>
                                      <p className="text-sm text-zinc-800 dark:text-zinc-200 mt-1.5">
                                        {claim.text}
                                      </p>
                                      {claim.reason && (
                                        <p className="text-xs text-zinc-600 dark:text-zinc-400 mt-1">
                                          {claim.reason}
                                        </p>
                                      )}
                                    </li>
                                  );
                                })}
                              </ul>
                            ) : (
                              <p className="text-xs text-zinc-500 dark:text-zinc-400 flex items-center gap-1.5">
                                <MinusCircle className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
                                <span>No checkable relationship claims were matched in this answer.</span>
                              </p>
                            )}
                          </div>
                        )}

                        {/* Sentences containing a checked claim plus extra unchecked details */}
                        {msg.partlyCheckedSentences && msg.partlyCheckedSentences.length > 0 && (
                          <div>
                            <h3 className="text-xs font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400 mb-2">
                              Partly checked ({msg.partlyCheckedSentences.length})
                            </h3>
                            <ul className="space-y-1.5">
                              {msg.partlyCheckedSentences.map((sent, si) => (
                                <li
                                  key={si}
                                  className="flex items-start gap-2 text-xs text-zinc-700 dark:text-zinc-300 rounded-md border border-dashed border-amber-400/70 dark:border-amber-700 px-3 py-2"
                                >
                                  <span className="inline-flex items-center gap-1 shrink-0 px-1.5 py-0.5 rounded bg-amber-50 dark:bg-amber-950/50 text-amber-800 dark:text-amber-300 font-medium border border-amber-300 dark:border-amber-700">
                                    <HelpCircle className="w-3 h-3" aria-hidden="true" />
                                    Partly checked
                                  </span>
                                  <span className="leading-relaxed">{sent}</span>
                                </li>
                              ))}
                            </ul>
                          </div>
                        )}

                        {/* Sentences explicitly NOT checked by the verifier */}
                        {msg.uncheckedSentences && msg.uncheckedSentences.length > 0 && (
                          <div>
                            <h3 className="text-xs font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400 mb-2">
                              Not checked ({msg.uncheckedSentences.length})
                            </h3>
                            <ul className="space-y-1.5">
                              {msg.uncheckedSentences.map((sent, si) => (
                                <li
                                  key={si}
                                  className="flex items-start gap-2 text-xs text-zinc-600 dark:text-zinc-400 rounded-md border border-dashed border-zinc-300 dark:border-zinc-700 px-3 py-2"
                                >
                                  <span className="inline-flex items-center gap-1 shrink-0 px-1.5 py-0.5 rounded bg-zinc-100 dark:bg-zinc-800 text-zinc-600 dark:text-zinc-300 font-medium border border-zinc-300 dark:border-zinc-700">
                                    <MinusCircle className="w-3 h-3" aria-hidden="true" />
                                    Not checked
                                  </span>
                                  <span className="leading-relaxed">{sent}</span>
                                </li>
                              ))}
                            </ul>
                          </div>
                        )}

                        {/* Source citations */}
                        {msg.citations && msg.citations.length > 0 && (
                          <div>
                            <h3 className="text-xs font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400 mb-2">
                              Citations
                            </h3>
                            <div className="flex flex-wrap gap-2">
                              {msg.citations.map((cite, i) => (
                                <button
                                  key={i}
                                  type="button"
                                  onClick={() => handleOpenCitation(cite, msg.analysisRunId)}
                                  title={cite}
                                  className={`max-w-full min-w-0 text-left break-all text-xs font-mono px-2.5 py-1 rounded border transition-colors focus:outline-none focus:ring-2 focus:ring-indigo-500 ${
                                    activeCitation === cite.replace(/^📍\s*/, '').trim()
                                      ? 'border-indigo-500 bg-indigo-50 text-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-200'
                                      : 'border-zinc-300 dark:border-zinc-700 bg-white dark:bg-[#121316] text-zinc-700 dark:text-zinc-300 hover:bg-zinc-100 dark:hover:bg-zinc-800'
                                  }`}
                                >
                                  {cite.replace(/^📍\s*/, '').split('/').pop() || cite}
                                </button>
                              ))}
                            </div>
                          </div>
                        )}
                      </div>
                    )}
                  </article>
                ))}

                {isAsking && (
                  <div className="flex items-center gap-2.5 p-3 rounded-lg border border-indigo-200 dark:border-indigo-800 bg-indigo-50/40 dark:bg-indigo-950/20 text-indigo-900 dark:text-indigo-200 text-sm w-fit">
                    <div className="flex space-x-1">
                      <div className="w-2 h-2 bg-indigo-500 rounded-full animate-bounce [animation-delay:-0.3s]"></div>
                      <div className="w-2 h-2 bg-indigo-500 rounded-full animate-bounce [animation-delay:-0.15s]"></div>
                      <div className="w-2 h-2 bg-indigo-500 rounded-full animate-bounce"></div>
                    </div>
                    <span>Searching repository and checking claims...</span>
                  </div>
                )}
              </div>
            </div>
          </div>

          {/* RIGHT: Always-visible Source Evidence panel */}
          <aside
            aria-label="Source evidence"
            className="lg:col-span-5 min-w-0"
          >
            <div className="lg:sticky lg:top-6 border border-zinc-200 dark:border-zinc-800 bg-white dark:bg-[#121316] rounded-lg overflow-hidden min-h-[320px] flex flex-col">
              <div className="px-4 py-3 border-b border-zinc-200 dark:border-zinc-800 bg-zinc-50 dark:bg-[#16171d] flex items-center justify-between gap-2">
                <div className="flex items-center gap-2 min-w-0">
                  <FileCode className="w-4 h-4 text-indigo-500 shrink-0" aria-hidden="true" />
                  <h2 className="text-sm font-semibold text-zinc-900 dark:text-zinc-100 truncate">
                    Source Evidence
                  </h2>
                </div>
                {activeCitation && (
                  <span className="text-xs font-mono text-zinc-500 dark:text-zinc-400 truncate max-w-[60%]">
                    {activeCitation}
                  </span>
                )}
              </div>

              <div className="p-4 flex-1 flex flex-col gap-3">
                {resolvingSource && (
                  <div className="p-4 rounded-md border border-zinc-200 dark:border-zinc-800 text-sm text-zinc-600 dark:text-zinc-400">
                    Loading source lines...
                  </div>
                )}

                {evidenceError && !resolvingSource && (
                  <div
                    role="alert"
                    className="p-4 rounded-md border border-rose-300 dark:border-rose-800 bg-rose-50 dark:bg-rose-950/30 text-sm text-rose-800 dark:text-rose-200"
                  >
                    {evidenceError}
                  </div>
                )}

                {evidence && !resolvingSource && (
                  <SourceViewer evidence={evidence} onClose={() => { setEvidence(null); setActiveCitation(null); }} />
                )}

                {!evidence && !resolvingSource && !evidenceError && (
                  <div className="flex-1 flex flex-col items-center justify-center text-center p-6 text-zinc-500 dark:text-zinc-400 space-y-2">
                    <FileCode className="w-8 h-8 opacity-40" aria-hidden="true" />
                    <p className="text-sm font-medium text-zinc-700 dark:text-zinc-300">
                      No source selected
                    </p>
                    <p className="text-xs max-w-xs leading-relaxed">
                      Click any citation or checked claim on the left to inspect its exact source lines beside the answer.
                    </p>
                  </div>
                )}

                {/* Status Legend */}
                <div className="pt-3 border-t border-zinc-200 dark:border-zinc-800 flex flex-wrap gap-2 text-xs">
                  <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded border ${CLAIM_STATUS_META.VERIFIED.className}`}>
                    <ShieldCheck className="w-3 h-3" aria-hidden="true" />
                    Verified
                  </span>
                  <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded border ${CLAIM_STATUS_META.SUGGESTION.className}`}>
                    <HelpCircle className="w-3 h-3" aria-hidden="true" />
                    Suggestion
                  </span>
                  <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded border ${CLAIM_STATUS_META.NOT_ENOUGH_EVIDENCE.className}`}>
                    <AlertTriangle className="w-3 h-3" aria-hidden="true" />
                    Not enough evidence
                  </span>
                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded border border-amber-300 dark:border-amber-700 bg-amber-50 dark:bg-amber-950/50 text-amber-800 dark:text-amber-300">
                    <HelpCircle className="w-3 h-3" aria-hidden="true" />
                    Partly checked
                  </span>
                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded border border-zinc-300 dark:border-zinc-700 bg-zinc-100 dark:bg-zinc-800 text-zinc-600 dark:text-zinc-300">
                    <MinusCircle className="w-3 h-3" aria-hidden="true" />
                    Not checked
                  </span>
                </div>
              </div>
            </div>
          </aside>
        </div>
      )}

      {/* TAB 2: WHERE SHOULD I EDIT? */}
      {activeTab === 'where-to-edit' && (
        <div className="space-y-6">
          {/* Query Box */}
          <div className="border border-black dark:border-[#26272e] bg-white dark:bg-[#121316] p-6 shadow-sm dark:shadow-none rounded-sm">
            <h2 className="text-sm font-bold uppercase tracking-wider text-black dark:text-zinc-100 mb-2 flex items-center gap-2">
              <Search className="w-4 h-4 text-zinc-700 dark:text-zinc-300" />
              <span>Feature & Bug Localization Engine</span>
            </h2>
            <p className="text-xs font-sans text-neutral-600 dark:text-zinc-400 mb-4">
              Describe what feature you want to add or modify. DevLensX analyzes routing, controllers, services, repositories, and UI files to pinpoint the exact primary file, related components, step-by-step instructions, and patch preview.
            </p>

            <form
              onSubmit={e => {
                e.preventDefault();
                handleLocateEdit();
              }}
              className="flex gap-2 mb-4"
            >
              <input
                type="text"
                value={editQuery}
                onChange={e => setEditQuery(e.target.value)}
                placeholder="e.g., I want to change the login button action, or Add email alert on checkout..."
                disabled={isLocating}
                className="flex-1 px-4 py-2.5 text-xs border border-black/30 dark:border-zinc-700 bg-white dark:bg-[#0e0f12] text-black dark:text-zinc-100 placeholder:text-neutral-400 dark:placeholder:text-zinc-500 focus:outline-none focus:border-black dark:focus:border-zinc-500 shadow-sm dark:shadow-none rounded-sm"
              />
              <button
                type="submit"
                disabled={isLocating || !editQuery.trim()}
                className="px-6 py-2.5 border border-indigo-700 dark:border-indigo-500 bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-bold uppercase disabled:opacity-40 shadow-sm dark:shadow-none active:translate-x-[1px] active:translate-y-[1px] transition-all rounded-sm flex items-center gap-1.5"
              >
                <Search className="w-3.5 h-3.5" />
                <span>{isLocating ? 'Locating...' : 'Locate Code'}</span>
              </button>
            </form>

            <div className="flex flex-wrap gap-1.5 items-center">
              <span className="text-[10px] font-bold uppercase tracking-wider text-neutral-500 dark:text-zinc-400 mr-1">
                Sample Scenarios:
              </span>
              {whereToEditPresets.map((preset, i) => (
                <button
                  key={i}
                  onClick={() => {
                    setEditQuery(preset);
                    handleLocateEdit(preset);
                  }}
                  className="text-[11px] font-sans px-2 py-1 border border-black/20 dark:border-zinc-800 bg-neutral-50 dark:bg-[#16171d] hover:bg-neutral-200 dark:hover:bg-zinc-800 text-black dark:text-zinc-300 transition-colors rounded-sm"
                >
                  {preset}
                </button>
              ))}
            </div>
          </div>

          {/* Results Display */}
          {editResult && (
            <div className="space-y-6">
              {/* Primary File Card */}
              <div className="border border-black dark:border-[#26272e] bg-white dark:bg-[#121316] p-6 shadow-sm dark:shadow-none rounded-sm">
                <div className="flex flex-col md:flex-row md:items-center justify-between gap-2 pb-4 border-b border-black/20 dark:border-zinc-800">
                  <div>
                    <span className="text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 border border-black dark:border-zinc-700 bg-black dark:bg-zinc-800 text-white dark:text-zinc-200 mr-2 rounded-sm">
                      AUTHORITATIVE PRIMARY FILE
                    </span>
                    <span className="text-xs font-bold uppercase text-neutral-500 dark:text-zinc-400">
                      Stereotype: {editResult.primary_file.stereotype}
                    </span>
                    <button
                      type="button"
                      onClick={() => handleOpenCitation(editResult.primary_file.citation || `${editResult.primary_file.path}#L${editResult.primary_file.line_start}-L${editResult.primary_file.line_end}`)}
                      className="text-lg font-bold text-sky-700 dark:text-sky-400 hover:underline mt-1 font-mono text-left flex items-center gap-1.5 cursor-pointer"
                      title="Inspect primary file in source viewer"
                    >
                      <FileCode className="w-4 h-4 text-sky-500 shrink-0" />
                      <span>{editResult.primary_file.path}</span>
                    </button>
                  </div>
                  <div className="text-right">
                    <span className="text-xs font-bold px-2 py-1 border border-black/20 dark:border-zinc-700 bg-neutral-100 dark:bg-[#181920] text-black dark:text-zinc-300 rounded-sm">
                      Lines {editResult.primary_file.line_start} - {editResult.primary_file.line_end}
                    </span>
                  </div>
                </div>

                {/* Inline Source Viewer for Where Should I Edit */}
                {evidence && activeTab === 'where-to-edit' && (
                  <div className="mt-4 p-3 border border-black/20 dark:border-zinc-800 bg-neutral-900 rounded-sm">
                    <SourceViewer evidence={evidence} onClose={() => setEvidence(null)} />
                  </div>
                )}

                <div className="mt-4 space-y-4 font-sans text-xs">
                  <div>
                    <h4 className="font-bold uppercase tracking-wider text-black dark:text-zinc-100 font-mono text-[11px] mb-1">
                      Why modify this component?
                    </h4>
                    <p className="text-neutral-700 dark:text-zinc-300 leading-relaxed">{editResult.explanation}</p>
                  </div>

                  {/* Exact Steps */}
                  <div>
                    <h4 className="font-bold uppercase tracking-wider text-black dark:text-zinc-100 font-mono text-[11px] mb-2">
                      Step-by-Step Implementation Instructions
                    </h4>
                    <div className="space-y-1.5">
                      {editResult.exact_instructions.map((step, idx) => (
                        <div
                          key={idx}
                          className="p-2 border border-black/20 dark:border-zinc-800 bg-neutral-50 dark:bg-[#16171d] flex items-start gap-2 rounded-sm"
                        >
                          <CornerDownRight className="w-3.5 h-3.5 flex-shrink-0 mt-0.5 text-neutral-500 dark:text-zinc-400" />
                          <span className="text-neutral-800 dark:text-zinc-200">{step}</span>
                        </div>
                      ))}
                    </div>
                  </div>

                  {/* Dependency Chain & Risks */}
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-2">
                    <div className="border border-black/20 dark:border-zinc-800 p-3 bg-neutral-50 dark:bg-[#16171d] rounded-sm">
                      <h5 className="font-bold uppercase tracking-wider font-mono text-[10px] text-black dark:text-zinc-100 mb-2 flex items-center gap-1.5">
                        <Layers className="w-3.5 h-3.5 text-zinc-600 dark:text-zinc-400" />
                        <span>Dependency Call Chain</span>
                      </h5>
                      <div className="space-y-1">
                        {editResult.dependency_chain.map((chain, i) => (
                          <div key={i} className="text-[11px] font-mono text-neutral-700 dark:text-zinc-300">
                            {i > 0 ? '→ ' : ''}{chain}
                          </div>
                        ))}
                      </div>
                    </div>

                    <div className="border border-black/20 dark:border-zinc-800 p-3 bg-neutral-50 dark:bg-[#16171d] rounded-sm">
                      <h5 className="font-bold uppercase tracking-wider font-mono text-[10px] text-black dark:text-zinc-100 mb-2 flex items-center gap-1.5">
                        <AlertTriangle className="w-3.5 h-3.5 text-zinc-600 dark:text-zinc-400" />
                        <span>Risk & Downstream Blast Radius</span>
                      </h5>
                      <div className="text-[11px] space-y-1 text-neutral-700 dark:text-zinc-300 font-mono">
                        <div>Risk Level: <span className="font-bold">{editResult.risks_and_impact.risk_level}</span></div>
                        <div>Affected Callers: {editResult.risks_and_impact.downstream_callers.join(', ') || 'Self-contained'}</div>
                        <div>Tests to Run: {editResult.risks_and_impact.tests_to_run.join(', ')}</div>
                      </div>
                    </div>
                  </div>

                  {/* Related Files */}
                  {editResult.related_files.length > 0 && (
                    <div>
                      <h4 className="font-bold uppercase tracking-wider text-black dark:text-zinc-100 font-mono text-[11px] mb-2">
                        Related Files to Inspect & Update
                      </h4>
                      <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                        {editResult.related_files.map((rf, idx) => (
                          <div
                            key={idx}
                            onClick={() => handleOpenCitation(rf.path)}
                            className="p-2 border border-black/20 dark:border-zinc-800 bg-white dark:bg-[#16171d] rounded-sm cursor-pointer hover:border-sky-500 transition-colors"
                            title={`Inspect ${rf.path}`}
                          >
                            <div className="font-mono font-bold text-xs text-sky-700 dark:text-sky-300 flex items-center gap-1">
                              <span>📍</span>
                              <span className="truncate">{rf.path}</span>
                            </div>
                            <div className="text-[10px] font-mono text-neutral-500 dark:text-zinc-400 uppercase">{rf.symbol} ({rf.role})</div>
                            <div className="text-[11px] text-neutral-600 dark:text-zinc-400 mt-1">{rf.reason}</div>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* Patch Preview */}
                  {editResult.patch_preview && (
                    <div>
                      <h4 className="font-bold uppercase tracking-wider text-black dark:text-zinc-100 font-mono text-[11px] mb-1">
                        Suggested Unified Diff Patch Preview
                      </h4>
                      <pre className="p-3 border border-black/20 dark:border-zinc-800 bg-neutral-950 text-zinc-100 font-mono text-xs overflow-x-auto rounded-sm leading-relaxed">
                        {editResult.patch_preview.split('\n').map((l, idx) => {
                          if (l.startsWith('+') && !l.startsWith('+++')) {
                            return <div key={idx} className="text-emerald-400 bg-emerald-950/30 px-1">{l}</div>;
                          }
                          if (l.startsWith('-') && !l.startsWith('---')) {
                            return <div key={idx} className="text-rose-400 bg-rose-950/30 px-1">{l}</div>;
                          }
                          if (l.startsWith('@@')) {
                            return <div key={idx} className="text-sky-400 font-bold">{l}</div>;
                          }
                          return <div key={idx} className="text-zinc-300">{l}</div>;
                        })}
                      </pre>
                    </div>
                  )}
                </div>
              </div>
            </div>
          )}
        </div>
      )}

      {/* TAB 3: EXPLAIN CONCEPTS */}
      {activeTab === 'explain' && (
        <div className="space-y-6">
          <div className="border border-black dark:border-[#26272e] bg-white dark:bg-[#121316] p-6 shadow-sm dark:shadow-none rounded-sm">
            <h2 className="text-sm font-bold uppercase tracking-wider text-black dark:text-zinc-100 mb-2 flex items-center gap-2">
              <Cpu className="w-4 h-4 text-zinc-700 dark:text-zinc-300" />
              <span>Contextual Concept Explanations (4-Part Framework)</span>
            </h2>
            <p className="text-xs font-sans text-neutral-600 dark:text-zinc-400 mb-4">
              Learn how any technology or framework is used specifically in this repository:
              1. What it is, 2. Why it is used, 3. How this repository uses it, and 4. Where it is implemented with file links.
            </p>

            <form
              onSubmit={e => {
                e.preventDefault();
                handleExplain();
              }}
              className="flex gap-2 mb-4"
            >
              <input
                type="text"
                value={conceptQuery}
                onChange={e => setConceptQuery(e.target.value)}
                placeholder="e.g., Gemini, RAG, FAISS, Postgres, Spring, Redis..."
                disabled={isExplaining}
                className="flex-1 px-4 py-2.5 text-xs border border-black/30 dark:border-zinc-700 bg-white dark:bg-[#0e0f12] text-black dark:text-zinc-100 placeholder:text-neutral-400 dark:placeholder:text-zinc-500 focus:outline-none focus:border-black dark:focus:border-zinc-500 shadow-sm dark:shadow-none rounded-sm"
              />
              <button
                type="submit"
                disabled={isExplaining || !conceptQuery.trim()}
                className="px-6 py-2.5 border border-violet-700 dark:border-violet-500 bg-violet-600 hover:bg-violet-500 text-white text-xs font-bold uppercase disabled:opacity-40 shadow-sm dark:shadow-none active:translate-x-[1px] active:translate-y-[1px] transition-all rounded-sm flex items-center gap-1.5"
              >
                <Cpu className="w-3.5 h-3.5" />
                <span>{isExplaining ? 'Explaining...' : 'Explain Concept'}</span>
              </button>
            </form>

            <div className="flex flex-wrap gap-1.5 items-center">
              <span className="text-[10px] font-bold uppercase tracking-wider text-neutral-500 dark:text-zinc-400 mr-1">
                Explore Technology:
              </span>
              {conceptPresets.map((c, i) => (
                <button
                  key={i}
                  onClick={() => {
                    setConceptQuery(c);
                    handleExplain(c);
                  }}
                  className="text-[11px] font-sans px-2.5 py-1 border border-black/20 dark:border-zinc-800 bg-neutral-50 dark:bg-[#16171d] hover:bg-neutral-200 dark:hover:bg-zinc-800 text-black dark:text-zinc-300 transition-colors rounded-sm"
                >
                  {c}
                </button>
              ))}
            </div>
          </div>

          {conceptResult && (
            <div className="border border-black dark:border-[#26272e] bg-white dark:bg-[#121316] p-6 shadow-sm dark:shadow-none rounded-sm space-y-4">
              <div className="flex items-center justify-between pb-3 border-b border-black/20 dark:border-zinc-800">
                <h3 className="text-lg font-bold uppercase tracking-tight text-black dark:text-zinc-100 font-mono">
                  Concept: {conceptResult.concept}
                </h3>
                <span className="text-xs font-bold px-2 py-0.5 border border-black/20 dark:border-zinc-700 bg-neutral-100 dark:bg-[#181920] text-black dark:text-zinc-300 rounded-sm">
                  {conceptResult.verdict}
                </span>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-4 font-sans text-xs">
                <div className="p-4 border border-black/20 dark:border-zinc-800 bg-white dark:bg-[#16171d] rounded-sm">
                  <h4 className="font-bold uppercase tracking-wider text-black dark:text-zinc-100 font-mono text-[11px] mb-1">
                    1. What It Is
                  </h4>
                  <p className="text-neutral-700 dark:text-zinc-300 leading-relaxed">{conceptResult.what}</p>
                </div>

                <div className="p-4 border border-black/20 dark:border-zinc-800 bg-white dark:bg-[#16171d] rounded-sm">
                  <h4 className="font-bold uppercase tracking-wider text-black dark:text-zinc-100 font-mono text-[11px] mb-1">
                    2. Why It Is Used
                  </h4>
                  <p className="text-neutral-700 dark:text-zinc-300 leading-relaxed">{conceptResult.why}</p>
                </div>

                <div className="p-4 border border-black/20 dark:border-zinc-800 bg-white dark:bg-[#16171d] rounded-sm">
                  <h4 className="font-bold uppercase tracking-wider text-black dark:text-zinc-100 font-mono text-[11px] mb-1">
                    3. How This Repository Uses It
                  </h4>
                  <p className="text-neutral-700 dark:text-zinc-300 leading-relaxed">{conceptResult.how}</p>
                </div>

                <div className="p-4 border border-black/20 dark:border-zinc-800 bg-white dark:bg-[#16171d] rounded-sm">
                  <h4 className="font-bold uppercase tracking-wider text-black dark:text-zinc-100 font-mono text-[11px] mb-1">
                    4. Where It Is Implemented
                  </h4>
                  <div className="space-y-1 mt-2">
                    {conceptResult.where.map((loc, idx) => (
                      <button
                        key={idx}
                        type="button"
                        onClick={() => handleOpenCitation(loc)}
                        className="font-mono text-xs text-sky-700 dark:text-sky-300 hover:underline flex items-center gap-1 text-left cursor-pointer border-b border-neutral-200 dark:border-zinc-800/80 pb-1 w-full"
                        title={`Inspect source for ${loc}`}
                      >
                        <span>📍</span>
                        <span>{loc}</span>
                      </button>
                    ))}
                  </div>
                </div>
              </div>

              {/* Inline Source Viewer for Concept Explanation */}
              {evidence && activeTab === 'explain' && (
                <div className="mt-4 p-3 border border-black/20 dark:border-zinc-800 bg-neutral-900 rounded-sm">
                  <SourceViewer evidence={evidence} onClose={() => setEvidence(null)} />
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* TAB 4: CHANGE IMPACT */}
      {activeTab === 'blast-radius' && (
        <div className="space-y-6">
          <div className="border border-black dark:border-[#26272e] bg-white dark:bg-[#121316] p-6 shadow-sm dark:shadow-none rounded-sm">
            <h2 className="text-sm font-bold uppercase tracking-wider text-black dark:text-zinc-100 mb-2 flex items-center gap-2">
              <AlertTriangle className="w-4 h-4 text-zinc-700 dark:text-zinc-300" />
              <span>Blast Radius & Caller Graph Inspection</span>
            </h2>
            <p className="text-xs font-sans text-neutral-600 dark:text-zinc-400 mb-4">
              Evaluate which downstream components will be broken or affected if you modify a specific class.
            </p>

            <div className="flex gap-2 mb-4">
              <input
                type="text"
                value={targetClass}
                onChange={e => setTargetClass(e.target.value)}
                placeholder="Target class name (e.g. OwnerController, ClinicService)..."
                disabled={isCalculatingBlast}
                className="flex-1 px-4 py-2.5 text-xs border border-black/30 dark:border-zinc-700 bg-white dark:bg-[#0e0f12] text-black dark:text-zinc-100 placeholder:text-neutral-400 dark:placeholder:text-zinc-500 focus:outline-none focus:border-black dark:focus:border-zinc-500 shadow-sm dark:shadow-none rounded-sm"
              />
              <button
                onClick={handleCalculateBlast}
                disabled={isCalculatingBlast || !targetClass.trim()}
                className="px-6 py-2.5 border border-amber-600 bg-amber-500 hover:bg-amber-400 text-black text-xs font-black uppercase disabled:opacity-40 shadow-sm dark:shadow-none active:translate-x-[1px] active:translate-y-[1px] transition-all rounded-sm flex items-center gap-1.5"
              >
                <AlertTriangle className="w-3.5 h-3.5" />
                <span>{isCalculatingBlast ? 'Calculating...' : 'Calculate Blast Radius'}</span>
              </button>
            </div>
          </div>

          {blastResult && (
            <div className="border border-black dark:border-[#26272e] bg-white dark:bg-[#121316] p-6 shadow-sm dark:shadow-none rounded-sm space-y-4">
              <div className="flex items-center justify-between pb-3 border-b border-black/20 dark:border-zinc-800">
                <h3 className="text-sm font-bold uppercase tracking-wider text-black dark:text-zinc-100">
                  Blast Radius: {blastResult.target_class || targetClass}
                </h3>
                <span className="text-xs font-bold px-2 py-0.5 border border-black dark:border-zinc-700 bg-black dark:bg-zinc-800 text-white dark:text-zinc-200 rounded-sm">
                  Risk: {blastResult.risk_level || 'MEDIUM'}
                </span>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                <div className="p-3 border border-black/20 dark:border-zinc-800 bg-neutral-50 dark:bg-[#16171d] text-center rounded-sm">
                  <div className="text-2xl font-bold text-black dark:text-zinc-100">{blastResult.direct_callers?.length || 0}</div>
                  <div className="text-[10px] font-bold uppercase tracking-wider text-neutral-500 dark:text-zinc-400 mt-1">Direct Callers</div>
                </div>
                <div className="p-3 border border-black/20 dark:border-zinc-800 bg-neutral-50 dark:bg-[#16171d] text-center rounded-sm">
                  <div className="text-2xl font-bold text-black dark:text-zinc-100">{blastResult.impact?.potentially_affected || 0}</div>
                  <div className="text-[10px] font-bold uppercase tracking-wider text-neutral-500 dark:text-zinc-400 mt-1">Potentially Affected</div>
                </div>
                <div className="p-3 border border-black/20 dark:border-zinc-800 bg-neutral-50 dark:bg-[#16171d] text-center rounded-sm">
                  <div className="text-2xl font-bold text-black dark:text-zinc-100">{blastResult.status || 'ANALYZED'}</div>
                  <div className="text-[10px] font-bold uppercase tracking-wider text-neutral-500 dark:text-zinc-400 mt-1">Graph Verdict</div>
                </div>
              </div>

              {blastResult.direct_callers && blastResult.direct_callers.length > 0 && (
                <div className="mt-4">
                  <h4 className="font-bold text-xs uppercase tracking-wider text-black dark:text-zinc-100 mb-2">
                    Direct Upstream Callers
                  </h4>
                  <div className="space-y-1">
                    {blastResult.direct_callers.map((c: string, idx: number) => (
                      <div key={idx} className="p-2 border border-black/20 dark:border-zinc-800 bg-white dark:bg-[#16171d] text-xs flex items-center justify-between rounded-sm">
                        <span className="font-bold text-black dark:text-zinc-200">{c}</span>
                        <span className="text-[10px] uppercase text-neutral-500 dark:text-zinc-400">DEPENDENT CALLER</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
};

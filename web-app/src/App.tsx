// Copyright (c) 2026 TrixSec - MIT License
// File: web-app/src/App.tsx - Root composition for ZeroHarness React Vanta Black Web UI.

import { Loader2 } from 'lucide-react';
import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { HarnessApi } from './api';
import type { BrowserState } from './components/BrowserPanel';
import { Composer } from './components/Composer';
import { HeaderBar, type TabItem, type UpdateBannerInfo } from './components/HeaderBar';
import { MessageItem } from './components/MessageItem';
import { MissionDock } from './components/MissionDock';
import { QuestionCard, type PendingQuestionState } from './components/QuestionCard';
import { SettingsModal, type ModalView } from './components/SettingsModal';
import { Sidebar } from './components/Sidebar';
import { SubagentPillRow, SubagentPortalView } from './components/SubagentPortal';
import { ToastStack, type ToastItem } from './components/Toast';
import { particleBackground } from './utils/particleBackground';
import type {
  ChatEntry,
  FlowGraphSpec,
  ImagePayload,
  SessionInfo,
  StreamEvent,
  SubagentInfo,
  TodoItem,
  WorkingStep,
} from './types';

const BrowserPanel = lazy(() => import('./components/BrowserPanel').then((m) => ({ default: m.BrowserPanel })));
const FileExplorerPanel = lazy(() => import('./components/FileExplorerPanel').then((m) => ({ default: m.FileExplorerPanel })));
const PluginsPage = lazy(() => import('./components/PluginsPage').then((m) => ({ default: m.PluginsPage })));
const ProvidersPage = lazy(() => import('./components/ProvidersPage').then((m) => ({ default: m.ProvidersPage })));

let _idCounter = 0;
const nextId = (p: string) => `${p}_${++_idCounter}`;

function formatPreview(val: unknown, limit = 800): string {
  if (val === undefined || val === null) return '';
  if (typeof val === 'string') return val.slice(0, limit);
  try {
    return JSON.stringify(val, null, 2).slice(0, limit);
  } catch {
    return String(val).slice(0, limit);
  }
}

interface SessionRuntimeState {
  entries: ChatEntry[];
  todos: TodoItem[];
  injections: string[];
  contextTokens: number;
  ttftMs: number;
  tokPerSec: number;
  cachedTokens: number;
  canContinue: boolean;
  streaming: boolean;
  streamStartedAt: number | null;
  queuedSteers: string[];
  pendingQuestion: PendingQuestionState | null;
  pendingApproval: { callId: string; tool: string; access: string; args: Record<string, unknown> } | null;
  runId: string;
  currentStep: number;
  abortCtrl: AbortController | null;
}

function createEmptySessionState(): SessionRuntimeState {
  return {
    entries: [],
    todos: [],
    injections: [],
    contextTokens: 0,
    ttftMs: 0,
    tokPerSec: 0,
    cachedTokens: 0,
    canContinue: false,
    streaming: false,
    streamStartedAt: null,
    queuedSteers: [],
    pendingQuestion: null,
    pendingApproval: null,
    runId: '',
    currentStep: 0,
    abortCtrl: null,
  };
}

/**
 * Append a step into the active turn's unified `working` Constellation entry.
 * If the model emitted intermediate narration (`assistant` entry) before calling
 * another tool/step in the same turn, absorb that narration into the working block
 * so the turn stays one cohesive Constellation instead of 15 fragmented chat bubbles.
 */
function appendWorkingStep(
  prev: ChatEntry[],
  step: WorkingStep,
  opts?: { liveAction?: string; ttftMs?: number; mergeThinkingDelta?: boolean },
): ChatEntry[] {
  const copy = [...prev];

  // Absorb trailing intermediate assistant narration into the turn's working block
  const tail = copy[copy.length - 1];
  let absorbedNarration: WorkingStep | null = null;
  if (tail && tail.kind === 'assistant' && !tail.summary && (tail.text || '').trim()) {
    const beforeTail = copy[copy.length - 2];
    if (beforeTail && (beforeTail.kind === 'working' || beforeTail.kind === 'user')) {
      absorbedNarration = {
        kind: 'narration',
        text: (tail.text || '').trim(),
        stepNumber: step.stepNumber,
      };
      copy.pop();
    }
  }

  const last = copy[copy.length - 1];
  if (last && last.kind === 'working') {
    const nextSteps = [...(last.steps || [])];
    if (absorbedNarration) nextSteps.push(absorbedNarration);
    if (opts?.mergeThinkingDelta && step.kind === 'thinking') {
      const prevStep = nextSteps[nextSteps.length - 1];
      if (
        prevStep &&
        prevStep.kind === 'thinking' &&
        (prevStep.stepNumber === step.stepNumber || !step.stepNumber)
      ) {
        nextSteps[nextSteps.length - 1] = { ...prevStep, text: prevStep.text + step.text };
      } else {
        nextSteps.push(step);
      }
    } else {
      nextSteps.push(step);
    }
    copy[copy.length - 1] = {
      ...last,
      steps: nextSteps,
      ttftMs: opts?.ttftMs ?? last.ttftMs,
      liveAction: opts?.liveAction !== undefined ? opts.liveAction : last.liveAction,
    };
    return copy;
  }

  const initialSteps = absorbedNarration ? [absorbedNarration, step] : [step];
  copy.push({
    id: nextId('w'),
    kind: 'working',
    steps: initialSteps,
    ttftMs: opts?.ttftMs,
    liveAction: opts?.liveAction,
  });
  return copy;
}

function parseUiQuestionPayload(
  d: Record<string, unknown>,
): { pending: PendingQuestionState | null; displayQ: string; questionId: string } {
  const qid = String(d.question_id || '').trim();
  const rawQs = Array.isArray(d.questions) ? d.questions : [];
  const parsedQs = rawQs
    .filter((item): item is Record<string, unknown> => Boolean(item && typeof item === 'object'))
    .map((item) => ({
      question: String(item.question || '').trim(),
      header: String(item.header || 'Question').trim(),
      multiSelect: Boolean(item.multiSelect ?? item.multi_select),
      options: Array.isArray(item.options)
        ? item.options
            .map((o) =>
              o && typeof o === 'object'
                ? {
                    label: String((o as Record<string, unknown>).label || '').trim(),
                    description: String((o as Record<string, unknown>).description || '').trim(),
                    preview: (o as Record<string, unknown>).preview ? String((o as Record<string, unknown>).preview) : undefined,
                  }
                : { label: String(o).trim(), description: '' },
            )
            .filter((o) => o.label)
        : [],
    }))
    .filter((item) => item.question);

  const q = parsedQs[0]?.question || String(d.question || '').trim();
  const opts = parsedQs[0]?.options.map((o) => o.label) || (Array.isArray(d.options) ? d.options.map((o) => String(o)) : []);
  const header = parsedQs[0]?.header || (d.header ? String(d.header) : undefined);
  const multiSelect = parsedQs[0]?.multiSelect ?? Boolean(d.multi_select);
  if (!q) return { pending: null, displayQ: '', questionId: qid };
  const questionsList = parsedQs.length
    ? parsedQs
    : [{ question: q, header: header || 'Question', options: opts.map((o) => ({ label: o, description: '' })), multiSelect }];
  const displayQ = questionsList.length > 1
    ? questionsList.map((item, idx) => `${idx + 1}. **${item.header}:** ${item.question}`).join('\n')
    : q;
  const pending = qid
    ? {
        questionId: qid,
        questions: questionsList,
        question: q,
        options: opts,
        header,
        multiSelect,
        blocking: d.blocking !== false,
        isSecret: Boolean(d.is_secret),
        keyName: d.key_name ? String(d.key_name) : undefined,
        filePath: d.file_path ? String(d.file_path) : undefined,
        secretFormat: d.format ? String(d.format) : undefined,
      }
    : null;
  return { pending, displayQ, questionId: qid };
}

export function App() {
  const api = useMemo(() => new HarnessApi(), []);
  const restoredSidRef = useRef<string | null>(null);
  const [sessionId, setSessionId] = useState(() => {
    try {
      const saved = window.sessionStorage.getItem('zh_active_session_id');
      if (saved && saved.trim()) {
        restoredSidRef.current = saved.trim();
        return saved.trim();
      }
    } catch {
      // ignore storage errors
    }
    return `sess_${Math.random().toString(16).slice(2, 14)}`;
  });
  const [tabs, setTabs] = useState<TabItem[]>(() => [{ id: sessionId, title: 'New session' }]);
  const [sessions, setSessions] = useState<SessionInfo[]>([]);
  const [slashCommands, setSlashCommands] = useState<Array<{ cmd: string; desc: string; kind?: string; plugin?: string }>>([]);
  const [entries, setEntries] = useState<ChatEntry[]>([]);
  const [todos, setTodos] = useState<TodoItem[]>([]);
  const [, setInjections] = useState<string[]>([]);
  const [lastFileChange, setLastFileChange] = useState<{ path: string; ts: number } | null>(null);
  const [fileOpenReq, setFileOpenReq] = useState<{ path: string; ts: number } | null>(null);
  const [previewImage, setPreviewImage] = useState<ImagePayload | null>(null);
  const [sessionSubagents, setSessionSubagents] = useState<SubagentInfo[]>([]);
  const [activePortalTaskId, setActivePortalTaskId] = useState<string | null>(null);
  const [queuedImages, setQueuedImages] = useState<ImagePayload[]>([]);
  const [filesMounted, setFilesMounted] = useState(false);
  const [modelId, setModelId] = useState('');
  const [provider, setProvider] = useState('');
  const [contextWindow, setContextWindow] = useState(128000);
  const [contextTokens, setContextTokens] = useState(0);
  const [ttftMs, setTtftMs] = useState(0);
  const [tokPerSec, setTokPerSec] = useState(0);
  const [cachedTokens, setCachedTokens] = useState(0);
  const [permissionMode, setPermissionMode] = useState('workspace-write');
  const [thinkingDepth, setThinkingDepth] = useState('high');
  const [supportedEfforts, setSupportedEfforts] = useState<string[]>(['off', 'low', 'medium', 'high']);
  const [defaultEffort, setDefaultEffort] = useState('medium');
  const [genuiEnabled, setGenuiEnabled] = useState(false);
  const [recapsEnabled, setRecapsEnabled] = useState(true);
  const [workspaceRoot, setWorkspaceRoot] = useState('');
  const [canContinue, setCanContinue] = useState(false);
  const [draftOverride, setDraftOverride] = useState<string | undefined>(undefined);
  const [streaming, setStreaming] = useState(false);
  const [streamStartedAt, setStreamStartedAt] = useState<number | null>(null);
  const [queuedSteers, setQueuedSteers] = useState<string[]>([]);
  const [status, setStatus] = useState<'online' | 'streaming' | 'offline'>('online');
  const [showSidebar, setShowSidebar] = useState(true);
  const [rightPanel, setRightPanel] = useState<null | 'browser' | 'files'>(null);
  const [showProvidersPage, setShowProvidersPage] = useState(false);
  const [showPluginsPage, setShowPluginsPage] = useState(false);
  const [hasConfiguredProvider, setHasConfiguredProvider] = useState(true);
  const [updateInfo, setUpdateInfo] = useState<UpdateBannerInfo | null>(null);
  const [updatePhase, setUpdatePhase] = useState<'idle' | 'updating' | 'restarting'>('idle');
  const [browserState, setBrowserState] = useState<BrowserState | null>(null);
  const [modal, setModal] = useState<ModalView>(null);
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const [showJumpBottom, setShowJumpBottom] = useState(false);
  const [pendingQuestion, setPendingQuestion] = useState<PendingQuestionState | null>(null);
  const [pendingApproval, setPendingApproval] = useState<{ callId: string; tool: string; access: string; args: Record<string, unknown> } | null>(null);

  const sessionStatesRef = useRef<Map<string, SessionRuntimeState>>(new Map());
  const sessionIdRef = useRef(sessionId);
  sessionIdRef.current = sessionId;

  const getSessionState = useCallback((sid: string): SessionRuntimeState => {
    let st = sessionStatesRef.current.get(sid);
    if (!st) {
      st = createEmptySessionState();
      sessionStatesRef.current.set(sid, st);
    }
    return st;
  }, []);

  const syncStateToView = useCallback((st: SessionRuntimeState) => {
    setEntries(st.entries);
    setTodos(st.todos);
    setInjections(st.injections);
    setContextTokens(st.contextTokens);
    setTtftMs(st.ttftMs);
    setTokPerSec(st.tokPerSec);
    setCachedTokens(st.cachedTokens);
    setCanContinue(st.canContinue);
    setStreaming(st.streaming);
    setStreamStartedAt(st.streamStartedAt);
    setQueuedSteers(st.queuedSteers);
    setPendingQuestion(st.pendingQuestion);
    setPendingApproval(st.pendingApproval);
  }, []);

  const mutateSession = useCallback(
    (targetSid: string, fn: (st: SessionRuntimeState) => void) => {
      const st = getSessionState(targetSid);
      fn(st);
      if (targetSid === sessionIdRef.current) {
        syncStateToView(st);
      }
    },
    [getSessionState, syncStateToView],
  );

  const updateSessionEntries = useCallback(
    (targetSid: string, updater: (prev: ChatEntry[]) => ChatEntry[]) => {
      const st = getSessionState(targetSid);
      st.entries = updater(st.entries);
      if (targetSid === sessionIdRef.current) {
        setEntries(st.entries);
      }
    },
    [getSessionState],
  );

  const transcriptRef = useRef<HTMLElement>(null);
  const appShellRef = useRef<HTMLDivElement>(null);
  const pinnedRef = useRef(true);

  const shortModel = (modelId || 'model').split('/').pop() || 'model';

  const pushToast = useCallback((text: string, kind: 'ok' | 'err' | 'info' = 'ok') => {
    const id = nextId('toast');
    setToasts((prev) => [...prev.slice(-3), { id, kind, text }]);
    window.setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 2800);
  }, []);

  const handleOpenFileInViewer = useCallback(
    (rawPath: string) => {
      const normWs = workspaceRoot.replace(/\\/g, '/').replace(/\/+$/, '');
      let target = (rawPath || '').trim().replace(/\\/g, '/');
      if (!target) return;
      if (normWs && target.toLowerCase().startsWith(`${normWs.toLowerCase()}/`)) {
        target = target.slice(normWs.length + 1).replace(/^\/+/, '');
      }
      if (!target) return;
      setFilesMounted(true);
      setRightPanel('files');
      setFileOpenReq({ path: target, ts: Date.now() });
    },
    [workspaceRoot],
  );

  const refreshMeta = useCallback(async () => {
    try {
      const [h, s, sess, provs, cmdsRes] = await Promise.all([
        api.health(),
        api.settings(),
        api.sessions(),
        api.providers('').catch(() => null),
        api.getCommands().catch(() => null),
      ]);
      if (cmdsRes && Array.isArray(cmdsRes.commands)) {
        setSlashCommands(cmdsRes.commands);
      }
      if (provs && Array.isArray(provs.configured)) {
        setHasConfiguredProvider(provs.configured.length > 0);
      }
      setStatus(h.ok ? 'online' : 'offline');
      setModelId(s.model_id || h.model_id || '');
      setProvider(s.provider || h.provider || '');
      setContextWindow(s.context_window ?? h.context_window ?? 0);
      if (Array.isArray(s.supported_efforts) && s.supported_efforts.length > 0) {
        const nextEfforts = s.supported_efforts;
        const nextDefault = s.default_effort || nextEfforts[nextEfforts.length - 1] || 'off';
        setSupportedEfforts(nextEfforts);
        setDefaultEffort(nextDefault);
        setThinkingDepth((cur) => {
          if (nextEfforts.includes(cur)) return cur;
          void api.setThinking(sessionIdRef.current, nextDefault).catch(() => {});
          return nextDefault;
        });
      }
      if (s.permission_mode) setPermissionMode(s.permission_mode);
      setGenuiEnabled(Boolean(s.genui_enabled ?? h.genui_enabled));
      if (typeof s.recaps_enabled === 'boolean') setRecapsEnabled(s.recaps_enabled);
      if (s.workspace_root || h.workspace_root) setWorkspaceRoot(String(s.workspace_root || h.workspace_root));
      setSessions(sess.sessions || []);
    } catch {
      setStatus('offline');
    }
  }, [api]);

  useEffect(() => {
    try {
      window.sessionStorage.setItem('zh_active_session_id', sessionId);
    } catch {
      // ignore
    }
  }, [sessionId]);

  useEffect(() => {
    void refreshMeta();
    const restored = restoredSidRef.current;
    if (restored) {
      restoredSidRef.current = null;
      void resumeSession(restored);
    }
  }, [refreshMeta]);

  useEffect(() => {
    if (!previewImage) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setPreviewImage(null);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [previewImage]);

  // Poll subagents scoped to the active parent session (handles simultaneous parent + subagent execution)
  useEffect(() => {
    setActivePortalTaskId(null);
    let cancelled = false;
    const poll = () => {
      api.subagents(sessionId)
        .then((res) => {
          if (!cancelled) setSessionSubagents(res.subagents || []);
        })
        .catch(() => {
          if (!cancelled) setSessionSubagents([]);
        });
    };
    poll();
    const timer = window.setInterval(poll, 1800);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [api, sessionId]);

  // Silent background PyPI update check (on load + every 30 minutes)
  useEffect(() => {
    let alive = true;
    const check = () => {
      void api.updateStatus().then((res) => {
        if (alive && res) setUpdateInfo(res);
      }).catch(() => {});
    };
    check();
    const timer = window.setInterval(check, 30 * 60 * 1000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [api]);

  useEffect(() => {
    const onFail = (e: Event) => {
      const msg = (e as CustomEvent<string>).detail || 'Desktop update failed';
      setUpdatePhase('idle');
      pushToast(msg, 'err');
    };
    window.addEventListener('zh-update-failed', onFail);
    return () => window.removeEventListener('zh-update-failed', onFail);
  }, [pushToast]);

  const handleApplyUpdate = useCallback(async () => {
    if (updatePhase !== 'idle') return;
    const targetVer = updateInfo?.latest_version || 'latest';
    const prevVer = updateInfo?.current_version || '';
    const isDesktop = Boolean((window as unknown as { __ZH_DESKTOP__?: boolean }).__ZH_DESKTOP__);
    if (isDesktop) {
      setUpdatePhase('updating');
      pushToast(`Downloading ZeroHarness v${targetVer} installer…`, 'info');
      (window as unknown as { ipc?: { postMessage: (m: string) => void } }).ipc?.postMessage('apply-update');
      return;
    }
    setUpdatePhase('updating');
    pushToast(`Updating ZeroHarness to v${targetVer}…`, 'info');
    try {
      const res = await api.applyUpdate();
      if (!res?.ok) {
        setUpdatePhase('idle');
        pushToast(res?.error || 'Update failed', 'err');
        return;
      }
      setUpdatePhase('restarting');
      setStatus('offline');
      eventSourceRef.current?.close();
      eventSourceRef.current = null;
      pushToast(`Installed v${res.to_version || targetVer} — restarting server & UI…`, 'ok');

      // Wait briefly for the old process to close its socket, then poll /health until the upgraded server is up
      const deadline = Date.now() + 60_000;
      let sawDown = false;
      await new Promise((r) => window.setTimeout(r, 900));
      while (Date.now() < deadline) {
        try {
          const h = await api.health();
          if (h?.ok && (sawDown || (h.version && prevVer && h.version !== prevVer))) {
            window.location.reload();
            return;
          }
        } catch {
          sawDown = true;
        }
        await new Promise((r) => window.setTimeout(r, 600));
      }
      // Fallback reload if server restarted faster than our first probe
      window.location.reload();
    } catch (err) {
      setUpdatePhase('idle');
      pushToast(`Update failed: ${String(err)}`, 'err');
    }
  }, [api, pushToast, updateInfo, updatePhase]);

  useEffect(() => {
    const el = transcriptRef.current;
    if (!el) return;
    if (pinnedRef.current) el.scrollTop = el.scrollHeight;
  }, [entries]);

  const isEmptySession = entries.length === 0;
  useEffect(() => {
    if (!isEmptySession) return;
    const host = appShellRef.current;
    if (!host) return;
    return particleBackground(host);
  }, [isEmptySession]);

  // Subscribe to ALL proactive background runs on this session (automations, schedule_wakeup, etc.)
  const seenBgRunsRef = useRef<Set<string>>(new Set());
  const eventSourceRef = useRef<EventSource | null>(null);
  useEffect(() => {
    const subscribedSid = sessionId;
    const es = new EventSource(`/events?session_id=${encodeURIComponent(subscribedSid)}&since=latest`);
    eventSourceRef.current = es;
    es.onmessage = (evt) => {
      try {
        const ev = JSON.parse(evt.data) as StreamEvent;
        if (ev.session_id && ev.session_id !== subscribedSid) return;
        if (ev.type === 'file.changed' && ev.data?.path) {
          setLastFileChange({ path: String(ev.data.path), ts: Date.now() });
          return;
        }
        if (ev.type === 'ui.brief') {
          const msg = String(ev.data?.message ?? '').trim();
          if (msg && ev.run_id && !seenBgRunsRef.current.has(ev.run_id)) {
            seenBgRunsRef.current.add(ev.run_id);
            const ts = typeof ev.ts === 'number' ? ev.ts * 1000 : Date.now();
            updateSessionEntries(subscribedSid, (prev) => [...prev, { id: nextId('brief'), kind: 'assistant', text: msg, timestamp: ts }]);
          }
          return;
        }
        if (ev.type === 'ui.file') {
          const fname = String(ev.data?.name ?? ev.data?.path ?? '').trim();
          if (fname && ev.run_id && !seenBgRunsRef.current.has(ev.run_id)) {
            seenBgRunsRef.current.add(ev.run_id);
            const cap = String(ev.data?.caption ?? '').trim();
            const fpath = String(ev.data?.path ?? fname);
            const ts = typeof ev.ts === 'number' ? ev.ts * 1000 : Date.now();
            updateSessionEntries(subscribedSid, (prev) => [
              ...prev,
              { id: nextId('file'), kind: 'assistant', text: `📎 **${fname}**${cap ? ` — ${cap}` : ''}\n\`${fpath}\``, timestamp: ts },
            ]);
          }
          return;
        }
        const activeRunId = sessionStatesRef.current.get(subscribedSid)?.runId || '';
        if (ev.type === 'run.end' && ev.run_id && ev.run_id !== activeRunId && !seenBgRunsRef.current.has(ev.run_id)) {
          seenBgRunsRef.current.add(ev.run_id);
          const out = String(ev.data?.output ?? '').trim();
          if (out) {
            const ts = typeof ev.ts === 'number' ? ev.ts * 1000 : Date.now();
            updateSessionEntries(subscribedSid, (prev) => [...prev, { id: nextId('bg'), kind: 'assistant', text: out, timestamp: ts }]);
          }
        }
      } catch {
        // ignore parse errors
      }
    };
    return () => { es.close(); };
  }, [sessionId, updateSessionEntries]);

  // Away session recap (※ recap:) — exact Claude Code useAwaySummary.ts semantics:
  // Fires only after the window/tab is blurred/hidden for 5 minutes, aborts immediately on refocus,
  // and never repeats without a new user turn.
  const entriesRef = useRef(entries);
  entriesRef.current = entries;
  const streamingRef = useRef(streaming);
  streamingRef.current = streaming;
  const recapPendingRef = useRef(false);
  const recapTriggerRef = useRef<(() => Promise<void>) | null>(null);

  useEffect(() => {
    if (!recapsEnabled) return;
    const BLUR_DELAY_MS = 5 * 60_000;
    let timer: number | null = null;
    let abortCtrl: AbortController | null = null;

    const hasSummarySinceLastUserTurn = (list: ChatEntry[]): boolean => {
      for (let i = list.length - 1; i >= 0; i--) {
        const m = list[i];
        if (m.kind === 'user') return false;
        if (m.kind === 'recap') return true;
      }
      return false;
    };

    const hasCompletedAssistantTurn = (list: ChatEntry[]): boolean =>
      list.some((m) => m.kind === 'assistant' && Boolean((m.text || '').trim()));

    const isAway = () => document.hidden || !document.hasFocus();

    const clearTimer = () => {
      if (timer !== null) {
        window.clearTimeout(timer);
        timer = null;
      }
    };

    const abortInFlight = () => {
      abortCtrl?.abort();
      abortCtrl = null;
    };

    const generate = async () => {
      recapPendingRef.current = false;
      const cur = entriesRef.current;
      if (cur.length === 0 || !hasCompletedAssistantTurn(cur) || hasSummarySinceLastUserTurn(cur)) return;
      abortInFlight();
      const ctrl = new AbortController();
      abortCtrl = ctrl;
      try {
        const res = await api.requestRecap(sessionId, { signal: ctrl.signal });
        if (ctrl.signal.aborted || !res?.recap) return;
        updateSessionEntries(sessionId, (prev) => {
          if (hasSummarySinceLastUserTurn(prev)) return prev;
          return [...prev, { id: nextId('recap'), kind: 'recap', text: res.recap || '' }];
        });
      } catch {
        // aborted or offline — ignore silently
      }
    };

    const onBlurTimerFire = () => {
      timer = null;
      if (streamingRef.current) {
        recapPendingRef.current = true;
        return;
      }
      void generate();
    };

    const onFocusChange = () => {
      if (isAway()) {
        clearTimer();
        timer = window.setTimeout(onBlurTimerFire, BLUR_DELAY_MS);
      } else {
        clearTimer();
        abortInFlight();
        recapPendingRef.current = false;
      }
    };

    recapTriggerRef.current = generate;
    window.addEventListener('blur', onFocusChange);
    window.addEventListener('focus', onFocusChange);
    document.addEventListener('visibilitychange', onFocusChange);
    if (isAway()) onFocusChange();

    return () => {
      clearTimer();
      abortInFlight();
      recapTriggerRef.current = null;
      window.removeEventListener('blur', onFocusChange);
      window.removeEventListener('focus', onFocusChange);
      document.removeEventListener('visibilitychange', onFocusChange);
    };
  }, [api, sessionId, recapsEnabled]);

  // If the 5-min away timer fired mid-turn, generate right when the turn finishes (if still away)
  useEffect(() => {
    if (streaming) return;
    if (!recapPendingRef.current) return;
    if (!document.hidden && document.hasFocus()) {
      recapPendingRef.current = false;
      return;
    }
    void recapTriggerRef.current?.();
  }, [streaming]);

  const handleTranscriptScroll = () => {
    const el = transcriptRef.current;
    if (!el) return;
    const dist = el.scrollHeight - el.scrollTop - el.clientHeight;
    const pinned = dist <= 80;
    pinnedRef.current = pinned;
    setShowJumpBottom(!pinned);
  };

  const jumpToBottom = () => {
    const el = transcriptRef.current;
    if (!el) return;
    el.scrollTop = el.scrollHeight;
    pinnedRef.current = true;
    setShowJumpBottom(false);
  };

  const applyEvent = useCallback((targetSid: string, ev: StreamEvent, startMs: number, firstRef: { v: number }) => {
    const d = ev.data || {};
    if (ev.type === 'run.start') {
      const st = getSessionState(targetSid);
      st.runId = ev.run_id || '';
      st.currentStep = 0;
      void refreshMeta();
      return;
    }
    if (ev.type === 'step.start') {
      const st = getSessionState(targetSid);
      const n = Number(d.step || 0);
      st.currentStep = n > 0 ? n : st.currentStep + 1;
      return;
    }
    if (ev.type === 'session.title' && d.title) {
      setTabs((prev) => prev.map((t) => (t.id === targetSid ? { ...t, title: String(d.title) } : t)));
      return;
    }
    if (ev.type === 'todo.updated' && Array.isArray(d.todos)) {
      mutateSession(targetSid, (st) => { st.todos = d.todos as TodoItem[]; });
      return;
    }
    if (ev.type === 'model.selection') {
      const nextSpec = String(d.model || '');
      const prevSpec = String(d.previous || '');
      if (nextSpec && targetSid === sessionIdRef.current) {
        const [p, ...rest] = nextSpec.split(':');
        if (rest.length) {
          setProvider(p);
          setModelId(rest.join(':'));
        }
      }
      const label = prevSpec ? `Model switched: ${prevSpec} -> ${nextSpec}` : `Model: ${nextSpec}`;
      updateSessionEntries(targetSid, (prev) => {
        const copy = [...prev];
        const last = copy[copy.length - 1];
        const step: WorkingStep = { kind: 'injection', text: label };
        if (last && last.kind === 'working') copy[copy.length - 1] = { ...last, steps: [...(last.steps || []), step] };
        else copy.push({ id: nextId('w'), kind: 'working', steps: [step] });
        return copy;
      });
      return;
    }
    if (ev.type === 'context.injection') {
      const label = `${String(d.source || 'context')}${d.time_zone ? ` (${String(d.time_zone)})` : ''}`;
      const rawSections = Array.isArray(d.sections) ? d.sections : [];
      const sections = rawSections
        .filter((s): s is Record<string, unknown> => Boolean(s && typeof s === 'object'))
        .map((s) => ({ name: String(s.name || 'section'), text: String(s.text || '') }))
        .filter((s) => s.text.trim().length > 0);
      mutateSession(targetSid, (st) => {
        st.injections = [...st.injections.slice(-7), label];
        const step: WorkingStep = {
          kind: 'injection',
          text: `Context injection: ${label}`,
          stepNumber: st.currentStep || 1,
          sections,
        };
        st.entries = appendWorkingStep(st.entries, step, {
          liveAction: `Injected ${String(d.source || 'context')}`,
        });
      });
      return;
    }
    if (ev.type === 'thinking.delta') {
      const delta = String(d.delta || '');
      mutateSession(targetSid, (st) => {
        if (!firstRef.v) {
          firstRef.v = Math.round(performance.now() - startMs);
          st.ttftMs = firstRef.v;
        }
        const stepNum = Number(d.step || 0) || st.currentStep || 1;
        st.entries = appendWorkingStep(
          st.entries,
          { kind: 'thinking', text: delta, stepNumber: stepNum },
          { ttftMs: firstRef.v, liveAction: 'Thinking...', mergeThinkingDelta: true },
        );
      });
      return;
    }
    if (ev.type === 'token.delta') {
      const delta = String(d.delta || '');
      mutateSession(targetSid, (st) => {
        if (!firstRef.v) {
          firstRef.v = Math.round(performance.now() - startMs);
          st.ttftMs = firstRef.v;
        }
        const copy = [...st.entries];
        for (let i = copy.length - 1; i >= 0; i--) {
          if (copy[i].kind === 'working' && copy[i].liveAction) {
            copy[i] = { ...copy[i], liveAction: undefined };
            break;
          }
          if (copy[i].kind === 'user') break;
        }
        const last = copy[copy.length - 1];
        if (last && last.kind === 'assistant') copy[copy.length - 1] = { ...last, text: (last.text || '') + delta };
        else copy.push({ id: nextId('a'), kind: 'assistant', text: delta, timestamp: Date.now() });
        st.entries = copy;
      });
      return;
    }
    if (ev.type === 'tool.call') {
      const toolName = String(d.name || 'tool');
      const callId = String(d.call_id || nextId('tc'));
      const rawArgs = d.args && typeof d.args === 'object' ? (d.args as Record<string, unknown>) : undefined;
      const argsPreview = formatPreview(d.args ?? {});
      const stepNum = Number(d.step || 0) || getSessionState(targetSid).currentStep || 1;
      const step: WorkingStep = {
        kind: 'tool',
        text: toolName,
        stepNumber: stepNum,
        callId,
        toolName,
        status: 'running',
        args: rawArgs,
        argsPreview,
      };
      const actionLabel = `Running ${toolName.replace(/_/g, ' ')}`;
      updateSessionEntries(targetSid, (prev) => appendWorkingStep(prev, step, { liveAction: actionLabel }));
      return;
    }
    if (ev.type === 'tool.result') {
      const toolName = String(d.name || 'tool');
      const callId = d.call_id ? String(d.call_id) : '';
      const ok = Boolean(d.ok);
      const outputPreview = formatPreview(d.content ?? d.output ?? d.result ?? d.error ?? '');
      const spilled = Boolean(d.spill_ref);
      updateSessionEntries(targetSid, (prev) => {
        const copy = [...prev];
        for (let i = copy.length - 1; i >= 0; i--) {
          const entry = copy[i];
          if (entry.kind === 'user') break;
          if (entry.kind !== 'working') continue;
          const steps = [...(entry.steps || [])];
          let idx = callId ? steps.findIndex((s) => s.kind === 'tool' && s.callId === callId) : -1;
          if (idx === -1) {
            for (let j = steps.length - 1; j >= 0; j--) {
              if (steps[j].kind === 'tool' && steps[j].status === 'running' && steps[j].toolName === toolName) {
                idx = j;
                break;
              }
            }
          }
          if (idx !== -1) {
            steps[idx] = { ...steps[idx], status: ok ? 'ok' : 'err', outputPreview, spilled };
            copy[i] = { ...entry, steps, liveAction: ok ? undefined : `${toolName.replace(/_/g, ' ')} failed` };
            return copy;
          }
          steps.push({ kind: 'tool', text: toolName, callId: callId || undefined, toolName, status: ok ? 'ok' : 'err', outputPreview, spilled });
          copy[i] = { ...entry, steps, liveAction: undefined };
          return copy;
        }
        copy.push({
          id: nextId('w'),
          kind: 'working',
          steps: [{ kind: 'tool', text: toolName, callId: callId || undefined, toolName, status: ok ? 'ok' : 'err', outputPreview, spilled }],
        });
        return copy;
      });
      return;
    }
    if (ev.type === 'ui.present' && d.component === 'FlowGraph') {
      updateSessionEntries(targetSid, (prev) => [...prev, { id: nextId('fg'), kind: 'flowgraph', spec: d as unknown as FlowGraphSpec }]);
      return;
    }
    if (ev.type === 'plan.mode') {
      const active = Boolean(d.active);
      setPermissionMode(active ? 'read-only' : 'workspace-write');
      pushToast(active ? 'Plan Mode: ON (read-only)' : 'Plan Mode: OFF (workspace-write)', 'info');
      return;
    }
    if (ev.type === 'approval.requested') {
      const cid = String(d.call_id || '').trim();
      if (cid) {
        mutateSession(targetSid, (st) => {
          st.pendingApproval = {
            callId: cid,
            tool: String(d.tool || 'tool'),
            access: String(d.access || 'exec'),
            args: (d.args && typeof d.args === 'object' ? d.args : {}) as Record<string, unknown>,
          };
        });
      }
      return;
    }
    if (ev.type === 'approval.resolved') {
      const cid = String(d.call_id || '').trim();
      mutateSession(targetSid, (st) => {
        if (!cid || st.pendingApproval?.callId === cid) st.pendingApproval = null;
      });
      return;
    }
    if (ev.type === 'ui.question') {
      const { pending, displayQ, questionId: qid } = parseUiQuestionPayload(d);
      if (displayQ) {
        mutateSession(targetSid, (st) => {
          if (pending) st.pendingQuestion = pending;
          st.entries = appendWorkingStep(st.entries, {
            kind: 'question',
            text: displayQ,
            questionId: qid || undefined,
          });
        });
      }
      return;
    }
    if (ev.type === 'ui.question.settled') {
      const qid = String(d.question_id || '').trim();
      let summary = '';
      if (d.skipped) {
        const note = d.custom ? String(d.custom).trim() : '';
        summary = note ? `Skipped · Note: ${note}` : 'Skipped';
      } else if (d.saved) {
        const note = d.custom ? String(d.custom).trim() : '';
        summary = note ? `Saved ${String(d.key_name || 'secret')} · Note: ${note}` : `Saved ${String(d.key_name || 'secret')}`;
      } else if (d.answers && typeof d.answers === 'object' && Object.keys(d.answers as object).length > 0) {
        summary = Object.entries(d.answers as Record<string, string>)
          .map(([k, v]) => `${k} → ${v}`)
          .join(' · ');
      } else {
        summary = [...(Array.isArray(d.selected) ? d.selected.map(String) : []), ...(d.custom ? [String(d.custom)] : [])].join(', ');
      }
      mutateSession(targetSid, (st) => {
        if (!qid || st.pendingQuestion?.questionId === qid) {
          st.pendingQuestion = null;
        }
        if (summary) {
          const copy = [...st.entries];
          for (let i = copy.length - 1; i >= 0; i--) {
            const ent = copy[i];
            if (ent.kind === 'working' && ent.steps) {
              const sCopy = [...ent.steps];
              let updated = false;
              for (let j = sCopy.length - 1; j >= 0; j--) {
                if (sCopy[j].kind === 'question' && !sCopy[j].answered && (!qid || sCopy[j].questionId === qid)) {
                  sCopy[j] = { ...sCopy[j], answered: summary };
                  updated = true;
                  break;
                }
              }
              if (updated) {
                copy[i] = { ...ent, steps: sCopy };
                break;
              }
            }
          }
          st.entries = copy;
        }
      });
      return;
    }
    if (ev.type === 'file.changed' && d.path) {
      setLastFileChange({ path: String(d.path), ts: Date.now() });
      return;
    }
    if (ev.type === 'browser.frame') {
      const bState = d as unknown as BrowserState;
      setBrowserState(bState);
      if (bState.active) setRightPanel('browser');
      return;
    }
    if (ev.type === 'run.steered') {
      const msg = String(d.message || '');
      mutateSession(targetSid, (st) => {
        st.queuedSteers = st.queuedSteers.filter((q) => q !== msg);
        if (msg) {
          const stepNum = Number(d.step || 0) || st.currentStep || 1;
          st.entries = appendWorkingStep(
            st.entries,
            { kind: 'steer', text: msg, stepNumber: stepNum },
            { liveAction: 'Steered' },
          );
        }
      });
      return;
    }
    if (ev.type === 'error') {
      mutateSession(targetSid, (st) => {
        st.pendingQuestion = null;
        st.pendingApproval = null;
        st.canContinue = true;
        const cleared = st.entries.map((e) => (e.kind === 'working' && e.liveAction ? { ...e, liveAction: undefined } : e));
        st.entries = [...cleared, { id: nextId('e'), kind: 'error', text: String(d.error || 'error') }];
      });
      return;
    }
    if (ev.type === 'step.end') {
      const usage = (d.usage || {}) as Record<string, number>;
      const stepTtft = Number(d.ttft_ms || 0);
      const stepTps = Number(d.tok_per_sec || 0);
      mutateSession(targetSid, (st) => {
        if (usage.input_tokens) st.contextTokens = Number(usage.input_tokens);
        const cached = Number(usage.cached_tokens || usage.cache_read_input_tokens || 0);
        if (cached > 0) st.cachedTokens = cached;
        if (stepTtft > 0 && (Number(d.step || 0) <= 1 || st.ttftMs <= 0)) {
          st.ttftMs = Math.round(stepTtft);
        }
        if (stepTps > 0) st.tokPerSec = stepTps;
      });
      return;
    }
    if (ev.type === 'run.end') {
      const usage = (d.usage || {}) as Record<string, number>;
      const cached = Number(usage.cached_tokens || usage.cache_read_input_tokens || 0);
      const durMs = Math.round(performance.now() - startMs);
      const backendTtft = Number(d.ttft_ms || 0);
      const backendTps = Number(d.tok_per_sec || 0);
      const backendDecodeMs = Number(d.decode_ms || 0);
      const outTok = Number(usage.output_tokens || 0);
      const fallbackGenMs = firstRef.v > 0 ? Math.max(1, durMs - firstRef.v) : durMs;
      const tpsVal = backendTps > 0
        ? backendTps
        : (backendDecodeMs >= 20 && outTok > 0)
          ? outTok / (backendDecodeMs / 1000)
          : (fallbackGenMs > 0 && outTok > 0 ? outTok / (fallbackGenMs / 1000) : 0);
      const tpsStr = tpsVal > 0 ? tpsVal.toFixed(1) : undefined;
      const finalOut = String(d.output || '').trim();
      mutateSession(targetSid, (st) => {
        st.pendingQuestion = null;
        if (cached > 0) st.cachedTokens = cached;
        if (backendTtft > 0) st.ttftMs = Math.round(backendTtft);
        if (tpsVal > 0) st.tokPerSec = tpsVal;
        const copy = st.entries.map((e) => (e.kind === 'working' && e.liveAction ? { ...e, liveAction: undefined } : e));
        const last = copy[copy.length - 1];
        const summary = { model: shortModel, duration: `${(durMs / 1000).toFixed(1)}s`, tokPerSec: tpsStr };
        if (last && last.kind === 'assistant') {
          copy[copy.length - 1] = { ...last, summary };
        } else if (finalOut) {
          copy.push({ id: nextId('a'), kind: 'assistant', text: finalOut, timestamp: Date.now(), summary });
        }
        st.entries = copy;
      });
    }
  }, [getSessionState, mutateSession, shortModel, updateSessionEntries]);

  const sendPrompt = async (text: string, images: ImagePayload[], opts?: { continueRun?: boolean }) => {
    if ((!modelId || modelId === 'none') && !opts?.continueRun) {
      pushToast('Select a model first before sending a message', 'info');
      setModal('models');
      return;
    }
    const targetSid = sessionIdRef.current;
    const targetState = getSessionState(targetSid);
    if (targetState.pendingQuestion && targetState.pendingQuestion.blocking !== false && text.trim() && !opts?.continueRun) {
      const trimmed = text.trim();
      const qid = targetState.pendingQuestion.questionId;
      const firstQ = targetState.pendingQuestion.questions?.[0]?.question || targetState.pendingQuestion.question;
      try {
        await api.answerQuestion(qid, {
          answers: firstQ ? { [firstQ]: trimmed } : undefined,
          selected: [],
          custom: trimmed,
          skipped: false,
        });
      } catch {
        // clear stale card
      } finally {
        mutateSession(targetSid, (st) => { st.pendingQuestion = null; });
      }
      return;
    }
    if (targetState.streaming) {
      const trimmed = text.trim();
      if (trimmed && !opts?.continueRun) {
        try {
          const sr = await api.steerSession(targetSid, trimmed, true);
          if (sr.active) {
            mutateSession(targetSid, (st) => {
              st.queuedSteers = sr.messages && sr.messages.length ? sr.messages : [...st.queuedSteers, trimmed];
            });
            return;
          }
        } catch (err) {
          pushToast(String(err), 'err');
          return;
        }
      } else {
        return;
      }
    }
    const isContinue = Boolean(opts?.continueRun);
    pinnedRef.current = true;
    setShowJumpBottom(false);
    const startMs = performance.now();
    const startedWall = Date.now();
    const firstRef = { v: 0 };
    const ctrl = new AbortController();
    mutateSession(targetSid, (st) => {
      st.canContinue = false;
      if (!isContinue) {
        st.entries = [
          ...st.entries,
          {
            id: nextId('u'),
            kind: 'user',
            text,
            images: images.length ? [...images] : undefined,
            timestamp: startedWall,
          },
        ];
      }
      st.streaming = true;
      st.streamStartedAt = startedWall;
      st.abortCtrl = ctrl;
    });
    if (!isContinue && text.trim()) {
      const title = text.trim().slice(0, 80);
      setSessions((prev) => {
        if (prev.some((s) => s.session_id === targetSid)) return prev;
        return [{ session_id: targetSid, agent_id: 'server', summary: title, title, updated_at: startedWall / 1000 }, ...prev];
      });
      setTabs((prev) => prev.map((t) => (t.id === targetSid && t.title === 'New session' ? { ...t, title } : t)));
    }
    try {
      for await (const ev of api.streamRun(text, { sessionId: targetSid, images, continueRun: isContinue, signal: ctrl.signal })) {
        applyEvent(targetSid, ev, startMs, firstRef);
      }
    } catch (err) {
      if ((err as { name?: string }).name === 'AbortError') {
        mutateSession(targetSid, (st) => { st.canContinue = true; });
      } else {
        mutateSession(targetSid, (st) => {
          st.canContinue = true;
          st.entries = [...st.entries, { id: nextId('e'), kind: 'error', text: String(err) }];
        });
      }
    } finally {
      mutateSession(targetSid, (st) => {
        st.streaming = false;
        st.streamStartedAt = null;
        st.queuedSteers = [];
        st.abortCtrl = null;
        st.runId = '';
      });
      await refreshMeta();
    }
  };

  const revertMessage = async (userTurnIndex: number) => {
    const targetSid = sessionIdRef.current;
    if (getSessionState(targetSid).streaming) return;
    const findLocalTurn = () => {
      let seen = 0;
      const entries = getSessionState(targetSid).entries;
      for (let i = 0; i < entries.length; i++) {
        if (entries[i].kind !== 'user') continue;
        if (seen === userTurnIndex) return { idx: i, prompt: entries[i].text || '' };
        seen++;
      }
      return null;
    };
    try {
      const res = await api.revertSession(targetSid, userTurnIndex);
      setDraftOverride(res.reverted_prompt);
      mutateSession(targetSid, (st) => {
        st.canContinue = false;
        let seen = 0;
        const cut = st.entries.findIndex((e) => {
          if (e.kind !== 'user') return false;
          if (seen === userTurnIndex) return true;
          seen++;
          return false;
        });
        st.entries = cut === -1 ? st.entries : st.entries.slice(0, cut);
      });
      pushToast(`Reverted ${res.removed_count} message(s)`, 'info');
    } catch (err) {
      const msg = String(err);
      const local = findLocalTurn();
      if (local && /out of range/i.test(msg)) {
        setDraftOverride(local.prompt);
        mutateSession(targetSid, (st) => {
          st.canContinue = false;
          st.entries = st.entries.slice(0, local.idx);
        });
        pushToast('Reverted unsaved turn', 'info');
        return;
      }
      pushToast(msg, 'err');
    }
  };

  const retryMessage = async (userTurnIndex: number) => {
    const targetSid = sessionIdRef.current;
    if (getSessionState(targetSid).streaming) return;
    const findLocalTurn = () => {
      let seen = 0;
      const entries = getSessionState(targetSid).entries;
      for (let i = 0; i < entries.length; i++) {
        if (entries[i].kind !== 'user') continue;
        if (seen === userTurnIndex) return { idx: i, prompt: entries[i].text || '' };
        seen++;
      }
      return null;
    };
    try {
      const res = await api.revertSession(targetSid, userTurnIndex);
      mutateSession(targetSid, (st) => {
        st.canContinue = false;
        let seen = 0;
        const cut = st.entries.findIndex((e) => {
          if (e.kind !== 'user') return false;
          if (seen === userTurnIndex) return true;
          seen++;
          return false;
        });
        st.entries = cut === -1 ? st.entries : st.entries.slice(0, cut);
      });
      await sendPrompt(res.reverted_prompt, []);
    } catch (err) {
      const msg = String(err);
      const local = findLocalTurn();
      if (local && /out of range/i.test(msg)) {
        mutateSession(targetSid, (st) => {
          st.canContinue = false;
          st.entries = st.entries.slice(0, local.idx);
        });
        await sendPrompt(local.prompt, []);
        return;
      }
      pushToast(msg, 'err');
    }
  };

  const startNewSession = () => {
    const curState = sessionStatesRef.current.get(sessionIdRef.current);
    if (curState && curState.entries.length === 0 && !curState.streaming) {
      return;
    }
    for (const [sid, st] of sessionStatesRef.current.entries()) {
      if (st.entries.length === 0 && !st.streaming) {
        sessionIdRef.current = sid;
        setSessionId(sid);
        syncStateToView(st);
        pinnedRef.current = true;
        setShowJumpBottom(false);
        return;
      }
    }
    const nid = `sess_${Math.random().toString(16).slice(2, 14)}`;
    setTabs((prev) => [...prev.slice(-5), { id: nid, title: `New session ${prev.length + 1}` }]);
    sessionIdRef.current = nid;
    setSessionId(nid);
    const fresh = createEmptySessionState();
    sessionStatesRef.current.set(nid, fresh);
    syncStateToView(fresh);
    pinnedRef.current = true;
    setShowJumpBottom(false);
  };

  const resumeSession = async (sid: string) => {
    sessionIdRef.current = sid;
    setSessionId(sid);
    const known = sessions.find((s) => s.session_id === sid);
    const fallbackTitle = known?.summary || known?.title || sid;
    setTabs((prev) => (prev.some((t) => t.id === sid) ? prev : [...prev.slice(-5), { id: sid, title: fallbackTitle }]));
    pinnedRef.current = true;
    setShowJumpBottom(false);

    // If this session is actively streaming or already hydrated in memory, restore it immediately without clobbering live state
    const existing = sessionStatesRef.current.get(sid);
    if (existing && (existing.streaming || existing.entries.length > 0)) {
      syncStateToView(existing);
      return;
    }

    const st = getSessionState(sid);
    syncStateToView(st);
    try {
      const hist = await api.history(sid);
      if (sessionIdRef.current !== sid) return;
      if (hist.permission?.mode) setPermissionMode(hist.permission.mode);
      if (hist.model) {
        const [p, ...rest] = hist.model.split(':');
        if (rest.length) {
          setProvider(p);
          setModelId(rest.join(':'));
        } else {
          setModelId(hist.model);
        }
        void api.updateSettings({ model: hist.model, session_id: sid }).then((s) => {
          if (sessionIdRef.current !== sid) return;
          if (typeof s.context_window === 'number') setContextWindow(s.context_window);
          if (Array.isArray(s.supported_efforts) && s.supported_efforts.length > 0) {
            const nextEfforts = s.supported_efforts;
            const nextDefault = s.default_effort || nextEfforts[nextEfforts.length - 1] || 'off';
            setSupportedEfforts(nextEfforts);
            setDefaultEffort(nextDefault);
            setThinkingDepth((cur) => (nextEfforts.includes(cur) ? cur : nextDefault));
          }
        }).catch(() => {});
      }
      const events = hist.events || [];
      let ctxTok = 0;
      let cachedTok = 0;
      let loadedTtft = 0;
      let loadedTps = 0;
      let loadedTodos: TodoItem[] = [];
      let loadedEntries: ChatEntry[] = [];
      let replayedPendingQuestion: PendingQuestionState | null = null;
      if (events.length) {
        const next: ChatEntry[] = [];
        let pendingSteps: WorkingStep[] = [];
        let replayStep = 0;
        const flushWorking = () => {
          if (pendingSteps.length > 0) {
            next.push({ id: nextId('w'), kind: 'working', steps: pendingSteps });
            pendingSteps = [];
          }
        };
        for (const ev of events) {
          const d = ev.data || {};
          if (ev.type === 'session.title' && d.title) {
            setTabs((prev) => prev.map((t) => (t.id === sid ? { ...t, title: String(d.title) } : t)));
          } else if (ev.type === 'todo.updated' && Array.isArray(d.todos)) {
            loadedTodos = d.todos as TodoItem[];
          } else if (ev.type === 'step.start') {
            const n = Number(d.step || 0);
            replayStep = n > 0 ? n : replayStep + 1;
          } else if (ev.type === 'run.start') {
            flushWorking();
            replayStep = 0;
            const p = String(d.prompt || '').replace(/<visual_artifact\b[^>]*>[\s\S]*?<\/visual_artifact>\s*/gi, '').trim();
            if (p) next.push({ id: nextId('u'), kind: 'user', text: p, timestamp: typeof ev.ts === 'number' ? ev.ts * 1000 : undefined });
          } else if (ev.type === 'run.steered') {
            const msg = String(d.message || '').trim();
            if (msg) {
              const sNum = Number(d.step || 0) || replayStep || 1;
              pendingSteps.push({ kind: 'steer', text: msg, stepNumber: sNum });
            }
          } else if (ev.type === 'context.injection') {
            const label = `${String(d.source || 'context')}${d.time_zone ? ` (${String(d.time_zone)})` : ''}`;
            const rawSections = Array.isArray(d.sections) ? d.sections : [];
            const sections = rawSections
              .filter((s): s is Record<string, unknown> => Boolean(s && typeof s === 'object'))
              .map((s) => ({ name: String(s.name || 'section'), text: String(s.text || '') }))
              .filter((s) => s.text.trim().length > 0);
            pendingSteps.push({ kind: 'injection', text: `Context injection: ${label}`, stepNumber: replayStep || 1, sections });
          } else if (ev.type === 'tool.call') {
            const toolName = String(d.name || 'tool');
            const sNum = Number(d.step || 0) || replayStep || 1;
            const rawArgs = d.args && typeof d.args === 'object' ? (d.args as Record<string, unknown>) : undefined;
            pendingSteps.push({
              kind: 'tool',
              text: toolName,
              stepNumber: sNum,
              callId: String(d.call_id || nextId('tc')),
              toolName,
              status: 'ok',
              args: rawArgs,
              argsPreview: formatPreview(d.args ?? {}),
            });
          } else if (ev.type === 'tool.result') {
            const toolName = String(d.name || 'tool');
            const callId = d.call_id ? String(d.call_id) : '';
            const idx = callId
              ? pendingSteps.findIndex((s) => s.kind === 'tool' && s.callId === callId)
              : pendingSteps.findIndex((s) => s.kind === 'tool' && s.toolName === toolName && !s.outputPreview);
            if (idx !== -1) {
              pendingSteps[idx] = {
                ...pendingSteps[idx],
                status: d.ok ? 'ok' : 'err',
                outputPreview: formatPreview(d.content ?? d.output ?? d.result ?? d.error ?? ''),
                spilled: Boolean(d.spill_ref),
              };
            } else {
              pendingSteps.push({
                kind: 'tool',
                text: toolName,
                stepNumber: Number(d.step || 0) || replayStep || 1,
                callId: callId || undefined,
                toolName,
                status: d.ok ? 'ok' : 'err',
                outputPreview: formatPreview(d.content ?? d.output ?? d.result ?? d.error ?? ''),
                spilled: Boolean(d.spill_ref),
              });
            }
          } else if (ev.type === 'ui.present' && d.component === 'FlowGraph') {
            flushWorking();
            next.push({ id: nextId('fg'), kind: 'flowgraph', spec: d as unknown as FlowGraphSpec });
          } else if (ev.type === 'ui.question') {
            const { pending, displayQ, questionId: qid } = parseUiQuestionPayload(d);
            if (pending) replayedPendingQuestion = pending;
            if (displayQ) pendingSteps.push({ kind: 'question', text: displayQ, questionId: qid || undefined });
          } else if (ev.type === 'ui.question.settled') {
            const qid = String(d.question_id || '').trim();
            if (!qid || replayedPendingQuestion?.questionId === qid) {
              replayedPendingQuestion = null;
            }
            let summary = '';
            if (d.skipped) {
              const note = d.custom ? String(d.custom).trim() : '';
              summary = note ? `Skipped · Note: ${note}` : 'Skipped';
            } else if (d.saved) {
              const note = d.custom ? String(d.custom).trim() : '';
              summary = note ? `Saved ${String(d.key_name || 'secret')} · Note: ${note}` : `Saved ${String(d.key_name || 'secret')}`;
            } else if (d.answers && typeof d.answers === 'object' && Object.keys(d.answers as object).length > 0) {
              summary = Object.entries(d.answers as Record<string, string>).map(([k, v]) => `${k} → ${v}`).join(' · ');
            } else {
              summary = [...(Array.isArray(d.selected) ? d.selected.map(String) : []), ...(d.custom ? [String(d.custom)] : [])].join(', ');
            }
            if (summary) {
              for (let j = pendingSteps.length - 1; j >= 0; j--) {
                if (pendingSteps[j].kind === 'question' && !pendingSteps[j].answered && (!qid || pendingSteps[j].questionId === qid)) {
                  pendingSteps[j] = { ...pendingSteps[j], answered: summary };
                  break;
                }
              }
            }
          } else if (ev.type === 'thinking.complete') {
            const txt = String(d.text || '').trim();
            const sNum = Number(d.step || 0) || replayStep || 1;
            if (txt) pendingSteps.push({ kind: 'thinking', text: txt, stepNumber: sNum });
          } else if (ev.type === 'step.end') {
            const usage = (d.usage || {}) as Record<string, number>;
            if (usage.input_tokens) ctxTok = Number(usage.input_tokens);
            const cached = Number(usage.cached_tokens || usage.cache_read_input_tokens || 0);
            if (cached > 0) cachedTok = cached;
            if (!loadedTtft && Number(d.ttft_ms || 0) > 0) loadedTtft = Math.round(Number(d.ttft_ms));
            if (Number(d.tok_per_sec || 0) > 0) loadedTps = Number(d.tok_per_sec);
          } else if (ev.type === 'system.recap') {
            flushWorking();
            const recapText = String(d.recap || '').trim();
            if (recapText) next.push({ id: nextId('recap'), kind: 'recap', text: recapText });
          } else if (ev.type === 'run.end') {
            replayedPendingQuestion = null;
            flushWorking();
            const out = String(d.output || '').trim();
            if (out) next.push({ id: nextId('a'), kind: 'assistant', text: out, timestamp: typeof ev.ts === 'number' ? ev.ts * 1000 : undefined });
            const usage = (d.usage || {}) as Record<string, number>;
            const cached = Number(usage.cached_tokens || usage.cache_read_input_tokens || 0);
            if (cached > 0) cachedTok = cached;
            if (Number(d.ttft_ms || 0) > 0) loadedTtft = Math.round(Number(d.ttft_ms));
            if (Number(d.tok_per_sec || 0) > 0) loadedTps = Number(d.tok_per_sec);
          } else if (ev.type === 'session.reverted') {
            pendingSteps = [];
            const targetTurn = Number(d.user_turn_index ?? -1);
            if (targetTurn >= 0) {
              let seenU = 0;
              const cutIdx = next.findIndex((item) => {
                if (item.kind !== 'user') return false;
                if (seenU === targetTurn) return true;
                seenU++;
                return false;
              });
              if (cutIdx !== -1) next.splice(cutIdx);
            }
          }
        }
        flushWorking();
        loadedEntries = next;
      } else {
        loadedEntries = (hist.messages || []).map((m) => ({ id: nextId('m'), kind: m.role === 'user' ? 'user' : 'assistant', text: m.content }));
      }
      mutateSession(sid, (cur) => {
        if (!cur.streaming) {
          cur.entries = loadedEntries;
          cur.todos = loadedTodos;
          cur.pendingQuestion = replayedPendingQuestion;
          cur.contextTokens = ctxTok;
          cur.cachedTokens = cachedTok;
          cur.ttftMs = loadedTtft;
          cur.tokPerSec = loadedTps;
        }
      });
      if (hist.active_run_id) {
        const ctrl = new AbortController();
        const startMs = performance.now();
        const firstRef = { v: 0 };
        mutateSession(sid, (cur) => {
          cur.streaming = true;
          cur.runId = hist.active_run_id || '';
          cur.streamStartedAt = cur.streamStartedAt || Date.now();
          cur.abortCtrl = ctrl;
        });
        try {
          for await (const ev of api.streamEvents({
            sessionId: sid,
            runId: hist.active_run_id,
            since: hist.last_event_seq,
            signal: ctrl.signal,
          })) {
            applyEvent(sid, ev, startMs, firstRef);
          }
        } catch (err) {
          if ((err as { name?: string }).name === 'AbortError') {
            mutateSession(sid, (cur) => { cur.canContinue = true; });
          }
        } finally {
          mutateSession(sid, (cur) => {
            cur.streaming = false;
            cur.streamStartedAt = null;
            cur.queuedSteers = [];
            cur.abortCtrl = null;
            cur.runId = '';
          });
          await refreshMeta();
        }
      }
    } catch (err) {
      if (sessionIdRef.current !== sid) return;
      mutateSession(sid, (cur) => {
        cur.entries = [{ id: nextId('e'), kind: 'error', text: String(err) }];
      });
    }
  };

  const closeTab = (id: string) => {
    setTabs((prev) => {
      if (prev.length <= 1) return prev;
      const idx = prev.findIndex((t) => t.id === id);
      const next = prev.filter((t) => t.id !== id);
      if (id === sessionId) {
        const fallback = next[Math.min(idx, next.length - 1)];
        if (fallback) void resumeSession(fallback.id);
      }
      return next;
    });
  };

  const pct = contextWindow > 0 ? Math.round((contextTokens / contextWindow) * 100) : 0;

  return (
    <div ref={appShellRef} className="app-shell">
      <HeaderBar
        tabs={tabs}
        activeId={sessionId}
        status={streaming ? 'streaming' : status}
        updateInfo={updateInfo}
        updatePhase={updatePhase}
        onApplyUpdate={() => void handleApplyUpdate()}
        onSelectTab={(id) => void resumeSession(id)}
        onCloseTab={closeTab}
        onNewSession={startNewSession}
        onToggleSidebar={() => setShowSidebar((v) => !v)}
        onToggleFiles={() => {
          setFilesMounted(true);
          setRightPanel((p) => (p === 'files' ? null : 'files'));
        }}
        filesOpen={rightPanel === 'files'}
        onToggleBrowser={() => setRightPanel((p) => (p === 'browser' ? null : 'browser'))}
        browserOpen={rightPanel === 'browser'}
        onOpenSettings={() => setModal('settings')}
      />
      <div className="workspace">
        <Sidebar
          visible={showSidebar}
          api={api}
          sessions={sessions}
          activeId={sessionId}
          todos={todos}
          onSelectSession={(sid) => {
            setShowProvidersPage(false);
            setShowPluginsPage(false);
            setModal(null);
            void resumeSession(sid);
          }}
          onNewSession={() => {
            setShowProvidersPage(false);
            setShowPluginsPage(false);
            setModal(null);
            startNewSession();
          }}
          onOpenProviders={() => {
            setShowPluginsPage(false);
            setModal(null);
            setShowProvidersPage(true);
          }}
          onOpenModal={(v) => {
            setShowProvidersPage(false);
            if (v === 'extensions') {
              setModal(null);
              setShowPluginsPage(true);
            } else {
              setShowPluginsPage(false);
              setModal(v);
            }
          }}
          onPickWorkspace={async () => {
            try {
              const r = await api.pickWorkspace({ initial_dir: workspaceRoot || undefined, auto_apply: true });
              if (!r.cancelled) {
                await refreshMeta();
                pushToast(`Workspace: ${r.workspace_root}`, 'ok');
              }
            } catch (e) {
              pushToast(String(e), 'err');
            }
          }}
          onOpenInNewTab={(sid, title) => {
            setTabs((prev) => (prev.some((t) => t.id === sid) ? prev : [...prev, { id: sid, title }]));
            void resumeSession(sid);
          }}
          onSessionsChanged={refreshMeta}
          onSessionRenamed={(sid, title) => {
            setTabs((prev) => prev.map((t) => (t.id === sid ? { ...t, title } : t)));
          }}
          onSessionDeleted={(sid) => {
            sessionStatesRef.current.delete(sid);
            setTabs((prev) => {
              const kept = prev.filter((t) => t.id !== sid);
              if (kept.length > 0) return kept;
              return prev;
            });
            if (sid === sessionId) {
              const nextOther = sessions.find((s) => s.session_id !== sid && !s.archived);
              if (nextOther) void resumeSession(nextOther.session_id);
              else startNewSession();
            }
          }}
          onToast={pushToast}
        />
        <div className={`chat-col${isEmptySession && !showProvidersPage && !showPluginsPage && !modal ? ' has-particles' : ''}`}>
          {showProvidersPage ? (
            <Suspense fallback={null}>
              <ProvidersPage
                api={api}
                activeModel={provider && modelId ? `${provider}:${modelId}` : modelId}
                onSelectModel={async (spec) => {
                  await api.updateSettings({ model: spec, session_id: sessionId });
                  await refreshMeta();
                }}
                onClose={() => {
                  setShowProvidersPage(false);
                  void refreshMeta();
                }}
                onToast={pushToast}
              />
            </Suspense>
          ) : showPluginsPage ? (
            <Suspense fallback={null}>
              <PluginsPage
                api={api}
                onClose={() => {
                  setShowPluginsPage(false);
                  void refreshMeta();
                }}
                onTryPrompt={(promptText) => {
                  setShowPluginsPage(false);
                  setDraftOverride(promptText);
                }}
                onChanged={() => void refreshMeta()}
                onToast={pushToast}
              />
            </Suspense>
          ) : modal ? (
            <SettingsModal
              view={modal}
              api={api}
              sessionId={sessionId}
              onNavigate={setModal}
              onOpenProvidersPage={() => {
                setModal(null);
                setShowProvidersPage(true);
              }}
              onOpenPluginsPage={() => {
                setModal(null);
                setShowPluginsPage(true);
              }}
              onSettingsChanged={refreshMeta}
              onToast={pushToast}
            />
          ) : (
            <>
              {(() => {
            const activePortalSub = activePortalTaskId
              ? sessionSubagents.find((s) => s.task_id === activePortalTaskId) || null
              : null;
            if (activePortalSub) {
              return (
                <div className="transcript-wrap">
                  <main className="transcript">
                    <SubagentPortalView
                      api={api}
                      subagent={activePortalSub}
                      siblings={sessionSubagents}
                      parentStreaming={streaming}
                      onBack={() => setActivePortalTaskId(null)}
                      onSelectSibling={(sub) => setActivePortalTaskId(sub.task_id)}
                      onInterrupt={async (tid) => {
                        try {
                          await api.interruptSubagent(tid);
                          pushToast(`Stopped subagent ${activePortalSub.label || tid}`, 'info');
                          const res = await api.subagents(sessionId);
                          setSessionSubagents(res.subagents || []);
                        } catch (err) {
                          pushToast(String(err), 'err');
                        }
                      }}
                      onOpenFile={handleOpenFileInViewer}
                      onToast={(m) => pushToast(m, 'ok')}
                    />
                  </main>
                </div>
              );
            }
            return (
              <div className="transcript-wrap">
                <main ref={transcriptRef} className="transcript" onScroll={handleTranscriptScroll}>
                  {entries.length === 0 ? (
                    <div className="welcome-hero">
                      <h1>zero<span>harness</span></h1>
                      <p>Type <code>/</code> for commands · <code>@</code> to mention files</p>
                      {hasConfiguredProvider ? (
                        <div className="starter-chips">
                          {[
                            { label: 'Audit codebase', prompt: 'Explore this workspace and summarize the architecture and key modules.' },
                            { label: 'Fix failing tests', prompt: 'Run the test suite and fix any failing tests.' },
                            { label: 'Create a connector', prompt: '/connector' },
                            { label: 'Plan a feature', prompt: 'Enter plan mode and help me design the next feature.' },
                          ].map((chip) => (
                            <button
                              key={chip.label}
                              type="button"
                              className="starter-chip"
                              onClick={() => void sendPrompt(chip.prompt, [])}
                            >
                              {chip.label}
                            </button>
                          ))}
                        </div>
                      ) : (
                        <button
                          type="button"
                          className="welcome-connect-btn"
                          onClick={() => setShowProvidersPage(true)}
                        >
                          Connect a provider to start →
                        </button>
                      )}
                    </div>
                  ) : (
                    <>
                      {(() => {
                        let uIdx = 0;
                        return entries.map((e, entryIdx) => {
                          const idx = e.kind === 'user' ? uIdx++ : undefined;
                          return (
                            <MessageItem
                              key={e.id}
                              entry={e}
                              userTurnIndex={idx}
                              isStreaming={streaming && entryIdx === entries.length - 1}
                              onToast={(m) => pushToast(m, 'ok')}
                              onRevert={(i) => void revertMessage(i)}
                              onRetry={(i) => void retryMessage(i)}
                              onAnswerQuestion={(id, ans) => {
                                updateSessionEntries(sessionIdRef.current, (prev) => prev.map((it) => (it.id === id ? { ...it, answered: ans } : it)));
                                void sendPrompt(ans, []);
                              }}
                              onSendFollowup={(msg) => void sendPrompt(msg, [])}
                              onOpenSettings={() => setModal('settings')}
                              onOpenFile={handleOpenFileInViewer}
                              onPreviewImage={setPreviewImage}
                            />
                          );
                        });
                      })()}
                      {streaming && entries[entries.length - 1]?.kind === 'user' && (
                        <div className="feed-whisper">
                          <span className="feed-whisper-btn">
                            <Loader2 size={12} className="feed-ico spin" />
                            <span className="working-shimmer">Thinking…</span>
                          </span>
                        </div>
                      )}
                      <SubagentPillRow
                        subagents={sessionSubagents}
                        onDive={(sub) => setActivePortalTaskId(sub.task_id)}
                      />
                    </>
                  )}
                </main>
                {showJumpBottom && (
                  <button className="jump-bottom-btn" onClick={jumpToBottom} aria-label="Jump to bottom">
                    ↓ Jump to bottom
                  </button>
                )}
              </div>
            );
          })()}
          {pendingApproval && (
            <div
              style={{
                margin: '0 auto 10px',
                width: 'calc(100% - 32px)',
                maxWidth: 820,
                border: '1px solid #262626',
                borderRadius: 12,
                background: '#0a0a0a',
                padding: '12px 14px',
                boxShadow: '0 8px 24px rgba(0, 0, 0, 0.45)',
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, marginBottom: 8 }}>
                <span
                  style={{
                    fontFamily: 'var(--font-mono)',
                    fontSize: 11,
                    fontWeight: 600,
                    padding: '3px 9px',
                    borderRadius: 999,
                    border: `1px solid ${pendingApproval.access === 'plan' ? '#22c55e' : '#f59e0b'}`,
                    background: pendingApproval.access === 'plan' ? 'rgba(34, 197, 94, 0.1)' : 'rgba(245, 158, 11, 0.1)',
                    color: pendingApproval.access === 'plan' ? '#4ade80' : '#fbbf24',
                  }}
                >
                  {pendingApproval.access === 'plan' ? 'Plan Approval Required' : `Approval required · ${pendingApproval.access}`}
                </span>
                <span style={{ fontFamily: 'var(--font-mono)', fontSize: 12, color: '#ffffff', fontWeight: 600 }}>
                  {pendingApproval.tool}
                </span>
              </div>
              <pre
                style={{
                  margin: '0 0 10px',
                  padding: '8px 10px',
                  borderRadius: 8,
                  background: '#111111',
                  border: '1px solid #1f1f1f',
                  color: '#d1d5db',
                  fontFamily: pendingApproval.access === 'plan' ? 'var(--font-sans)' : 'var(--font-mono)',
                  fontSize: pendingApproval.access === 'plan' ? 12.5 : 11.5,
                  maxHeight: 220,
                  overflow: 'auto',
                  whiteSpace: 'pre-wrap',
                  wordBreak: 'break-word',
                }}
              >
                {pendingApproval.access === 'plan' && typeof pendingApproval.args?.plan === 'string'
                  ? pendingApproval.args.plan
                  : JSON.stringify(pendingApproval.args, null, 2)}
              </pre>
              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
                <button
                  type="button"
                  className="pill-btn"
                  onClick={async () => {
                    const targetSid = sessionIdRef.current;
                    const cid = pendingApproval.callId;
                    try {
                      await api.resolveApproval(cid, false);
                    } finally {
                      mutateSession(targetSid, (st) => { st.pendingApproval = null; });
                    }
                  }}
                >
                  {pendingApproval.access === 'plan' ? 'Revise Plan' : 'Deny'}
                </button>
                <button
                  type="button"
                  style={{
                    fontSize: 11.5,
                    padding: '6px 13px',
                    borderRadius: 8,
                    border: 'none',
                    background: '#22c55e',
                    color: '#000000',
                    fontWeight: 600,
                    cursor: 'pointer',
                  }}
                  onClick={async () => {
                    const targetSid = sessionIdRef.current;
                    const cid = pendingApproval.callId;
                    try {
                      await api.resolveApproval(cid, true);
                    } finally {
                      mutateSession(targetSid, (st) => { st.pendingApproval = null; });
                    }
                  }}
                >
                  {pendingApproval.access === 'plan' ? 'Approve Plan & Execute' : 'Approve'}
                </button>
              </div>
            </div>
          )}
          {pendingQuestion && (
            <QuestionCard
              pending={pendingQuestion}
              onSubmit={async ({ answers, selected, custom, secretValue }) => {
                const targetSid = sessionIdRef.current;
                const qid = pendingQuestion.questionId;
                const wasNonBlocking = pendingQuestion.blocking === false;
                try {
                  if (pendingQuestion.isSecret && secretValue) {
                    await api.answerQuestion(qid, {
                      secret_value: secretValue,
                      key_name: pendingQuestion.keyName,
                      file_path: pendingQuestion.filePath,
                      format: pendingQuestion.secretFormat || 'dotenv',
                      custom,
                      skipped: false,
                    });
                    pushToast(`Saved ${pendingQuestion.keyName || 'secret'}`, 'ok');
                  } else if (pendingQuestion.isSecret && custom) {
                    await api.answerQuestion(qid, { custom, skipped: true });
                  } else {
                    const res = (await api.answerQuestion(qid, { answers, selected, custom, skipped: false })) as { steered?: boolean };
                    if (wasNonBlocking && res && res.steered === false) {
                      const ansText = Object.values(answers).filter(Boolean).join(', ') || [...selected, custom].filter(Boolean).join(', ');
                      if (ansText) void sendPrompt(ansText, [], { continueRun: true });
                    }
                  }
                } catch {
                  // Clear stale question if server timed out or restarted
                } finally {
                  mutateSession(targetSid, (st) => { st.pendingQuestion = null; });
                }
              }}
              onSkip={async () => {
                const targetSid = sessionIdRef.current;
                const qid = pendingQuestion.questionId;
                try {
                  await api.answerQuestion(qid, { skipped: true });
                } catch {
                  // Clear stale question if server timed out or restarted
                } finally {
                  mutateSession(targetSid, (st) => { st.pendingQuestion = null; });
                }
              }}
            />
          )}
          <MissionDock
            todos={todos}
            streaming={streaming}
            onDismiss={() => {
              const sid = sessionIdRef.current;
              mutateSession(sid, (st) => { st.todos = []; });
              void api.clearTodos(sid).catch(() => {});
            }}
          />
          <Composer
            sessionId={sessionId}
            commands={slashCommands}
            onPreviewImage={setPreviewImage}
            mode={permissionMode}
            modelLabel={`${shortModel}${provider ? ` ${provider}` : ''}`}
            thinkingDepth={thinkingDepth}
            supportedEfforts={supportedEfforts}
            defaultEffort={defaultEffort}
            genuiEnabled={genuiEnabled}
            canContinue={canContinue}
            draftOverride={draftOverride}
            onClearDraftOverride={() => setDraftOverride(undefined)}
            queuedImages={queuedImages}
            onConsumeQueuedImages={() => setQueuedImages([])}
            streaming={streaming}
            streamStartedAt={streamStartedAt}
            queuedSteers={queuedSteers}
            onForceSteer={async () => {
              const targetSid = sessionIdRef.current;
              try {
                await api.steerSession(targetSid, '', true);
                pushToast('Force-steering active step...', 'info');
              } catch (err) {
                pushToast(String(err), 'err');
              }
            }}
            onCancelSteer={async () => {
              const targetSid = sessionIdRef.current;
              try {
                await api.cancelSteer(targetSid);
                mutateSession(targetSid, (st) => { st.queuedSteers = []; });
                pushToast('Queued steer cancelled', 'info');
              } catch (err) {
                pushToast(String(err), 'err');
              }
            }}
            onSend={(t, imgs) => void sendPrompt(t, imgs)}
            onContinue={() => void sendPrompt('', [], { continueRun: true })}
            onCancel={() => {
              const targetSid = sessionIdRef.current;
              const st = getSessionState(targetSid);
              st.abortCtrl?.abort();
              if (st.runId) void api.cancelRun(st.runId).catch(() => {});
              void api.cancelSession(targetSid).catch(() => {});
              mutateSession(targetSid, (cur) => {
                cur.pendingQuestion = null;
                cur.streaming = false;
                cur.streamStartedAt = null;
                cur.queuedSteers = [];
                cur.canContinue = true;
              });
            }}
            onOpenModels={() => setModal('models')}
            onSelectPermission={async (mode) => {
              await Promise.all([
                api.setPermission(sessionId, mode).catch(() => {}),
                api.updateSettings({ permission_mode: mode }).catch(() => {}),
              ]);
              setPermissionMode(mode);
              pushToast(`Permission: ${mode}`, 'info');
            }}
            onSelectThinking={async (depth) => {
              const res = await api.setThinking(sessionId, depth).catch(() => null) as { thinking_depth?: string } | null;
              const applied = res?.thinking_depth || depth;
              setThinkingDepth(applied);
              pushToast(`Thinking: ${applied}`, 'info');
            }}
            onToggleGenui={async () => {
              const next = !genuiEnabled;
              await api.updateSettings({ genui_enabled: next }).catch(() => {});
              setGenuiEnabled(next);
              pushToast(`Intelligent UI ${next ? 'ON' : 'OFF'}`, 'ok');
            }}
            onSlash={async (line) => {
              const parts = line.trim().split(/\s+/);
              const cmd = (parts[0] || '').toLowerCase();
              const sub = (parts[1] || '').toLowerCase();
              const arg = parts.slice(2).join(' ').trim();
              if (cmd === '/models') setModal('models');
              else if (cmd === '/providers') setShowProvidersPage(true);
              else if (cmd === '/connectors' || cmd === '/plugins') setShowPluginsPage(true);
              else if (cmd === '/workspace') setModal('workspace');
              else if (cmd === '/continue') void sendPrompt('', [], { continueRun: true });
              else if (cmd === '/settings') setModal('settings');
              else if (cmd === '/plugin') {
                if (!sub) {
                  setShowPluginsPage(true);
                } else {
                  const targetSid = sessionIdRef.current;
                  try {
                    pushToast(sub === 'marketplace' ? 'Updating marketplace...' : 'Running /plugin...', 'info');
                    const r = await api.runSlashCommand(line, targetSid);
                    const msg = r.output || r.error || 'Done';
                    updateSessionEntries(targetSid, (prev) => [
                      ...prev,
                      { id: nextId('p'), kind: 'assistant', text: msg },
                    ]);
                    pushToast(sub === 'install' ? 'Plugin installed' : 'Plugin command complete', 'ok');
                    void refreshMeta();
                  } catch (e) {
                    pushToast(String(e), 'err');
                  }
                }
              }
              else if (cmd === '/automation') setModal('automations');
              else if (cmd === '/config') setModal('settings');
              else if (cmd === '/recap') {
                const targetSid = sessionIdRef.current;
                try {
                  const r = await api.requestRecap(targetSid, { force: true });
                  if (r?.recap) {
                    updateSessionEntries(targetSid, (prev) => [...prev, { id: nextId('recap'), kind: 'recap', text: r.recap || '' }]);
                  } else {
                    pushToast('No completed turn to recap yet', 'info');
                  }
                } catch (e) {
                  pushToast(String(e), 'err');
                }
              }
              else if (cmd === '/new') startNewSession();
              else if (cmd === '/clear') updateSessionEntries(sessionIdRef.current, () => []);
              else if (cmd === '/reload') {
                const targetSid = sessionIdRef.current;
                const r = await api.reload(true).catch((e) => ({ ok: false, error: String(e) }));
                updateSessionEntries(targetSid, (prev) => [...prev, { id: nextId('r'), kind: 'assistant', text: `Hot reload: \`${JSON.stringify(r)}\`` }]);
                pushToast(r.ok ? 'Runtime reloaded' : 'Reload failed', r.ok ? 'ok' : 'err');
              } else {
                const targetSid = sessionIdRef.current;
                try {
                  const res = await api.runSlashCommand(line, targetSid);
                  if (res.title) {
                    setTabs((prev) => prev.map((t) => (t.id === targetSid ? { ...t, title: res.title! } : t)));
                  }
                  if (res.new_session_id) {
                    setTabs((prev) => [...prev, { id: res.new_session_id!, title: `Branch ${targetSid.slice(-4)}` }]);
                    void resumeSession(res.new_session_id);
                  }
                  if (res.output) {
                    updateSessionEntries(targetSid, (prev) => [...prev, { id: nextId('c'), kind: 'assistant', text: res.output, timestamp: Date.now() }]);
                  }
                  if (res.run_prompt) {
                    if (res.run_prompt.trim().startsWith('/')) {
                      const sub = await api.runSlashCommand(res.run_prompt.trim(), targetSid);
                      if (sub.output) {
                        updateSessionEntries(targetSid, (prev) => [...prev, { id: nextId('c'), kind: 'assistant', text: sub.output, timestamp: Date.now() }]);
                      }
                      if (sub.run_prompt) {
                        void sendPrompt(sub.run_prompt, []);
                      }
                    } else {
                      void sendPrompt(res.run_prompt, []);
                    }
                  }
                } catch (e) {
                  pushToast(String(e), 'err');
                }
              }
            }}
          />
          <footer className="footer-bar">
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
              <button
                style={{ border: 'none', background: 'transparent', padding: 0, font: 'inherit', color: 'var(--text-muted)' }}
                title={`${workspaceRoot || 'Select workspace'} · ${sessionId}`}
                onClick={async () => {
                  try {
                    const r = await api.pickWorkspace({ initial_dir: workspaceRoot || undefined, auto_apply: true });
                    if (!r.cancelled) {
                      await refreshMeta();
                      pushToast(`Workspace: ${r.workspace_root}`, 'ok');
                    }
                  } catch (e) {
                    pushToast(String(e), 'err');
                  }
                }}
              >
                {(workspaceRoot.replace(/\\/g, '/').split('/').filter(Boolean).pop()) || 'workspace'}
              </button>
            </span>
            <span
              className="footer-metrics"
              title={`TTFT: ${ttftMs > 0 ? `${ttftMs} ms` : '-'} · Speed: ${tokPerSec > 0 ? `${tokPerSec.toFixed(1)} tok/s` : '-'} · Cached: ${cachedTokens}`}
            >
              <span>
                ctx {(contextTokens / 1000).toFixed(1)}k
                {contextWindow > 0
                  ? ` / ${contextWindow >= 1_000_000 ? `${(contextWindow / 1_000_000).toFixed(0)}M` : `${Math.round(contextWindow / 1000)}k`} (${pct}%)`
                  : ''}
              </span>
            </span>
          </footer>
            </>
          )}
        </div>
        {rightPanel === 'browser' && (
          <Suspense fallback={null}>
            <BrowserPanel
              visible
              api={api}
              liveState={browserState}
              onStateChange={setBrowserState}
              onAttachScreenshot={(img) => {
                setQueuedImages((prev) => [...prev, img]);
                pushToast('Attached browser screenshot to chat', 'ok');
              }}
              onSwitchToFiles={() => {
                setFilesMounted(true);
                setRightPanel('files');
              }}
              onClose={() => setRightPanel(null)}
            />
          </Suspense>
        )}
        {filesMounted && (
          <Suspense fallback={null}>
            <FileExplorerPanel
              visible={rightPanel === 'files'}
              api={api}
              workspaceRoot={workspaceRoot}
              lastFileChange={lastFileChange}
              fileToOpen={fileOpenReq}
              onSwitchToBrowser={() => setRightPanel('browser')}
              onClose={() => setRightPanel(null)}
              onToast={pushToast}
            />
          </Suspense>
        )}
      </div>
      {previewImage && (
        <div
          className="img-lightbox-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label={`Image preview: ${previewImage.filename}`}
          onClick={() => setPreviewImage(null)}
        >
          <div className="img-lightbox-card" onClick={(e) => e.stopPropagation()}>
            <div className="img-lightbox-head">
              <span className="img-lightbox-name">{previewImage.filename}</span>
              <button
                type="button"
                className="img-lightbox-close"
                aria-label="Close image preview"
                onClick={() => setPreviewImage(null)}
              >
                ×
              </button>
            </div>
            <img
              className="img-lightbox-img"
              src={`data:${previewImage.mime_type};base64,${previewImage.data_base64}`}
              alt={previewImage.filename}
            />
          </div>
        </div>
      )}
      <ToastStack items={toasts} onDismiss={(id) => setToasts((prev) => prev.filter((t) => t.id !== id))} />
    </div>
  );
}

// Copyright (c) 2026 TrixSec - MIT License
// File: web-app/src/App.tsx - Root composition for ZeroHarness React Vanta Black Web UI.

import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { HarnessApi } from './api';
import type { BrowserState } from './components/BrowserPanel';
import { Composer } from './components/Composer';
import { HeaderBar, type TabItem, type UpdateBannerInfo } from './components/HeaderBar';
import { MessageItem } from './components/MessageItem';
import { QuestionCard, type PendingQuestionState } from './components/QuestionCard';
import { SettingsModal, type ModalView } from './components/SettingsModal';
import { Sidebar } from './components/Sidebar';
import { ToastStack, type ToastItem } from './components/Toast';
import { particleBackground } from './utils/particleBackground';
import type {
  ChatEntry,
  FlowGraphSpec,
  ImagePayload,
  SessionInfo,
  StreamEvent,
  TodoItem,
  WorkingStep,
} from './types';

const BrowserPanel = lazy(() => import('./components/BrowserPanel').then((m) => ({ default: m.BrowserPanel })));
const FileExplorerPanel = lazy(() => import('./components/FileExplorerPanel').then((m) => ({ default: m.FileExplorerPanel })));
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
  runId: string;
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
    runId: '',
    abortCtrl: null,
  };
}

export function App() {
  const api = useMemo(() => new HarnessApi(), []);
  const [sessionId, setSessionId] = useState(() => `sess_${Math.random().toString(16).slice(2, 14)}`);
  const [tabs, setTabs] = useState<TabItem[]>(() => [{ id: sessionId, title: 'New session' }]);
  const [sessions, setSessions] = useState<SessionInfo[]>([]);
  const [entries, setEntries] = useState<ChatEntry[]>([]);
  const [todos, setTodos] = useState<TodoItem[]>([]);
  const [, setInjections] = useState<string[]>([]);
  const [lastFileChange, setLastFileChange] = useState<{ path: string; ts: number } | null>(null);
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
  const [hasConfiguredProvider, setHasConfiguredProvider] = useState(true);
  const [updateInfo, setUpdateInfo] = useState<UpdateBannerInfo | null>(null);
  const [updatePhase, setUpdatePhase] = useState<'idle' | 'updating' | 'restarting'>('idle');
  const [browserState, setBrowserState] = useState<BrowserState | null>(null);
  const [modal, setModal] = useState<ModalView>(null);
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const [showJumpBottom, setShowJumpBottom] = useState(false);
  const [pendingQuestion, setPendingQuestion] = useState<PendingQuestionState | null>(null);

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

  const refreshMeta = useCallback(async () => {
    try {
      const [h, s, sess, provs] = await Promise.all([
        api.health(),
        api.settings(),
        api.sessions(),
        api.providers('').catch(() => null),
      ]);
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

  useEffect(() => { void refreshMeta(); }, [refreshMeta]);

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

  const handleApplyUpdate = useCallback(async () => {
    if (updatePhase !== 'idle') return;
    const targetVer = updateInfo?.latest_version || 'latest';
    const prevVer = updateInfo?.current_version || '';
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
    const host = appShellRef.current;
    if (!host) return;
    return particleBackground(host);
  }, []);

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
      getSessionState(targetSid).runId = ev.run_id || '';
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
        const copy = [...st.entries];
        const last = copy[copy.length - 1];
        const step: WorkingStep = { kind: 'injection', text: `Context injection: ${label}`, sections };
        if (last && last.kind === 'working') {
          copy[copy.length - 1] = { ...last, steps: [...(last.steps || []), step], liveAction: `Injected ${String(d.source || 'context')}` };
        } else {
          copy.push({ id: nextId('w'), kind: 'working', steps: [step], liveAction: `Injected ${String(d.source || 'context')}` });
        }
        st.entries = copy;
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
        const copy = [...st.entries];
        const last = copy[copy.length - 1];
        if (last && last.kind === 'working') {
          const steps = [...(last.steps || [])];
          const ls = steps[steps.length - 1];
          if (ls && ls.kind === 'thinking') steps[steps.length - 1] = { ...ls, text: ls.text + delta };
          else steps.push({ kind: 'thinking', text: delta });
          copy[copy.length - 1] = { ...last, steps, ttftMs: firstRef.v, liveAction: 'Thinking...' };
        } else {
          copy.push({ id: nextId('w'), kind: 'working', steps: [{ kind: 'thinking', text: delta }], ttftMs: firstRef.v, liveAction: 'Thinking...' });
        }
        st.entries = copy;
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
      const argsPreview = formatPreview(d.args ?? {});
      const step: WorkingStep = {
        kind: 'tool',
        text: toolName,
        callId,
        toolName,
        status: 'running',
        argsPreview,
      };
      const actionLabel = `Running ${toolName.replace(/_/g, ' ')}`;
      updateSessionEntries(targetSid, (prev) => {
        const copy = [...prev];
        const last = copy[copy.length - 1];
        if (last && last.kind === 'working') {
          copy[copy.length - 1] = { ...last, steps: [...(last.steps || []), step], liveAction: actionLabel };
        } else {
          copy.push({ id: nextId('w'), kind: 'working', steps: [step], liveAction: actionLabel });
        }
        return copy;
      });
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
    if (ev.type === 'ui.question') {
      const qid = String(d.question_id || '').trim();
      const rawQs = Array.isArray(d.questions) ? d.questions : [];
      const parsedQs = rawQs
        .filter((item): item is Record<string, unknown> => Boolean(item && typeof item === 'object'))
        .map((item) => ({
          question: String(item.question || '').trim(),
          header: String(item.header || 'Question').trim(),
          multiSelect: Boolean(item.multiSelect ?? item.multi_select),
          options: Array.isArray(item.options)
            ? item.options.map((o) =>
                o && typeof o === 'object'
                  ? {
                      label: String((o as Record<string, unknown>).label || '').trim(),
                      description: String((o as Record<string, unknown>).description || '').trim(),
                      preview: (o as Record<string, unknown>).preview ? String((o as Record<string, unknown>).preview) : undefined,
                    }
                  : { label: String(o).trim(), description: '' },
              ).filter((o) => o.label)
            : [],
        }))
        .filter((item) => item.question);

      const q = parsedQs[0]?.question || String(d.question || '').trim();
      const opts = parsedQs[0]?.options.map((o) => o.label) || (Array.isArray(d.options) ? d.options.map((o) => String(o)) : []);
      const header = parsedQs[0]?.header || (d.header ? String(d.header) : undefined);
      const multiSelect = parsedQs[0]?.multiSelect ?? Boolean(d.multi_select);
      if (q) {
        const questionsList = parsedQs.length
          ? parsedQs
          : [{ question: q, header: header || 'Question', options: opts.map((o) => ({ label: o, description: '' })), multiSelect }];
        const displayQ = questionsList.length > 1
          ? questionsList.map((item, idx) => `${idx + 1}. **${item.header}:** ${item.question}`).join('\n')
          : q;
        mutateSession(targetSid, (st) => {
          if (qid) {
            st.pendingQuestion = { questionId: qid, questions: questionsList, question: q, options: opts, header, multiSelect };
          }
          st.entries = [...st.entries, { id: nextId('q'), kind: 'question', question: displayQ, options: qid ? [] : opts }];
        });
      }
      return;
    }
    if (ev.type === 'ui.question.settled') {
      let summary = '';
      if (d.skipped) {
        summary = 'Skipped';
      } else if (d.answers && typeof d.answers === 'object' && Object.keys(d.answers as object).length > 0) {
        summary = Object.entries(d.answers as Record<string, string>)
          .map(([k, v]) => `${k} → ${v}`)
          .join(' · ');
      } else {
        summary = [...(Array.isArray(d.selected) ? d.selected.map(String) : []), ...(d.custom ? [String(d.custom)] : [])].join(', ');
      }
      mutateSession(targetSid, (st) => {
        st.pendingQuestion = null;
        if (summary) {
          const copy = [...st.entries];
          for (let i = copy.length - 1; i >= 0; i--) {
            if (copy[i].kind === 'question' && !copy[i].answered) {
              copy[i] = { ...copy[i], answered: summary };
              break;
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
          st.entries = [...st.entries, { id: nextId('u'), kind: 'user', text: msg, timestamp: Date.now() }];
        }
      });
      return;
    }
    if (ev.type === 'error') {
      mutateSession(targetSid, (st) => {
        st.pendingQuestion = null;
        st.canContinue = true;
        const cleared = st.entries.map((e) => (e.kind === 'working' && e.liveAction ? { ...e, liveAction: undefined } : e));
        st.entries = [...cleared, { id: nextId('e'), kind: 'error', text: String(d.error || 'error') }];
      });
      return;
    }
    if (ev.type === 'step.end') {
      const usage = (d.usage || {}) as Record<string, number>;
      mutateSession(targetSid, (st) => {
        if (usage.input_tokens) st.contextTokens = Number(usage.input_tokens);
        const cached = Number(usage.cached_tokens || usage.cache_read_input_tokens || 0);
        if (cached > 0) st.cachedTokens = cached;
      });
      return;
    }
    if (ev.type === 'run.end') {
      const usage = (d.usage || {}) as Record<string, number>;
      const cached = Number(usage.cached_tokens || usage.cache_read_input_tokens || 0);
      const durMs = Math.round(performance.now() - startMs);
      const genMs = firstRef.v > 0 ? Math.max(1, durMs - firstRef.v) : durMs;
      const outTok = Number(usage.output_tokens || 0);
      const tpsVal = genMs > 0 && outTok > 0 ? outTok / (genMs / 1000) : 0;
      const tpsStr = tpsVal > 0 ? tpsVal.toFixed(1) : undefined;
      mutateSession(targetSid, (st) => {
        st.pendingQuestion = null;
        if (cached > 0) st.cachedTokens = cached;
        if (tpsVal > 0) st.tokPerSec = tpsVal;
        const copy = st.entries.map((e) => (e.kind === 'working' && e.liveAction ? { ...e, liveAction: undefined } : e));
        const last = copy[copy.length - 1];
        if (last && last.kind === 'assistant') {
          copy[copy.length - 1] = {
            ...last,
            summary: { model: shortModel, duration: `${(durMs / 1000).toFixed(1)}s`, tokPerSec: tpsStr },
          };
        }
        st.entries = copy;
      });
    }
  }, [getSessionState, mutateSession, shortModel, updateSessionEntries]);

  const sendPrompt = async (text: string, images: ImagePayload[], opts?: { continueRun?: boolean }) => {
    const targetSid = sessionIdRef.current;
    const targetState = getSessionState(targetSid);
    if (targetState.pendingQuestion && text.trim() && !opts?.continueRun) {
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
          const sr = await api.steerSession(targetSid, trimmed, false);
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
        const badge = images.length ? ` [${images.map((i) => i.filename).join(', ')}]` : '';
        st.entries = [...st.entries, { id: nextId('u'), kind: 'user', text: text + badge, timestamp: startedWall }];
      }
      st.streaming = true;
      st.streamStartedAt = startedWall;
      st.abortCtrl = ctrl;
    });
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
      pushToast(String(err), 'err');
    }
  };

  const retryMessage = async (userTurnIndex: number) => {
    const targetSid = sessionIdRef.current;
    if (getSessionState(targetSid).streaming) return;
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
      pushToast(String(err), 'err');
    }
  };

  const startNewSession = () => {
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
      const events = hist.events || [];
      let ctxTok = 0;
      let cachedTok = 0;
      let loadedEntries: ChatEntry[] = [];
      if (events.length) {
        const next: ChatEntry[] = [];
        let pendingSteps: WorkingStep[] = [];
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
          } else if (ev.type === 'run.start') {
            flushWorking();
            const p = String(d.prompt || '').replace(/<visual_artifact\b[^>]*>[\s\S]*?<\/visual_artifact>\s*/gi, '').trim();
            if (p) next.push({ id: nextId('u'), kind: 'user', text: p, timestamp: typeof ev.ts === 'number' ? ev.ts * 1000 : undefined });
          } else if (ev.type === 'context.injection') {
            const label = `${String(d.source || 'context')}${d.time_zone ? ` (${String(d.time_zone)})` : ''}`;
            const rawSections = Array.isArray(d.sections) ? d.sections : [];
            const sections = rawSections
              .filter((s): s is Record<string, unknown> => Boolean(s && typeof s === 'object'))
              .map((s) => ({ name: String(s.name || 'section'), text: String(s.text || '') }))
              .filter((s) => s.text.trim().length > 0);
            pendingSteps.push({ kind: 'injection', text: `Context injection: ${label}`, sections });
          } else if (ev.type === 'tool.call') {
            const toolName = String(d.name || 'tool');
            pendingSteps.push({
              kind: 'tool',
              text: toolName,
              callId: String(d.call_id || nextId('tc')),
              toolName,
              status: 'ok',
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
            flushWorking();
            const q = String(d.question || '').trim();
            const opts = Array.isArray(d.options) ? d.options.map((o) => String(o)) : [];
            if (q) next.push({ id: nextId('q'), kind: 'question', question: q, options: opts });
          } else if (ev.type === 'thinking.complete') {
            const txt = String(d.text || '').trim();
            if (txt) pendingSteps.push({ kind: 'thinking', text: txt });
          } else if (ev.type === 'step.end') {
            const usage = (d.usage || {}) as Record<string, number>;
            if (usage.input_tokens) ctxTok = Number(usage.input_tokens);
            const cached = Number(usage.cached_tokens || usage.cache_read_input_tokens || 0);
            if (cached > 0) cachedTok = cached;
          } else if (ev.type === 'system.recap') {
            flushWorking();
            const recapText = String(d.recap || '').trim();
            if (recapText) next.push({ id: nextId('recap'), kind: 'recap', text: recapText });
          } else if (ev.type === 'run.end') {
            flushWorking();
            const out = String(d.output || '').trim();
            if (out) next.push({ id: nextId('a'), kind: 'assistant', text: out, timestamp: typeof ev.ts === 'number' ? ev.ts * 1000 : undefined });
            const usage = (d.usage || {}) as Record<string, number>;
            const cached = Number(usage.cached_tokens || usage.cache_read_input_tokens || 0);
            if (cached > 0) cachedTok = cached;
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
          cur.contextTokens = ctxTok;
          cur.cachedTokens = cachedTok;
        }
      });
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
          onSelectSession={(sid) => void resumeSession(sid)}
          onNewSession={startNewSession}
          onOpenProviders={() => setShowProvidersPage(true)}
          onOpenModal={(v) => setModal(v)}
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
        <div className={`chat-col${isEmptySession ? ' has-particles' : ''}`}>
          <div className="transcript-wrap">
            <main ref={transcriptRef} className="transcript" onScroll={handleTranscriptScroll}>
              {entries.length === 0 ? (
                <div className="welcome-hero">
                  <h1>zero<span>harness</span></h1>
                  <p>Type <code>/</code> for commands</p>
                  {!hasConfiguredProvider && (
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
                (() => {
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
                      />
                    );
                  });
                })()
              )}
            </main>
            {showJumpBottom && (
              <button className="jump-bottom-btn" onClick={jumpToBottom} aria-label="Jump to bottom">
                ↓ Jump to bottom
              </button>
            )}
          </div>
          {pendingQuestion && (
            <QuestionCard
              pending={pendingQuestion}
              onSubmit={async ({ answers, selected, custom }) => {
                const targetSid = sessionIdRef.current;
                const qid = pendingQuestion.questionId;
                try {
                  await api.answerQuestion(qid, { answers, selected, custom, skipped: false });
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
          <Composer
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
              await api.setPermission(sessionId, mode).catch(() => {});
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
              else if (cmd === '/workspace') setModal('workspace');
              else if (cmd === '/continue') void sendPrompt('', [], { continueRun: true });
              else if (cmd === '/settings') setModal('settings');
              else if (cmd === '/plugin') {
                if (sub === 'install' && arg) {
                  try {
                    pushToast('Installing plugin...', 'info');
                    const r = await api.installPlugin(arg);
                    const plug = (r as { plugin?: { name?: string; format?: string; skills?: string[]; mcp_servers?: string[] } }).plugin;
                    const skCount = plug?.skills?.length ?? 0;
                    const mcpCount = plug?.mcp_servers?.length ?? 0;
                    const summary = `${skCount} skill(s), ${mcpCount} tool(s)/MCP(s) added`;
                    updateSessionEntries(sessionIdRef.current, (prev) => [
                      ...prev,
                      {
                        id: nextId('p'),
                        kind: 'assistant',
                        text: plug
                          ? `Installed plugin \`${plug.name}\` (${plug.format || 'generic'}) · **${summary}**${skCount ? ` · skills: ${plug!.skills!.join(', ')}` : ''}${mcpCount ? ` · mcps: ${plug!.mcp_servers!.join(', ')}` : ''}`
                          : `Installed plugin: \`${JSON.stringify(r)}\``,
                      },
                    ]);
                    pushToast(`Installed ${plug?.name || 'plugin'} (${summary})`, 'ok');
                  } catch (e) {
                    pushToast(String(e), 'err');
                  }
                } else {
                  setModal('extensions');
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
                title={`${workspaceRoot || 'Select workspace'} (click to open File Explorer)`}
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
              <span>·</span>
              <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{sessionId}</span>
            </span>
            <span className="footer-metrics">
              <span title="Context tokens">
                ctx {(contextTokens / 1000).toFixed(1)}k
                {contextWindow > 0
                  ? ` / ${contextWindow >= 1_000_000 ? `${(contextWindow / 1_000_000).toFixed(0)}M` : `${Math.round(contextWindow / 1000)}k`} (${pct}%)`
                  : ''}
              </span>
              <span>·</span>
              <span title="Time to first token">ttft {ttftMs > 0 ? `${ttftMs} ms` : '-'}</span>
              <span>·</span>
              <span title="Generation speed">{tokPerSec > 0 ? `${tokPerSec.toFixed(1)} tok/s` : '- tok/s'}</span>
              <span>·</span>
              <span title="Cached prompt tokens">cached {cachedTokens}</span>
            </span>
          </footer>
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
              onSwitchToBrowser={() => setRightPanel('browser')}
              onClose={() => setRightPanel(null)}
              onToast={pushToast}
            />
          </Suspense>
        )}
      </div>
      <SettingsModal
        view={modal}
        api={api}
        onNavigate={setModal}
        onOpenProvidersPage={() => {
          setModal(null);
          setShowProvidersPage(true);
        }}
        onSettingsChanged={refreshMeta}
        onToast={pushToast}
      />
      {showProvidersPage && (
        <Suspense fallback={null}>
          <ProvidersPage
            api={api}
            activeModel={provider && modelId ? `${provider}:${modelId}` : modelId}
            onSelectModel={async (spec) => {
              await api.updateSettings({ model: spec });
              await refreshMeta();
            }}
            onClose={() => {
              setShowProvidersPage(false);
              void refreshMeta();
            }}
            onToast={pushToast}
          />
        </Suspense>
      )}
      <ToastStack items={toasts} onDismiss={(id) => setToasts((prev) => prev.filter((t) => t.id !== id))} />
    </div>
  );
}

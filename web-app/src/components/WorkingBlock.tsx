// Copyright (c) 2026 TrixSec - MIT License
// File: web-app/src/components/WorkingBlock.tsx - Elevated Hairline Feed for both short and 150+ tool long-horizon runs (zero emojis, smart grouping, clickable files).

import {
  AlertCircle,
  ArrowUpRight,
  Brain,
  Check,
  ChevronRight,
  Database,
  FilePenLine,
  FileText,
  Globe,
  Layers,
  ListTodo,
  Loader2,
  Search,
  Terminal,
  Zap,
} from 'lucide-react';
import { useMemo, useState } from 'react';
import type { WorkingStep } from '../types';

const WRITE_TOOLS = new Set([
  'write_file',
  'edit_file',
  'multi_edit',
  'apply_patch',
  'delete_file',
  'move_file',
]);

const READ_TOOLS = new Set(['read_file', 'read_files', 'code_outline', 'lsp']);
const SEARCH_TOOLS = new Set(['glob_files', 'grep_text']);
const CMD_TOOLS = new Set(['run_shell', 'run_python_batch', 'shell_job', 'verify_plan_execution']);
const WEB_TOOLS = new Set(['web_search', 'web_fetch', 'browser']);
const MEMORY_TOOLS = new Set(['memory_read', 'memory_write', 'memory_search']);
const TODO_TOOLS = new Set(['todo_write', 'todo_read']);

type GroupKind = 'thought' | 'read' | 'write' | 'search' | 'cmd' | 'web' | 'memory' | 'todo' | 'steer' | 'question' | 'other';

interface FileRef {
  path: string;
  label: string;
  kind: 'read' | 'write';
}

interface ToolItemDetail {
  id: string;
  toolName: string;
  label: string;
  status: 'running' | 'ok' | 'err';
  filePath?: string;
  argsPreview?: string;
  outputPreview?: string;
}

interface FeedGroup {
  id: string;
  kind: GroupKind;
  folderKey: string;
  title: string;
  meta: string;
  status: 'running' | 'ok' | 'err';
  thoughts: string[];
  narrations: string[];
  files: FileRef[];
  tools: ToolItemDetail[];
  steerText?: string;
}

function parseArgs(raw?: string, structured?: Record<string, unknown>): Record<string, unknown> {
  if (structured && typeof structured === 'object') return structured;
  if (!raw) return {};
  try {
    const obj = JSON.parse(raw);
    return obj && typeof obj === 'object' ? (obj as Record<string, unknown>) : {};
  } catch {
    // Fallback for truncated JSON previews (e.g. large write_file content)
    const fallback: Record<string, unknown> = {};
    for (const key of ['path', 'file_path', 'filename', 'target_file', 'command', 'pattern', 'query', 'url', 'name']) {
      const m = raw.match(new RegExp(`"${key}"\\s*:\\s*"((?:\\\\.|[^"\\\\])*)"`));
      if (m) {
        try {
          fallback[key] = JSON.parse(`"${m[1]}"`);
        } catch {
          fallback[key] = m[1];
        }
      }
    }
    return fallback;
  }
}

function shortPath(rawPath: string): string {
  const clean = rawPath.replace(/\\/g, '/').replace(/\/+$/, '');
  const parts = clean.split('/').filter(Boolean);
  if (parts.length <= 2) return clean;
  return parts.slice(-2).join('/');
}

function folderOf(rawPath: string): string {
  const clean = rawPath.replace(/\\/g, '/').replace(/\/+$/, '');
  const parts = clean.split('/').filter(Boolean);
  if (parts.length <= 1) return '';
  return parts[parts.length - 2] || '';
}

function extractPaths(toolName: string, args: Record<string, unknown>): string[] {
  const out: string[] = [];
  if (toolName === 'read_files' && Array.isArray(args.paths)) {
    for (const p of args.paths) {
      const s = String(p || '').trim();
      if (s) out.push(s);
    }
    return out;
  }
  if (toolName === 'multi_edit' && Array.isArray(args.edits)) {
    for (const e of args.edits) {
      if (e && typeof e === 'object') {
        const s = String((e as Record<string, unknown>).path ?? (e as Record<string, unknown>).file_path ?? '').trim();
        if (s) out.push(s);
      }
    }
    return out;
  }
  const single = String(args.path ?? args.file_path ?? args.filename ?? args.target_file ?? '').trim();
  if (single && (READ_TOOLS.has(toolName) || WRITE_TOOLS.has(toolName))) {
    out.push(single);
  }
  return out;
}

function classifyToolKind(toolName: string): GroupKind {
  if (WRITE_TOOLS.has(toolName)) return 'write';
  if (READ_TOOLS.has(toolName)) return 'read';
  if (SEARCH_TOOLS.has(toolName)) return 'search';
  if (CMD_TOOLS.has(toolName)) return 'cmd';
  if (WEB_TOOLS.has(toolName)) return 'web';
  if (MEMORY_TOOLS.has(toolName)) return 'memory';
  if (TODO_TOOLS.has(toolName)) return 'todo';
  return 'other';
}

function isStepError(step: WorkingStep): boolean {
  if (step.status === 'err') return true;
  const out = (step.outputPreview || '').trim();
  return /^exit=[1-9]\d*\b/i.test(out) || /^exit=timeout/i.test(out) || /^ERROR:/i.test(out);
}

function singleToolLabel(toolName: string, args: Record<string, unknown>): string {
  const paths = extractPaths(toolName, args);
  const first = paths[0] ? shortPath(paths[0]) : '';
  const pattern = String(args.pattern ?? args.query ?? args.glob ?? '').trim();
  const cmd = String(args.command ?? args.cmd ?? '').trim().replace(/\s+/g, ' ');
  const url = String(args.url ?? '').trim();

  switch (toolName) {
    case 'read_file': return first ? `Read ${first}` : 'Read file';
    case 'read_files': return paths.length > 0 ? `Read ${paths.length} files` : 'Read files';
    case 'code_outline': return first ? `Outlined ${first}` : 'Outlined symbols';
    case 'write_file': return first ? `Wrote ${first}` : 'Wrote file';
    case 'edit_file': return first ? `Edited ${first}` : 'Edited file';
    case 'multi_edit': return paths.length > 0 ? `Edited ${paths.length} files` : 'Edited multiple files';
    case 'apply_patch': return first ? `Patched ${first}` : 'Applied patch';
    case 'glob_files': return pattern ? `Found ${pattern.slice(0, 34)}` : 'Found files';
    case 'grep_text': return pattern ? `Searched "${pattern.slice(0, 32)}"` : 'Searched text';
    case 'run_shell': return cmd ? `Ran ${cmd.slice(0, 56)}` : 'Ran command';
    case 'run_python_batch': return 'Ran Python batch';
    case 'web_search': return pattern ? `Web search "${pattern.slice(0, 32)}"` : 'Web search';
    case 'web_fetch': return url ? `Fetched ${url.replace(/^https?:\/\//, '').slice(0, 42)}` : 'Fetched URL';
    case 'memory_read': return 'Read memory';
    case 'memory_write': return args.name ? `Saved memory ${String(args.name)}` : 'Saved memory';
    case 'memory_search': return pattern ? `Searched memory "${pattern.slice(0, 28)}"` : 'Searched memory';
    case 'todo_write': return 'Updated mission plan';
    case 'todo_read': return 'Checked mission plan';
    default: return toolName.replace(/_/g, ' ');
  }
}

function dedupeFiles(files: FileRef[]): FileRef[] {
  const seen = new Map<string, FileRef>();
  for (const f of files) {
    const key = f.path.toLowerCase();
    const prev = seen.get(key);
    if (!prev || (prev.kind === 'read' && f.kind === 'write')) {
      seen.set(key, f);
    }
  }
  return Array.from(seen.values());
}

function buildFeedGroups(steps: WorkingStep[]): FeedGroup[] {
  const groups: FeedGroup[] = [];
  let pendingNarrations: string[] = [];

  const finalizeTitleAndMeta = (g: FeedGroup) => {
    g.files = dedupeFiles(g.files);
    const nTools = g.tools.length;
    const nFiles = g.files.length;

    if (g.kind === 'steer' || g.kind === 'thought') return;

    if (g.kind === 'write') {
      if (nFiles === 1) {
        g.title = `Edited ${g.files[0].label}`;
        g.meta = nTools > 1 ? `${nTools} edits` : '1 file';
      } else if (nFiles > 1) {
        g.title = g.folderKey ? `Wrote ${nFiles} files in ${g.folderKey}/` : `Wrote ${nFiles} files`;
        g.meta = `${nFiles} files`;
      } else {
        g.title = g.tools[0]?.label || 'Modified files';
        g.meta = `${nTools} op${nTools !== 1 ? 's' : ''}`;
      }
      return;
    }

    if (g.kind === 'read') {
      if (nFiles === 1) {
        g.title = `Read ${g.files[0].label}`;
        g.meta = '1 file';
      } else if (nFiles > 1) {
        g.title = g.folderKey ? `Read ${nFiles} files in ${g.folderKey}/` : `Read ${nFiles} files`;
        g.meta = `${nFiles} files`;
      } else {
        g.title = nTools > 1 ? `Read ${nTools} batches` : g.tools[0]?.label || 'Read files';
        g.meta = `${nTools} call${nTools !== 1 ? 's' : ''}`;
      }
      return;
    }

    if (g.kind === 'search') {
      if (nTools === 1) {
        g.title = g.tools[0].label;
        g.meta = '1 search';
      } else {
        g.title = 'Explored codebase';
        g.meta = `${nTools} searches`;
      }
      return;
    }

    if (g.kind === 'cmd') {
      if (nTools === 1) {
        g.title = g.tools[0].label;
        g.meta = g.status === 'running' ? 'running' : g.status === 'err' ? 'failed' : 'exit 0';
      } else {
        const errs = g.tools.filter((t) => t.status === 'err').length;
        g.title = g.tools[nTools - 1].label;
        g.meta = errs > 0 ? `${nTools} runs · ${errs} err` : `${nTools} commands`;
      }
      return;
    }

    if (g.kind === 'todo') {
      g.title = 'Updated mission plan';
      g.meta = nTools > 1 ? `${nTools}×` : '';
      return;
    }

    if (g.kind === 'web') {
      g.title = nTools === 1 ? g.tools[0].label : `Web research (${nTools} queries)`;
      g.meta = `${nTools} call${nTools !== 1 ? 's' : ''}`;
      return;
    }

    if (g.kind === 'memory') {
      g.title = nTools === 1 ? g.tools[0].label : `Memory operations (${nTools})`;
      g.meta = `${nTools} op${nTools !== 1 ? 's' : ''}`;
      return;
    }

    g.title = nTools === 1 ? g.tools[0].label : `${g.tools[0]?.toolName.replace(/_/g, ' ') || 'Tools'} (${nTools})`;
    g.meta = `${nTools} op${nTools !== 1 ? 's' : ''}`;
  };

  for (let i = 0; i < steps.length; i++) {
    const st = steps[i];
    if (st.kind === 'thinking') {
      const t = st.text.trim();
      if (!t) continue;
      const prev = groups[groups.length - 1];
      if (prev && prev.kind === 'thought') {
        prev.thoughts.push(t);
        const firstLine = prev.thoughts[0].replace(/\s+/g, ' ').trim();
        prev.title = firstLine.length > 68 ? `${firstLine.slice(0, 68)}…` : firstLine;
        prev.meta = prev.thoughts.length > 1 ? `${prev.thoughts.length} thoughts` : 'thought';
      } else {
        const firstLine = t.replace(/\s+/g, ' ').trim();
        groups.push({
          id: `th_${i}`,
          kind: 'thought',
          folderKey: '',
          title: firstLine.length > 68 ? `${firstLine.slice(0, 68)}…` : firstLine,
          meta: 'thought',
          status: 'ok',
          thoughts: [t],
          narrations: [],
          files: [],
          tools: [],
        });
      }
      continue;
    }
    if (st.kind === 'narration') {
      const n = st.text.trim();
      if (n) pendingNarrations.push(n);
      continue;
    }
    if (st.kind === 'injection') {
      continue;
    }
    if (st.kind === 'steer') {
      groups.push({
        id: `steer_${i}`,
        kind: 'steer',
        folderKey: '',
        title: st.text.trim() || 'User steered',
        meta: 'steered',
        status: 'ok',
        thoughts: [],
        narrations: pendingNarrations,
        files: [],
        tools: [],
        steerText: st.text.trim(),
      });
      pendingNarrations = [];
      continue;
    }
    if (st.kind === 'question') {
      const qLine = st.text.replace(/\s+/g, ' ').trim();
      groups.push({
        id: `q_${i}`,
        kind: 'question',
        folderKey: '',
        title: qLine.length > 68 ? `${qLine.slice(0, 68)}…` : qLine,
        meta: st.answered ? (st.answered === 'Skipped' ? 'skipped' : 'answered') : 'question',
        status: 'ok',
        thoughts: [st.answered ? `${st.text}\n\nAnswered: ${st.answered}` : st.text],
        narrations: pendingNarrations,
        files: [],
        tools: [],
      });
      pendingNarrations = [];
      continue;
    }

    if (st.kind === 'tool') {
      const toolName = st.toolName || 'tool';
      const args = parseArgs(st.argsPreview, st.args);
      const kind = classifyToolKind(toolName);
      const paths = extractPaths(toolName, args);
      const folderKey = paths[0] ? folderOf(paths[0]) : '';
      const err = isStepError(st);
      const status: 'running' | 'ok' | 'err' = st.status === 'running' ? 'running' : err ? 'err' : 'ok';

      const item: ToolItemDetail = {
        id: st.callId || `tool_${i}`,
        toolName,
        label: singleToolLabel(toolName, args),
        status,
        filePath: paths[0],
        argsPreview: st.argsPreview,
        outputPreview: st.outputPreview,
      };
      const itemFiles: FileRef[] = paths.map((p) => ({
        path: p,
        label: shortPath(p),
        kind: kind === 'write' ? 'write' : 'read',
      }));

      const prev = groups[groups.length - 1];
      const canMerge =
        prev &&
        prev.kind === kind &&
        kind !== 'steer' &&
        (kind === 'search' ||
          kind === 'todo' ||
          kind === 'web' ||
          kind === 'memory' ||
          (kind === 'cmd' && prev.tools.length < 4) ||
          ((kind === 'read' || kind === 'write') &&
            (prev.folderKey === folderKey || !folderKey || !prev.folderKey)));

      if (canMerge) {
        if (!prev.folderKey && folderKey) prev.folderKey = folderKey;
        prev.tools.push(item);
        prev.files.push(...itemFiles);
        if (pendingNarrations.length) {
          prev.narrations.push(...pendingNarrations);
          pendingNarrations = [];
        }
        if (status === 'running') prev.status = 'running';
        else if (status === 'err' && prev.status !== 'running') prev.status = 'err';
      } else {
        groups.push({
          id: `grp_${i}_${item.id}`,
          kind,
          folderKey,
          title: item.label,
          meta: '',
          status,
          thoughts: [],
          narrations: pendingNarrations,
          files: itemFiles,
          tools: [item],
        });
        pendingNarrations = [];
      }
    }
  }

  // Attach any trailing narrations after the last tool call to the last group
  if (groups.length > 0 && pendingNarrations.length > 0) {
    const last = groups[groups.length - 1];
    last.narrations.push(...pendingNarrations);
  }

  for (const g of groups) {
    finalizeTitleAndMeta(g);
  }

  return groups;
}

function GroupIcon({ kind, status }: { kind: GroupKind; status: 'running' | 'ok' | 'err' }) {
  if (status === 'running') return <Loader2 size={13} className="feed-ico spin" />;
  if (kind === 'thought') return <Brain size={13} className="feed-ico thought" />;
  if (kind === 'steer') return <Zap size={13} className="feed-ico amber" />;
  if (status === 'err') return <AlertCircle size={13} className="feed-ico err" />;
  if (kind === 'write') return <FilePenLine size={13} className="feed-ico write" />;
  if (kind === 'cmd') return <Terminal size={13} className="feed-ico amber" />;
  if (kind === 'search') return <Search size={13} className="feed-ico" />;
  if (kind === 'web') return <Globe size={13} className="feed-ico" />;
  if (kind === 'memory') return <Database size={13} className="feed-ico" />;
  if (kind === 'todo') return <ListTodo size={13} className="feed-ico" />;
  return <FileText size={13} className="feed-ico" />;
}

const MAX_VISIBLE_GROUPS = 6;

export function WorkingBlock({
  steps,
  ttftMs,
  liveAction,
  isStreaming,
  onOpenFile,
}: {
  steps: WorkingStep[];
  ttftMs?: number;
  liveAction?: string;
  isStreaming?: boolean;
  onOpenFile?: (filePath: string) => void;
}) {
  const [wholeCollapsed, setWholeCollapsed] = useState(false);
  const [showEarlier, setShowEarlier] = useState(false);
  const [expandedGroupId, setExpandedGroupId] = useState<string | null>(null);
  const [thoughtOnlyOpen, setThoughtOnlyOpen] = useState(false);

  const toolSteps = useMemo(() => steps.filter((s) => s.kind === 'tool'), [steps]);
  const thoughtSteps = useMemo(() => steps.filter((s) => s.kind === 'thinking'), [steps]);
  const questionSteps = useMemo(() => steps.filter((s) => s.kind === 'question'), [steps]);
  const injectionSteps = useMemo(() => steps.filter((s) => s.kind === 'injection'), [steps]);
  const groups = useMemo(() => buildFeedGroups(steps), [steps]);
  const totalWritten = useMemo(() => {
    const s = new Set<string>();
    for (const g of groups) {
      for (const f of g.files) {
        if (f.kind === 'write') s.add(f.path.toLowerCase());
      }
    }
    return s.size;
  }, [groups]);

  const isRunning = Boolean(isStreaming || liveAction || toolSteps.some((t) => t.status === 'running'));

  // Zero-tool turn -> clean whisper Thought toggle
  if (toolSteps.length === 0 && questionSteps.length === 0) {
    const hasContent = thoughtSteps.some((t) => t.text.trim().length > 0) || injectionSteps.length > 0;
    const timingLabel = ttftMs && ttftMs > 0 ? `${(ttftMs / 1000).toFixed(1)}s` : '';
    const open = isRunning || thoughtOnlyOpen;

    return (
      <div className="feed-whisper">
        <button
          type="button"
          className="feed-whisper-btn"
          onClick={() => hasContent && setThoughtOnlyOpen((v) => !v)}
          disabled={!hasContent}
        >
          {isRunning ? <Loader2 size={12} className="feed-ico spin" /> : <Brain size={12} className="feed-ico" />}
          <span>
            {isRunning
              ? liveAction || 'Thinking…'
              : thoughtSteps.length > 0
                ? `Thought${timingLabel ? ` · ${timingLabel}` : ''}`
                : `${injectionSteps.length} context`}
          </span>
          {hasContent && <ChevronRight size={12} className={`zh-chev${open ? ' open' : ''}`} />}
        </button>

        {hasContent && (
          <div className={`zh-collapse${open ? ' open' : ''}`}>
            <div className="zh-collapse-inner">
              <div className="feed-whisper-body">
                {thoughtSteps.map((th, i) => (
                  <div key={i} className="feed-thought-text">
                    {th.text}
                  </div>
                ))}
                {injectionSteps.map((inj, i) => (
                  <div key={`inj-${i}`} className="feed-inj-line">
                    <Layers size={11} />
                    <span>{inj.text}</span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        )}
      </div>
    );
  }

  const isTurnOpen = isRunning || !wholeCollapsed;
  const hiddenCount = !showEarlier && groups.length > MAX_VISIBLE_GROUPS ? groups.length - MAX_VISIBLE_GROUPS : 0;
  const visibleGroups = hiddenCount > 0 ? groups.slice(hiddenCount) : groups;
  const hiddenToolCount = hiddenCount > 0
    ? groups.slice(0, hiddenCount).reduce((sum, g) => sum + g.tools.length, 0)
    : 0;

  return (
    <div className="feed-root">
      {/* Single clean turn header */}
      <div className="feed-head">
        <button
          type="button"
          className="feed-head-btn"
          onClick={() => { if (!isRunning) setWholeCollapsed((v) => !v); }}
          disabled={isRunning}
          aria-expanded={isTurnOpen}
          title={isRunning ? 'Agent is working' : isTurnOpen ? 'Collapse activity log' : 'Expand activity log'}
        >
          {isRunning ? (
            <Loader2 size={13} className="feed-ico spin" />
          ) : (
            <ChevronRight size={13} className={`feed-ico zh-chev${isTurnOpen ? ' open' : ''}`} />
          )}
          {!isRunning && !isTurnOpen && <Check size={13} className="feed-ico write" />}
          <span className="feed-head-title">
            {isRunning ? liveAction || 'Working…' : 'Worked'}
          </span>
          <span className="feed-head-meta">
            {thoughtSteps.length > 0 ? `${thoughtSteps.length} thought${thoughtSteps.length !== 1 ? 's' : ''} · ` : ''}
            {toolSteps.length} tool{toolSteps.length !== 1 ? 's' : ''}
            {questionSteps.length > 0 ? ` · ${questionSteps.length} question${questionSteps.length !== 1 ? 's' : ''}` : ''}
            {totalWritten > 0 ? ` · ${totalWritten} written` : ''}
          </span>
        </button>
      </div>

      {/* Smooth spring collapsible hairline rail */}
      <div className={`zh-collapse${isTurnOpen ? ' open' : ''}`}>
        <div className="zh-collapse-inner">
          <div className="feed-rail">
            {groups.length > MAX_VISIBLE_GROUPS && (
              <button
                type="button"
                className="feed-earlier-btn"
                onClick={() => setShowEarlier((v) => !v)}
              >
                <ChevronRight size={12} className={`zh-chev${showEarlier ? ' open' : ''}`} />
                <span>
                  {showEarlier
                    ? 'Hide earlier groups'
                    : `Show ${hiddenCount} earlier group${hiddenCount !== 1 ? 's' : ''} (${hiddenToolCount} tools)`}
                </span>
              </button>
            )}

            {visibleGroups.map((g, idx) => {
              const isLiveRow = isRunning && idx === visibleGroups.length - 1;
              const isOpen = expandedGroupId === g.id;
              const hasDetails =
                g.thoughts.length > 0 ||
                g.narrations.length > 0 ||
                g.files.length > 0 ||
                g.tools.some((t) => Boolean(t.outputPreview || t.argsPreview));

              if (g.kind === 'steer') {
                return (
                  <div key={g.id} className="feed-steer-row">
                    <Zap size={12} className="feed-ico amber" />
                    <span className="feed-steer-label">Steered:</span>
                    <span className="feed-steer-text">{g.steerText}</span>
                  </div>
                );
              }

              return (
                <div key={g.id} className="feed-row-wrap">
                  {g.narrations.length > 0 && (
                    <div className="feed-narration-note">
                      {g.narrations[g.narrations.length - 1]}
                    </div>
                  )}
                  <button
                    type="button"
                    className={`feed-row${isLiveRow ? ' live' : ''}${isOpen ? ' open' : ''}`}
                    onClick={() => hasDetails && setExpandedGroupId(isOpen ? null : g.id)}
                    disabled={!hasDetails}
                    aria-expanded={isOpen}
                  >
                    <span className="feed-row-left">
                      <GroupIcon kind={g.kind} status={isLiveRow && g.status !== 'err' ? 'running' : g.status} />
                      <span className="feed-row-title">{g.title}</span>
                    </span>
                    <span className="feed-row-right">
                      {g.meta && (
                        <span className={`feed-row-meta ${g.status === 'err' ? 'err' : g.kind}`}>
                          {g.meta}
                        </span>
                      )}
                      {hasDetails && <ChevronRight size={12} className={`feed-chev zh-chev${isOpen ? ' open' : ''}`} />}
                    </span>
                  </button>

                  {hasDetails && (
                    <div className={`zh-collapse${isOpen ? ' open' : ''}`}>
                      <div className="zh-collapse-inner">
                        <div className="feed-row-detail">
                          {g.thoughts.length > 0 && (
                            <div className="feed-detail-thought">
                              <Brain size={12} className="feed-ico" />
                              <div className="feed-thought-text">
                                {g.thoughts.join('\n\n')}
                              </div>
                            </div>
                          )}

                          {g.thoughts.length === 0 && g.narrations.length > 0 && (
                            <div className="feed-detail-thought">
                              <div className="feed-thought-text">{g.narrations.join('\n')}</div>
                            </div>
                          )}

                          {g.files.length > 0 && (
                            <div className="feed-file-chips">
                              {g.files.map((f) => (
                                <button
                                  key={f.path}
                                  type="button"
                                  className={`feed-file-chip ${f.kind}`}
                                  onClick={() => onOpenFile?.(f.path)}
                                  title={`Open ${f.path} in File Viewer`}
                                >
                                  {f.kind === 'write' ? <FilePenLine size={11} /> : <FileText size={11} />}
                                  <span>{f.label}</span>
                                  <ArrowUpRight size={10} />
                                </button>
                              ))}
                            </div>
                          )}

                          {(g.kind === 'cmd' || g.status === 'err' || g.files.length === 0) &&
                            g.tools.map((t) => {
                              if (!t.outputPreview && !t.argsPreview) return null;
                              return (
                                <div key={t.id} className={`feed-tool-out${t.status === 'err' ? ' err' : ''}`}>
                                  <div className="feed-tool-out-head">
                                    <span>{t.label}</span>
                                    {t.status === 'err' && <span className="feed-err-badge">error</span>}
                                  </div>
                                  {t.outputPreview && (
                                    <pre className="feed-tool-pre">{t.outputPreview.slice(0, 650)}</pre>
                                  )}
                                </div>
                              );
                            })}
                        </div>
                      </div>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </div>
  );
}

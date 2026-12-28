// Copyright (c) 2026 TrixSec - MIT License
// File: web-app/src/components/SubagentPortal.tsx - Calm Portal Dive subagent view and inline portal pills (zero emojis, simultaneous parent+subagent aware).

import {
  AlertCircle,
  ArrowLeft,
  ArrowUpRight,
  Cpu,
  GitBranch,
  GitFork,
  Search,
  ShieldCheck,
  Square,
} from 'lucide-react';
import { useEffect, useState } from 'react';
import type { HarnessApi } from '../api';
import type { StreamEvent, SubagentInfo, WorkingStep } from '../types';
import { MessageItem } from './MessageItem';
import { WorkingBlock } from './WorkingBlock';

function formatElapsed(ms: number): string {
  const sec = Math.max(0, Math.round((ms || 0) / 1000));
  if (sec < 60) return `${sec}s`;
  const m = Math.floor(sec / 60);
  const rem = sec % 60;
  return `${m}m ${rem}s`;
}

function formatPreview(val: unknown, limit = 800): string {
  if (val === undefined || val === null) return '';
  if (typeof val === 'string') return val.slice(0, limit);
  try {
    return JSON.stringify(val, null, 2).slice(0, limit);
  } catch {
    return String(val).slice(0, limit);
  }
}

function PresetIcon({ role, worktree, forkContext }: { role: string; worktree?: string; forkContext?: boolean }) {
  const low = (role || '').trim().toLowerCase();
  if (forkContext || low === 'fork') return <GitFork size={12} />;
  if (low === 'verification' || low.includes('verif')) return <ShieldCheck size={12} />;
  if (low === 'explore' || low === 'plan') return <Search size={12} />;
  if (worktree) return <GitBranch size={12} />;
  return <Cpu size={12} />;
}

export function SubagentPillRow({
  subagents,
  onDive,
}: {
  subagents: SubagentInfo[];
  onDive: (sub: SubagentInfo) => void;
}) {
  if (!subagents || subagents.length === 0) return null;
  const runningCount = subagents.filter((s) => s.status === 'running').length;

  return (
    <div className="portal-pill-row-wrap">
      <div className="portal-pill-row-label">
        <span className={`portal-dot${runningCount > 0 ? ' live' : ' done'}`} />
        <span>
          {runningCount > 0
            ? `${runningCount} subagent${runningCount !== 1 ? 's' : ''} working in parallel`
            : `Delegated to ${subagents.length} subagent${subagents.length !== 1 ? 's' : ''}`}
        </span>
      </div>
      <div className="portal-pill-row">
        {subagents.map((s) => {
          const isRun = s.status === 'running';
          const isErr = s.status === 'failed';
          return (
            <button
              key={s.task_id}
              type="button"
              className={`portal-pill${isRun ? ' running' : isErr ? ' err' : ' done'}`}
              onClick={() => onDive(s)}
              title={`Dive into ${s.label || s.role} (${s.task_id})`}
            >
              <span className={`portal-dot${isRun ? ' live' : isErr ? ' err' : ' done'}`} />
              <span className="portal-pill-ico">
                <PresetIcon role={s.role} worktree={s.worktree} forkContext={s.fork_context} />
              </span>
              <span className="portal-pill-name">{s.label || s.role}</span>
              {s.worktree && <span className="portal-pill-wt">{s.worktree}</span>}
              {s.verdict && !isRun ? (
                <span className={`portal-pill-verdict ${s.verdict.toLowerCase()}`}>{s.verdict}</span>
              ) : (
                <span className="portal-pill-time">{formatElapsed(s.elapsed_ms)}</span>
              )}
              <ArrowUpRight size={11} className="portal-pill-arrow" />
            </button>
          );
        })}
      </div>
    </div>
  );
}

export function SubagentPortalView({
  api,
  subagent,
  siblings,
  parentStreaming,
  onBack,
  onSelectSibling,
  onInterrupt,
  onOpenFile,
  onToast,
}: {
  api: HarnessApi;
  subagent: SubagentInfo;
  siblings: SubagentInfo[];
  parentStreaming: boolean;
  onBack: () => void;
  onSelectSibling: (sub: SubagentInfo) => void;
  onInterrupt: (taskId: string) => void;
  onOpenFile: (filePath: string) => void;
  onToast: (msg: string) => void;
}) {
  const [steps, setSteps] = useState<WorkingStep[]>([]);
  const [finalOutput, setFinalOutput] = useState('');
  const [liveAction, setLiveAction] = useState<string | undefined>(undefined);
  const [loading, setLoading] = useState(true);

  const isRunning = subagent.status === 'running';

  // Escape key returns smoothly to Parent
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onBack();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onBack]);

  // Hydrate subagent's own history + subscribe to its live SSE stream while running
  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setSteps([]);
    setFinalOutput('');
    setLiveAction(isRunning ? 'Working…' : undefined);

    const sid = subagent.session_id;
    let stepNum = 0;

    const applyEv = (ev: StreamEvent, curSteps: WorkingStep[]): { steps: WorkingStep[]; output?: string; action?: string } => {
      const d = ev.data || {};
      const next = [...curSteps];
      if (ev.type === 'step.start') {
        const n = Number(d.step || 0);
        stepNum = n > 0 ? n : stepNum + 1;
        return { steps: next };
      }
      if (ev.type === 'thinking.complete') {
        const txt = String(d.text || '').trim();
        const sn = Number(d.step || 0) || stepNum || 1;
        if (txt) next.push({ kind: 'thinking', text: txt, stepNumber: sn });
        return { steps: next, action: 'Thinking…' };
      }
      if (ev.type === 'thinking.delta') {
        const delta = String(d.delta || '');
        const sn = Number(d.step || 0) || stepNum || 1;
        const last = next[next.length - 1];
        if (last && last.kind === 'thinking' && last.stepNumber === sn) {
          next[next.length - 1] = { ...last, text: last.text + delta };
        } else {
          next.push({ kind: 'thinking', text: delta, stepNumber: sn });
        }
        return { steps: next, action: 'Thinking…' };
      }
      if (ev.type === 'tool.call') {
        const toolName = String(d.name || 'tool');
        const sn = Number(d.step || 0) || stepNum || 1;
        next.push({
          kind: 'tool',
          text: toolName,
          stepNumber: sn,
          callId: String(d.call_id || `tc_${next.length}`),
          toolName,
          status: 'running',
          argsPreview: formatPreview(d.args ?? {}),
        });
        return { steps: next, action: `Running ${toolName.replace(/_/g, ' ')}` };
      }
      if (ev.type === 'tool.result') {
        const toolName = String(d.name || 'tool');
        const callId = d.call_id ? String(d.call_id) : '';
        const ok = Boolean(d.ok);
        const outputPreview = formatPreview(d.content ?? d.output ?? d.result ?? d.error ?? '');
        const idx = callId
          ? next.findIndex((s) => s.kind === 'tool' && s.callId === callId)
          : next.findIndex((s) => s.kind === 'tool' && s.toolName === toolName && s.status === 'running');
        if (idx !== -1) {
          next[idx] = { ...next[idx], status: ok ? 'ok' : 'err', outputPreview, spilled: Boolean(d.spill_ref) };
        } else {
          next.push({
            kind: 'tool',
            text: toolName,
            stepNumber: Number(d.step || 0) || stepNum || 1,
            callId: callId || undefined,
            toolName,
            status: ok ? 'ok' : 'err',
            outputPreview,
          });
        }
        return { steps: next };
      }
      if (ev.type === 'run.end') {
        const out = String(d.output || '').trim();
        return { steps: next, output: out, action: undefined };
      }
      return { steps: next };
    };

    void api
      .history(sid)
      .then((hist) => {
        if (cancelled) return;
        let built: WorkingStep[] = [];
        let outText = '';
        for (const ev of hist.events || []) {
          const r = applyEv(ev, built);
          built = r.steps;
          if (r.output) outText = r.output;
        }
        if (!outText && subagent.output_preview) {
          outText = subagent.output_preview;
        }
        setSteps(built);
        setFinalOutput(outText);
        setLoading(false);
      })
      .catch(() => {
        if (!cancelled) setLoading(false);
      });

    // Live SSE subscription for this subagent's session_id
    const es = new EventSource(`/events?session_id=${encodeURIComponent(sid)}&since=latest`);
    es.onmessage = (evt) => {
      if (cancelled) return;
      try {
        const ev = JSON.parse(evt.data) as StreamEvent;
        if (ev.session_id && ev.session_id !== sid) return;
        setSteps((prev) => {
          const r = applyEv(ev, prev);
          if (r.output) setFinalOutput(r.output);
          if (r.action !== undefined || ev.type === 'run.end') setLiveAction(r.action);
          return r.steps;
        });
      } catch {
        // ignore parse errors
      }
    };

    return () => {
      cancelled = true;
      es.close();
    };
  }, [api, subagent.session_id, isRunning, subagent.output_preview]);

  return (
    <div className="portal-view">
      {/* Single calm breadcrumb bar (shows live Parent status simultaneously!) */}
      <div className="portal-breadcrumb">
        <div className="portal-bc-left">
          <button type="button" className="portal-back-btn" onClick={onBack} title="Return to Parent (Esc)">
            <ArrowLeft size={13} />
            <span>Back to Parent</span>
          </button>
          <span className="portal-parent-status" title="Parent agent runs concurrently">
            <span className={`portal-dot${parentStreaming ? ' live' : ' done'}`} />
            <span>{parentStreaming ? 'Parent working' : 'Parent ready'}</span>
          </span>
        </div>

        <div className="portal-bc-right">
          <span className="portal-meta-tag">
            <PresetIcon role={subagent.role} worktree={subagent.worktree} forkContext={subagent.fork_context} />
            <span>{subagent.role}</span>
          </span>
          {subagent.worktree && (
            <span className="portal-meta-tag wt">
              <GitBranch size={11} />
              <span>{subagent.worktree}</span>
            </span>
          )}
          {subagent.fork_context && (
            <span className="portal-meta-tag fork">
              <GitFork size={11} />
              <span>forked</span>
            </span>
          )}
          {subagent.verdict && !isRunning && (
            <span className={`portal-meta-tag verdict ${subagent.verdict.toLowerCase()}`}>
              <span>VERDICT: {subagent.verdict}</span>
            </span>
          )}
          <span className="portal-elapsed">{formatElapsed(subagent.elapsed_ms)}</span>
          {isRunning && (
            <button
              type="button"
              className="portal-stop-btn"
              onClick={() => onInterrupt(subagent.task_id)}
              title="Stop this subagent"
            >
              <Square size={10} />
              <span>Stop</span>
            </button>
          )}
        </div>
      </div>

      {/* Sibling quick-hop strip when multiple subagents exist */}
      {siblings.length > 1 && (
        <div className="portal-siblings">
          {siblings.map((sib) => {
            const active = sib.task_id === subagent.task_id;
            const sibRun = sib.status === 'running';
            return (
              <button
                key={sib.task_id}
                type="button"
                className={`portal-sib-btn${active ? ' active' : ''}`}
                onClick={() => onSelectSibling(sib)}
              >
                <span className={`portal-dot${sibRun ? ' live' : sib.status === 'failed' ? ' err' : ' done'}`} />
                <span>{sib.label || sib.role}</span>
              </button>
            );
          })}
        </div>
      )}

      {/* Calm Full-Canvas Subagent Body */}
      <div className="portal-body">
        <div className="portal-title-row">
          <span className={`portal-dot${isRunning ? ' live' : subagent.status === 'failed' ? ' err' : ' done'}`} />
          <h2>{subagent.label || subagent.role}</h2>
          <span className="portal-task-id">{subagent.task_id}</span>
        </div>

        {subagent.task_preview && (
          <div className="portal-brief">{subagent.task_preview}</div>
        )}

        {loading && steps.length === 0 ? (
          <div className="portal-loading">Connecting to subagent stream…</div>
        ) : steps.length > 0 ? (
          <WorkingBlock
            steps={steps}
            liveAction={isRunning ? liveAction : undefined}
            isStreaming={isRunning}
            onOpenFile={onOpenFile}
          />
        ) : isRunning ? (
          <div className="portal-loading">Subagent starting…</div>
        ) : null}

        {subagent.error && (
          <div className="portal-error">
            <AlertCircle size={13} />
            <span>{subagent.error}</span>
          </div>
        )}

        {finalOutput && (
          <div className="portal-output">
            <MessageItem
              entry={{
                id: `sub_out_${subagent.task_id}`,
                kind: 'assistant',
                text: finalOutput,
              }}
              onToast={onToast}
              onOpenFile={onOpenFile}
            />
          </div>
        )}
      </div>
    </div>
  );
}

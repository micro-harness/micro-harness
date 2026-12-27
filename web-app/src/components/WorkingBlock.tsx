// Copyright (c) 2026 TrixSec - MIT License
// File: web-app/src/components/WorkingBlock.tsx - Compact target-aware tool rows and collapsible Thought/Context blocks.

import { useState } from 'react';
import type { WorkingStep } from '../types';

function shortPath(raw: unknown): string {
  const s = String(raw || '').trim();
  if (!s) return '';
  const parts = s.replace(/\\/g, '/').split('/').filter(Boolean);
  return parts.length <= 2 ? s : parts.slice(-2).join('/');
}

function parseArgs(raw?: string): Record<string, unknown> {
  if (!raw) return {};
  try {
    const obj = JSON.parse(raw);
    return obj && typeof obj === 'object' ? (obj as Record<string, unknown>) : {};
  } catch {
    return {};
  }
}

function formatToolLabel(name?: string, argsPreview?: string, fallback?: string): string {
  if (!name) return fallback || 'Tool call';
  const args = parseArgs(argsPreview);
  const path = shortPath(args.path ?? args.file_path ?? args.filename ?? args.dir ?? args.directory);
  const pattern = String(args.pattern ?? args.query ?? args.glob ?? '').trim();
  const cmd = String(args.command ?? args.cmd ?? '').trim();
  const url = String(args.url ?? '').trim();
  const title = String(args.title ?? '').trim();

  switch (name) {
    case 'read_file': return path ? `Reading ${path}` : 'Reading file';
    case 'read_files': return 'Reading files';
    case 'code_outline': return path ? `Outlining ${path}` : 'Outlining symbols';
    case 'write_file': return path ? `Writing ${path}` : 'Writing file';
    case 'edit_file': return path ? `Editing ${path}` : 'Editing file';
    case 'multi_edit': return 'Editing multiple files';
    case 'apply_patch': return path ? `Patching ${path}` : 'Applying patch';
    case 'ask_user': return 'Asking user';
    case 'automation': return `Automation (${String(args.action ?? 'list')})`;
    case 'plugin_manage': return `Plugins (${String(args.action ?? 'list')})`;
    case 'mcp_manage': return `MCPs (${String(args.action ?? 'list')})`;
    case 'glob_files': return pattern ? `Finding ${pattern}` : (path ? `Listing ${path}` : 'Finding files');
    case 'grep_text': return pattern ? `Searching "${pattern.slice(0, 36)}"` : 'Searching text';
    case 'run_shell': return cmd ? `Running ${cmd.slice(0, 48)}` : 'Running command';
    case 'shell_job': return `Shell job (${String(args.action ?? 'list')})`;
    case 'run_python_batch': return 'Running Python batch';
    case 'web_search': return pattern ? `Searching web "${pattern.slice(0, 36)}"` : 'Searching web';
    case 'web_fetch': return url ? `Fetching ${url.slice(0, 48)}` : 'Fetching URL';
    case 'browser': {
      const act = String(args.action ?? 'snapshot');
      return url ? `Browser ${act}: ${url.slice(0, 36)}` : `Browser (${act})`;
    }
    case 'memory_read': return 'Reading MEMORY.md';
    case 'memory_write': return 'Saving MEMORY.md';
    case 'memory_search': return pattern ? `Searching memory "${pattern.slice(0, 36)}"` : 'Searching memory';
    case 'skill': return args.name ? `Loading skill: ${String(args.name)}` : 'Loading skill';
    case 'todo_write': return 'Updating checklist';
    case 'todo_read': return 'Reading checklist';
    case 'update_goal': return 'Updating goal';
    case 'get_goal': return 'Checking goal';
    case 'spawn_subagent': return 'Spawning subagent';
    case 'check_subagent': return 'Checking subagent';
    case 'wait_for_subagent': return 'Waiting for subagent';
    case 'present_flow_graph': return title ? `FlowGraph: ${title}` : 'Rendering FlowGraph';
    case 'reload_runtime': return 'Hot reloading runtime';
    default: return name.replace(/_/g, ' ');
  }
}

function summarizeOutput(output?: string): string {
  if (!output) return '';
  const clean = output.replace(/\s+/g, ' ').trim();
  if (!clean) return '';
  return clean.length > 72 ? `${clean.slice(0, 72)}...` : clean;
}

function ToolCard({ step }: { step: WorkingStep }) {
  const [expanded, setExpanded] = useState(false);
  const st = step.status || 'ok';
  const hasDetail = Boolean(step.argsPreview || step.outputPreview);
  const label = formatToolLabel(step.toolName, step.argsPreview, step.text);
  const outHint = !expanded && step.outputPreview ? summarizeOutput(step.outputPreview) : '';

  return (
    <div className="tool-row">
      <button
        className="tool-row-head"
        onClick={() => hasDetail && setExpanded((v) => !v)}
        disabled={!hasDetail}
        title={label}
      >
        <span className={`tool-dot ${st}`} />
        <span className="tool-row-title">{label}</span>
        {outHint && <span className="tool-row-sep" />}
        {outHint && <span className="tool-row-preview">{outHint}</span>}
        {step.spilled && <span className="tool-pill amber">spilled</span>}
        {st === 'err' && <span className="tool-pill err">err</span>}
        {st === 'running' && <span className="tool-pill running">run</span>}
        {hasDetail && <span className={`chevron${expanded ? ' open' : ''}`}>▸</span>}
      </button>
      {expanded && (
        <div className="tool-row-body">
          {step.argsPreview && (
            <div className="tool-detail-block">
              <div className="tool-detail-label">Input</div>
              <pre>{step.argsPreview}</pre>
            </div>
          )}
          {step.outputPreview && (
            <div className="tool-detail-block">
              <div className="tool-detail-label">Output</div>
              <pre>{step.outputPreview}</pre>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function ThoughtCard({ step, index, ttftMs }: { step: WorkingStep; index: number; ttftMs?: number }) {
  const [expanded, setExpanded] = useState(false);
  const preview = !expanded ? summarizeOutput(step.text) : '';
  const timing = index === 0 && ttftMs ? ` · ${ttftMs}ms` : '';

  return (
    <div className="tool-row">
      <button
        className="tool-row-head"
        onClick={() => setExpanded((v) => !v)}
        title={`Thought #${index + 1}`}
      >
        <span className="tool-dot ok" />
        <span className="tool-row-title amber">{`Thought #${index + 1}${timing}`}</span>
        {preview && <span className="tool-row-sep" />}
        {preview && <span className="tool-row-preview">{preview}</span>}
        <span className={`chevron${expanded ? ' open' : ''}`}>▸</span>
      </button>
      {expanded && <div className="disclosure-body amber">{step.text}</div>}
    </div>
  );
}

function InjectionCard({ step }: { step: WorkingStep }) {
  const [expanded, setExpanded] = useState(false);
  const sections = step.sections || [];
  const hasDetail = sections.length > 0;
  const preview = !expanded && hasDetail
    ? sections.map((s) => s.name).join(', ')
    : '';

  return (
    <div className="tool-row">
      <button
        className="tool-row-head"
        onClick={() => hasDetail && setExpanded((v) => !v)}
        disabled={!hasDetail}
        title={step.text}
      >
        <span className="tool-dot ok" style={{ background: 'var(--accent-purple)' }} />
        <span className="tool-row-title" style={{ color: 'var(--accent-purple)' }}>{step.text}</span>
        {preview && <span className="tool-row-sep" />}
        {preview && <span className="tool-row-preview">{preview}</span>}
        {hasDetail && <span className={`chevron${expanded ? ' open' : ''}`}>▸</span>}
      </button>
      {expanded && hasDetail && (
        <div className="tool-row-body">
          {sections.map((sec, idx) => (
            <div key={`${sec.name}-${idx}`} className="tool-detail-block">
              <div className="tool-detail-label">{sec.name}</div>
              <pre>{sec.text}</pre>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export function WorkingBlock({ steps, ttftMs, liveAction }: { steps: WorkingStep[]; ttftMs?: number; liveAction?: string }) {
  const [open, setOpen] = useState(false);

  const thinks = steps.filter((s) => s.kind === 'thinking');
  const tools = steps.filter((s) => s.kind === 'tool');
  const injs = steps.filter((s) => s.kind === 'injection');

  const parts: string[] = [];
  if (thinks.length) parts.push(`${thinks.length} thought${thinks.length > 1 ? 's' : ''}`);
  if (tools.length) parts.push(`${tools.length} tool${tools.length > 1 ? 's' : ''}`);
  if (injs.length) parts.push(`${injs.length} context`);
  const summary = parts.join(' · ') || 'working';

  let thinkIdx = 0;

  return (
    <div className="working-wrap">
      <button className="disclosure-toggle" onClick={() => setOpen((v) => !v)}>
        <span className={`chevron${open ? ' open' : ''}`}>▸</span>
        <span>{summary}</span>
        {liveAction && <span className="live-action">· {liveAction}</span>}
      </button>
      {open && (
        <div className="working-inner">
          <div className="tool-row-list">
            {steps.map((step, i) => {
              if (step.kind === 'thinking') {
                const idx = thinkIdx;
                thinkIdx += 1;
                return <ThoughtCard key={`th-${i}`} step={step} index={idx} ttftMs={ttftMs} />;
              }
              if (step.kind === 'tool') {
                return <ToolCard key={step.callId || `tl-${i}`} step={step} />;
              }
              return <InjectionCard key={`inj-${i}`} step={step} />;
            })}
          </div>
        </div>
      )}
    </div>
  );
}

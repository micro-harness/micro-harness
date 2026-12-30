// Copyright (c) 2026 TrixSec - MIT License
// File: web-app/src/components/MessageItem.tsx - Full Markdown (tables, lists, links, blockquotes, italic), code copy, FlowGraph fences, and message copy.

import { lazy, Suspense, useState, type ReactNode } from 'react';
import type { ChatEntry, ImagePayload } from '../types';
import { GenerativeUiRenderer } from './GenerativeUiRenderer';
import { RichReportView } from './RichReportView';
import { WorkingBlock } from './WorkingBlock';

const IntelligentUiView = lazy(() =>
  import('./IntelligentUiView').then((m) => ({ default: m.IntelligentUiView })),
);
const MermaidDiagram = lazy(() =>
  import('./MermaidDiagram').then((m) => ({ default: m.MermaidDiagram })),
);

function isPureOpenUiProgram(text: string): boolean {
  const trimmed = text.trim();
  if (!trimmed) return false;
  if (/^root\s*=\s*[A-Z][A-Za-z0-9_]*\s*\(/.test(trimmed)) return true;
  const lines = trimmed.split('\n').slice(0, 12);
  let sawStateOrDef = false;
  for (const rawLine of lines) {
    const ln = rawLine.trim();
    if (!ln || ln.startsWith('//')) continue;
    if (/^root\s*=\s*[A-Z][A-Za-z0-9_]*\s*\(/.test(ln)) return true;
    if (/^(\$?[a-zA-Z_][a-zA-Z0-9_]*)\s*=/.test(ln)) {
      sawStateOrDef = true;
      continue;
    }
    if (!sawStateOrDef) return false;
  }
  return false;
}

const FLOW_LANGS = new Set(['flow-graph', 'flowgraph', 'arch-graph', 'architecture', 'generative-ui']);
const CARD_LANGS = new Set(['ui-card', 'report', 'report-card', 'chatgpt-card']);
const OPENUI_LANGS = new Set(['openui', 'openui-lang', 'intelligent-ui', 'iui']);

function CodeBlock({ lang, code }: { lang: string; code: string }) {
  const [copied, setCopied] = useState(false);
  const [previewHtml, setPreviewHtml] = useState(false);
  const isHtml = /^(html|htm)$/i.test((lang || '').trim());
  return (
    <div className="code-block cgpt-code-block">
      <div className="code-block-header">
        <span className="code-lang-label"><span className="code-glyph">&lt;/&gt;</span> {lang || 'Plain text'}</span>
        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          {isHtml && (
            <button onClick={() => setPreviewHtml((v) => !v)}>
              {previewHtml ? 'Code' : 'Live Preview'}
            </button>
          )}
          <button
            onClick={() => {
              navigator.clipboard?.writeText(code).catch(() => {});
              setCopied(true);
              setTimeout(() => setCopied(false), 1200);
            }}
          >
            {copied ? 'Copied' : 'Copy'}
          </button>
        </div>
      </div>
      {previewHtml && isHtml ? (
        <iframe
          title="HTML live preview"
          className="code-html-preview"
          sandbox="allow-scripts allow-forms allow-modals"
          srcDoc={code}
        />
      ) : (
        <pre>{code}</pre>
      )}
    </div>
  );
}

function renderInline(text: string): ReactNode[] {
  const re = /(`[^`]+`|\*\*[^*]+\*\*|\[[^\]]+\]\(https?:\/\/[^)]+\)|\*[^*\n]+\*)/g;
  return text.split(re).map((part, i) => {
    if (part.startsWith('`') && part.endsWith('`') && part.length >= 2) {
      return <code key={i}>{part.slice(1, -1)}</code>;
    }
    if (part.startsWith('**') && part.endsWith('**') && part.length >= 4) {
      return <strong key={i}>{part.slice(2, -2)}</strong>;
    }
    const linkM = part.match(/^\[([^\]]+)\]\((https?:\/\/[^)]+)\)$/);
    if (linkM) {
      return <a key={i} href={linkM[2]} target="_blank" rel="noreferrer" className="md-link">{linkM[1]}</a>;
    }
    if (part.startsWith('*') && part.endsWith('*') && part.length >= 3) {
      return <em key={i}>{part.slice(1, -1)}</em>;
    }
    return part;
  });
}

function renderMarkdown(
  text: string,
  opts?: { isStreaming?: boolean; onToast?: (msg: string) => void; onSendFollowup?: (msg: string) => void },
): ReactNode[] {
  if (isPureOpenUiProgram(text)) {
    return [
      <Suspense key="iui-root" fallback={<div className="msg-timestamp">Loading visual view…</div>}>
        <IntelligentUiView
          program={text.trim()}
          isStreaming={opts?.isStreaming}
          onToast={opts?.onToast}
          onSendFollowup={opts?.onSendFollowup}
        />
      </Suspense>,
    ];
  }
  const lines = text.split('\n');
  const out: ReactNode[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];

    // Fenced code / Intelligent UI / FlowGraph
    const fence = line.match(/^```([A-Za-z0-9_-]*)\s*$/);
    if (fence) {
      const lang = fence[1].toLowerCase();
      const buf: string[] = [];
      i++;
      let closed = false;
      while (i < lines.length) {
        if (lines[i].startsWith('```')) {
          closed = true;
          break;
        }
        buf.push(lines[i]);
        i++;
      }
      if (closed) i++;
      const raw = buf.join('\n');
      if (OPENUI_LANGS.has(lang)) {
        out.push(
          <Suspense key={`iui-${i}`} fallback={<div className="msg-timestamp">Loading visual view…</div>}>
            <IntelligentUiView
              program={raw}
              isStreaming={Boolean(opts?.isStreaming && !closed)}
              onToast={opts?.onToast}
              onSendFollowup={opts?.onSendFollowup}
            />
          </Suspense>,
        );
        continue;
      }
      if (CARD_LANGS.has(lang)) {
        try {
          out.push(<RichReportView key={`rc-${i}`} spec={JSON.parse(raw)} />);
          continue;
        } catch {
          // fall through
        }
      }
      if (FLOW_LANGS.has(lang)) {
        try {
          out.push(<GenerativeUiRenderer key={`fg-${i}`} raw={JSON.parse(raw)} />);
          continue;
        } catch {
          // fall through
        }
      }
      if (lang === 'mermaid') {
        out.push(
          <Suspense key={`mmd-${i}`} fallback={<div className="mermaid-loading">Loading diagram…</div>}>
            <MermaidDiagram code={raw} isStreaming={Boolean(opts?.isStreaming && !closed)} />
          </Suspense>,
        );
        continue;
      }
      out.push(<CodeBlock key={`cb-${i}`} lang={lang} code={raw} />);
      continue;
    }

    // Horizontal rule
    if (/^\s*([-*_])\1{2,}\s*$/.test(line)) {
      out.push(<hr key={`hr-${i}`} className="md-hr" />);
      i++;
      continue;
    }

    // Table
    if (line.includes('|') && i + 1 < lines.length && /^\s*\|?[\s:-]+\|[\s|:-]+\|?\s*$/.test(lines[i + 1])) {
      const parseRow = (r: string) => r.trim().replace(/^\||\|$/g, '').split('|').map((c) => c.trim());
      const headers = parseRow(line);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && lines[i].includes('|') && lines[i].trim() !== '') {
        rows.push(parseRow(lines[i]));
        i++;
      }
      out.push(
        <div key={`tbl-${i}`} className="md-table-wrap">
          <table className="md-table">
            <thead>
              <tr>{headers.map((h, hi) => <th key={hi}>{renderInline(h)}</th>)}</tr>
            </thead>
            <tbody>
              {rows.map((r, ri) => (
                <tr key={ri}>{r.map((cell, ci) => <td key={ci}>{renderInline(cell)}</td>)}</tr>
              ))}
            </tbody>
          </table>
        </div>,
      );
      continue;
    }

    // Heading
    const h = line.match(/^(#{1,4})\s+(.*)$/);
    if (h) {
      const Tag = (`h${Math.min(3, h[1].length)}`) as 'h1' | 'h2' | 'h3';
      out.push(<Tag key={`h-${i}`}>{renderInline(h[2])}</Tag>);
      i++;
      continue;
    }

    // Blockquote
    if (/^\s*>\s?/.test(line)) {
      const qLines: string[] = [];
      while (i < lines.length && /^\s*>\s?/.test(lines[i])) {
        qLines.push(lines[i].replace(/^\s*>\s?/, ''));
        i++;
      }
      out.push(<blockquote key={`bq-${i}`} className="md-quote">{renderInline(qLines.join(' '))}</blockquote>);
      continue;
    }

    // Unordered list
    if (/^[-*]\s+/.test(line)) {
      const items: ReactNode[] = [];
      while (i < lines.length && /^[-*]\s+/.test(lines[i])) {
        items.push(<li key={i}>{renderInline(lines[i].replace(/^[-*]\s+/, ''))}</li>);
        i++;
      }
      out.push(<ul key={`ul-${i}`}>{items}</ul>);
      continue;
    }

    // Ordered list
    if (/^\d+\.\s+/.test(line)) {
      const items: ReactNode[] = [];
      while (i < lines.length && /^\d+\.\s+/.test(lines[i])) {
        items.push(<li key={i}>{renderInline(lines[i].replace(/^\d+\.\s+/, ''))}</li>);
        i++;
      }
      out.push(<ol key={`ol-${i}`}>{items}</ol>);
      continue;
    }

    if (line.trim() === '') {
      i++;
      continue;
    }

    out.push(<p key={`p-${i}`}>{renderInline(line)}</p>);
    i++;
  }
  return out;
}

function formatMsgTime(ts?: number): string {
  if (!ts) return '';
  try {
    return new Date(ts).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
  } catch {
    return '';
  }
}

export function MessageItem({
  entry,
  userTurnIndex,
  isStreaming,
  onToast,
  onRevert,
  onRetry,
  onAnswerQuestion,
  onSendFollowup,
  onOpenSettings,
  onOpenFile,
  onPreviewImage,
}: {
  entry: ChatEntry;
  userTurnIndex?: number;
  isStreaming?: boolean;
  onToast?: (msg: string) => void;
  onRevert?: (userTurnIndex: number) => void;
  onRetry?: (userTurnIndex: number) => void;
  onAnswerQuestion?: (entryId: string, answer: string) => void;
  onSendFollowup?: (msg: string) => void;
  onOpenSettings?: () => void;
  onOpenFile?: (filePath: string) => void;
  onPreviewImage?: (img: ImagePayload) => void;
}) {
  if (entry.kind === 'user') {
    const timeLabel = formatMsgTime(entry.timestamp);
    const imgs = entry.images || [];
    return (
      <div className="msg-user-wrap">
        {imgs.length > 0 && (
          <div className="msg-user-images">
            {imgs.map((img, idx) => (
              <button
                key={`${img.filename}-${idx}`}
                type="button"
                className="msg-user-img-btn"
                title={`Preview ${img.filename}`}
                onClick={() => onPreviewImage?.(img)}
              >
                <img src={`data:${img.mime_type};base64,${img.data_base64}`} alt={img.filename} />
              </button>
            ))}
          </div>
        )}
        {entry.text && (
          <div className="msg-user">
            {(() => {
              const m = entry.text.match(/^(\/[A-Za-z0-9_.:-]+)([\s\S]*)$/);
              if (!m) return entry.text;
              return (
                <>
                  <span className="slash-cmd-pill">{m[1]}</span>
                  {m[2]}
                </>
              );
            })()}
          </div>
        )}
        <div className="msg-user-meta-row">
          {timeLabel && <span className="msg-timestamp">{timeLabel}</span>}
          <div className="msg-user-actions">
            <button
              type="button"
              className="msg-action-btn"
              title="Copy message"
              aria-label="Copy message"
              onClick={() => {
                navigator.clipboard?.writeText(entry.text ?? '').catch(() => {});
                onToast?.('Copied message');
              }}
            >
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <rect x="9" y="9" width="13" height="13" rx="2" ry="2" />
                <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
              </svg>
              <span>Copy</span>
            </button>
            {typeof userTurnIndex === 'number' && onRevert && (
              <button
                type="button"
                className="msg-action-btn"
                title="Revert to before this message"
                aria-label="Revert to before this message"
                onClick={() => onRevert(userTurnIndex)}
              >
                <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <path d="M3 7v6h6" />
                  <path d="M21 17a9 9 0 0 0-9-9 9 9 0 0 0-6 2.3L3 13" />
                </svg>
                <span>Revert</span>
              </button>
            )}
            {typeof userTurnIndex === 'number' && onRetry && (
              <button
                type="button"
                className="msg-action-btn"
                title="Retry from this message with active model"
                aria-label="Retry from this message"
                onClick={() => onRetry(userTurnIndex)}
              >
                <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <polyline points="23 4 23 10 17 10" />
                  <path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10" />
                </svg>
                <span>Retry</span>
              </button>
            )}
          </div>
        </div>
      </div>
    );
  }
  if (entry.kind === 'working') {
    return (
      <WorkingBlock
        steps={entry.steps ?? []}
        ttftMs={entry.ttftMs}
        liveAction={entry.liveAction}
        isStreaming={isStreaming}
        onOpenFile={onOpenFile}
      />
    );
  }
  if (entry.kind === 'flowgraph' && entry.spec) return <GenerativeUiRenderer raw={entry.spec} />;
  if (entry.kind === 'question') {
    const opts = entry.options ?? [];
    return (
      <div className="msg-assistant" style={{ border: '1px solid var(--border-strong)', borderRadius: 10, padding: '12px 14px', background: 'var(--bg-panel)' }}>
        <div style={{ fontSize: 11, fontFamily: 'var(--font-mono)', color: 'var(--amber)', marginBottom: 6 }}>
          QUESTION
        </div>
        <div style={{ marginBottom: opts.length ? 10 : 0 }}>{renderMarkdown(entry.question ?? '')}</div>
        {opts.length > 0 && (
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
            {opts.map((opt, idx) => (
              <button
                key={`${opt}-${idx}`}
                className="pill-btn"
                disabled={Boolean(entry.answered)}
                style={entry.answered === opt ? { borderColor: 'var(--accent-green)', color: 'var(--accent-green)' } : undefined}
                onClick={() => onAnswerQuestion?.(entry.id, opt)}
              >
                {opt}
              </button>
            ))}
          </div>
        )}
        {entry.answered && (
          <div style={{ fontSize: 11, color: 'var(--text-muted)', marginTop: 8 }}>
            Answered: {entry.answered}
          </div>
        )}
      </div>
    );
  }
  if (entry.kind === 'error') return <div className="msg-error">Error: {entry.text}</div>;
  if (entry.kind === 'recap') {
    const cleanText = (entry.text ?? '').replace(/^(?:※\s*)?recap:\s*/i, '').trim();
    return (
      <div className="msg-recap">
        <span className="msg-recap-mark" aria-hidden="true">※</span>
        <span className="msg-recap-body">
          <strong className="msg-recap-label">recap:</strong>{' '}
          <em className="msg-recap-text">
            {cleanText}{' '}
            <button
              type="button"
              className="msg-recap-cfg"
              onClick={onOpenSettings}
              title="Toggle session recaps in Settings"
            >
              (turn off recaps in /config)
            </button>
          </em>
        </span>
      </div>
    );
  }

  const timeLabel = formatMsgTime(entry.timestamp);
  return (
    <div className="msg-assistant">
      {renderMarkdown(entry.text ?? '', { isStreaming, onToast, onSendFollowup })}
      <div className="assistant-footer">
        <div className="turn-summary">
          {entry.summary && (
            <>
              <span className="model">{entry.summary.model}</span>
              {entry.summary.duration ? ` · ${entry.summary.duration}` : ''}
              {entry.summary.tokPerSec ? ` · ${entry.summary.tokPerSec} tok/s` : ''}
            </>
          )}
          {timeLabel && (
            <span className="msg-timestamp">
              {entry.summary ? ` · ${timeLabel}` : timeLabel}
            </span>
          )}
        </div>
        <button
          type="button"
          className="msg-action-btn"
          title="Copy reply"
          aria-label="Copy reply"
          onClick={() => {
            navigator.clipboard?.writeText(entry.text ?? '').catch(() => {});
            onToast?.('Copied reply');
          }}
        >
          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <rect x="9" y="9" width="13" height="13" rx="2" ry="2" />
            <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
          </svg>
          <span>Copy</span>
        </button>
      </div>
    </div>
  );
}

// Copyright (c) 2026 TrixSec - MIT License
// File: web-app/src/components/Composer.tsx - Auto-resizing composer with thumbnails, paste/drag-drop, `/` menu, and option popovers.

import { Zap } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import type { ImagePayload } from '../types';

const SLASH_CMDS = [
  { cmd: '/models', desc: 'Switch active model (configured providers)' },
  { cmd: '/providers', desc: 'Configure providers & API keys' },
  { cmd: '/workspace', desc: 'Select or browse active workspace directory' },
  { cmd: '/continue', desc: 'Continue stopped turn with the active model' },
  { cmd: '/settings', desc: 'Open Settings (Flow Graph UI, Mirage, Plugins, MCPs)' },
  { cmd: '/connectors', desc: 'Open Plugins & Connectors hub (OAuth, MCPs, Skills)' },
  { cmd: '/plugin', desc: 'Plugins & marketplaces (/plugin marketplace add | install | list)' },
  { cmd: '/automation', desc: 'Create, list, pause, resume, run, or delete automations' },
  { cmd: '/compact', desc: 'Compact conversation history into a structured summary' },
  { cmd: '/context', desc: 'Show live context token breakdown and cache budget' },
  { cmd: '/btw', desc: 'Ask an ephemeral side-question without altering history' },
  { cmd: '/loop', desc: 'Repeat a prompt or command on an interval (e.g. /loop 5m /foo)' },
  { cmd: '/diff', desc: 'Show git status and diff of workspace changes' },
  { cmd: '/stats', desc: 'Show session stats, tokens, and cache hit rate' },
  { cmd: '/files', desc: 'List files read, written, or edited in this session' },
  { cmd: '/tag', desc: 'Tag current session for /resume search' },
  { cmd: '/resume', desc: 'Search and resume past sessions' },
  { cmd: '/coordinator', desc: 'Toggle multi-agent Coordinator Mode (on | off)' },
  { cmd: '/cache', desc: 'Inspect prompt cache break telemetry' },
  { cmd: '/magic-docs', desc: 'List or update tracked # MAGIC DOC: files' },
  { cmd: '/cost', desc: 'Show session token and cache usage summary' },
  { cmd: '/doctor', desc: 'Run shell, browser, LSP, DB, and provider diagnostics' },
  { cmd: '/add-dir', desc: 'Grant read/write access to an additional directory' },
  { cmd: '/export', desc: 'Export current session transcript as Markdown' },
  { cmd: '/rename', desc: 'Rename the current session title' },
  { cmd: '/branch', desc: 'Fork the current session into a new branch session' },
  { cmd: '/memory', desc: 'Inspect MEMORY.md and project instruction files' },
  { cmd: '/skills', desc: 'List loaded skills and their sources' },
  { cmd: '/agents', desc: 'List built-in subagent presets' },
  { cmd: '/output-style', desc: 'View or set output style (default | concise | explanatory)' },
  { cmd: '/init', desc: 'Generate an AGENTS.md project guide for this repository' },
  { cmd: '/review', desc: 'Run a code review on uncommitted changes' },
  { cmd: '/security-review', desc: 'Run a security review on uncommitted changes' },
  { cmd: '/commit', desc: 'Review diff and create a clean git commit' },
  { cmd: '/new', desc: 'Start a new session tab' },
  { cmd: '/clear', desc: 'Clear current view' },
  { cmd: '/reload', desc: 'Hot-reload SOUL, persona, modules, and plugins' },
];

const PERMISSION_OPTIONS = [
  { id: 'read-only', label: 'Read Only', short: 'read', desc: 'Inspect files only; block writes and shell commands' },
  { id: 'workspace-write', label: 'Workspace Write', short: 'auto', desc: 'Read anywhere; write only inside workspace root' },
  { id: 'full-access', label: 'Full access', short: 'full', desc: 'Unrestricted file and shell execution' },
];

const THINKING_OPTIONS = [
  { id: 'max', icon: '◈', label: 'max', desc: 'May use excessive tokens resulting in long response times. Use sparingly.' },
  { id: 'xhigh', icon: '◉', label: 'xhigh', desc: 'Extended deep reasoning for hard architecture or debugging' },
  { id: 'high', icon: '●', label: 'high', desc: 'Balanced deep reasoning for coding and complex tasks' },
  { id: 'medium', icon: '◐', label: 'medium', desc: 'Moderate reasoning depth' },
  { id: 'low', icon: '○', label: 'low', desc: 'Brief reasoning for simple tasks' },
  { id: 'off', icon: '◌', label: 'off', desc: 'Disable thinking for fastest direct response' },
];

async function filesToImages(files: File[]): Promise<ImagePayload[]> {
  const added: ImagePayload[] = [];
  for (const f of files) {
    if (!f.type.startsWith('image/')) continue;
    const b64 = await new Promise<string>((resolve) => {
      const fr = new FileReader();
      fr.onload = () => resolve(String(fr.result || '').split(',')[1] || '');
      fr.readAsDataURL(f);
    });
    if (b64) added.push({ data_base64: b64, mime_type: f.type, filename: f.name || `paste_${Date.now()}.png` });
  }
  return added;
}

const sessionDrafts = new Map<string, { text: string; images: ImagePayload[] }>();

export function Composer({
  sessionId,
  mode,
  modelLabel,
  thinkingDepth,
  supportedEfforts,
  defaultEffort,
  genuiEnabled,
  canContinue,
  draftOverride,
  onClearDraftOverride,
  queuedImages,
  onConsumeQueuedImages,
  streaming,
  streamStartedAt,
  queuedSteers = [],
  onForceSteer,
  onCancelSteer,
  onSend,
  onContinue,
  onCancel,
  onOpenModels,
  onSelectPermission,
  onSelectThinking,
  onToggleGenui,
  onSlash,
  onPreviewImage,
  commands = [],
}: {
  sessionId: string;
  mode: string;
  modelLabel: string;
  thinkingDepth: string;
  supportedEfforts: string[];
  defaultEffort: string;
  genuiEnabled: boolean;
  canContinue: boolean;
  draftOverride?: string;
  onClearDraftOverride?: () => void;
  queuedImages?: ImagePayload[];
  onConsumeQueuedImages?: () => void;
  streaming: boolean;
  streamStartedAt?: number | null;
  queuedSteers?: string[];
  onForceSteer?: () => void;
  onCancelSteer?: () => void;
  onSend: (text: string, images: ImagePayload[]) => void;
  onContinue: () => void;
  onCancel: () => void;
  onOpenModels: () => void;
  onSelectPermission: (mode: string) => void;
  onSelectThinking: (depth: string) => void;
  onToggleGenui: () => void;
  onSlash: (cmd: string) => void;
  onPreviewImage?: (img: ImagePayload) => void;
  commands?: Array<{ cmd: string; desc: string; kind?: string; plugin?: string }>;
}) {
  const [text, setText] = useState(() => sessionDrafts.get(sessionId)?.text ?? '');
  const [images, setImages] = useState<ImagePayload[]>(() => sessionDrafts.get(sessionId)?.images ?? []);
  const [slashIdx, setSlashIdx] = useState(0);
  const [dragging, setDragging] = useState(false);
  const [elapsedSec, setElapsedSec] = useState(0);
  const prevSessionIdRef = useRef(sessionId);
  const textRef = useRef(text);
  const imagesRef = useRef(images);
  textRef.current = text;
  imagesRef.current = images;

  useEffect(() => {
    const prevSid = prevSessionIdRef.current;
    if (prevSid !== sessionId) {
      if (textRef.current || imagesRef.current.length > 0) {
        sessionDrafts.set(prevSid, { text: textRef.current, images: imagesRef.current });
      } else {
        sessionDrafts.delete(prevSid);
      }
      const nextDraft = sessionDrafts.get(sessionId);
      setText(nextDraft?.text ?? '');
      setImages(nextDraft?.images ?? []);
      setSlashIdx(0);
      setOpenMenu(null);
      prevSessionIdRef.current = sessionId;
    }
  }, [sessionId]);

  useEffect(() => {
    return () => {
      const sid = prevSessionIdRef.current;
      if (textRef.current || imagesRef.current.length > 0) {
        sessionDrafts.set(sid, { text: textRef.current, images: imagesRef.current });
      } else {
        sessionDrafts.delete(sid);
      }
    };
  }, []);

  useEffect(() => {
    if (!streaming) {
      setElapsedSec(0);
      return;
    }
    const startedAt = streamStartedAt || Date.now();
    setElapsedSec(Math.max(0, (Date.now() - startedAt) / 1000));
    const id = window.setInterval(() => {
      setElapsedSec(Math.max(0, (Date.now() - startedAt) / 1000));
    }, 100);
    return () => window.clearInterval(id);
  }, [streaming, streamStartedAt]);
  const [openMenu, setOpenMenu] = useState<null | 'permission' | 'thinking'>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const wrapRef = useRef<HTMLDivElement>(null);
  const taRef = useRef<HTMLTextAreaElement>(null);
  const backdropRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const ta = taRef.current;
    if (!ta) return;
    ta.style.height = 'auto';
    ta.style.height = `${Math.min(180, Math.max(44, ta.scrollHeight))}px`;
    if (backdropRef.current) backdropRef.current.scrollTop = ta.scrollTop;
  }, [text]);

  useEffect(() => {
    if (draftOverride !== undefined && draftOverride !== '') {
      setText(draftOverride);
      onClearDraftOverride?.();
      taRef.current?.focus();
    }
  }, [draftOverride, onClearDraftOverride]);

  useEffect(() => {
    if (queuedImages && queuedImages.length > 0) {
      setImages((prev) => [...prev, ...queuedImages]);
      onConsumeQueuedImages?.();
      taRef.current?.focus();
    }
  }, [queuedImages, onConsumeQueuedImages]);

  useEffect(() => {
    if (!openMenu) return;
    const onDocClick = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpenMenu(null);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpenMenu(null);
    };
    document.addEventListener('mousedown', onDocClick);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDocClick);
      document.removeEventListener('keydown', onKey);
    };
  }, [openMenu]);

  const mergedCmds: Array<{ cmd: string; desc: string; kind?: string }> = [...SLASH_CMDS];
  const seenCmds = new Set(SLASH_CMDS.map((c) => c.cmd.toLowerCase()));
  for (const c of commands) {
    if (c?.cmd && !seenCmds.has(c.cmd.toLowerCase())) {
      seenCmds.add(c.cmd.toLowerCase());
      mergedCmds.push(c);
    }
  }

  const slashQuery = text.toLowerCase();
  const slashMatches =
    text.startsWith('/') && !text.includes(' ') && !text.includes('\n')
      ? mergedCmds.filter((c) => {
          const lc = c.cmd.toLowerCase();
          return lc.startsWith(slashQuery) || (slashQuery.length > 1 && lc.includes(slashQuery.slice(1)));
        })
      : [];

  const selectSlashItem = (item: { cmd: string; kind?: string }) => {
    if (item.cmd === '/plugin' || item.kind === 'skill' || item.kind === 'connector') {
      setText(`${item.cmd} `);
      setSlashIdx(0);
      return;
    }
    setText('');
    setSlashIdx(0);
    onSlash(item.cmd);
  };

  const hasSelectedModel = Boolean(modelLabel && modelLabel.trim() && modelLabel.trim() !== 'none');

  const submit = () => {
    const trimmed = text.trim();
    if (!trimmed && !images.length) return;
    if (!hasSelectedModel && !trimmed.startsWith('/')) {
      onOpenModels();
      return;
    }
    if (trimmed.startsWith('/')) {
      if (slashMatches.length) {
        const picked = slashMatches[Math.min(slashIdx, slashMatches.length - 1)];
        if (picked.cmd === '/plugin') {
          setText('/plugin install ');
          setSlashIdx(0);
          return;
        }
        if (picked.kind === 'skill' || picked.kind === 'connector') {
          // If user typed exact skill/connector command without args and pressed Enter, run it directly as a prompt.
          if (trimmed.toLowerCase() === picked.cmd.toLowerCase()) {
            const imgs = images;
            sessionDrafts.delete(sessionId);
            setImages([]);
            setText('');
            setSlashIdx(0);
            onSend(picked.cmd, imgs);
            return;
          }
          setText(`${picked.cmd} `);
          setSlashIdx(0);
          return;
        }
        setText('');
        setSlashIdx(0);
        onSlash(picked.cmd);
        return;
      }
      const head = trimmed.split(/\s+/)[0].toLowerCase();
      if (SLASH_CMDS.some((c) => c.cmd === head)) {
        setText('');
        setSlashIdx(0);
        onSlash(trimmed);
        return;
      }
    }
    const imgs = images;
    sessionDrafts.delete(sessionId);
    setImages([]);
    setText('');
    setSlashIdx(0);
    onSend(trimmed || 'Describe this image.', imgs);
  };

  const curPerm = PERMISSION_OPTIONS.find((p) => p.id === mode) ?? PERMISSION_OPTIONS[1];
  const allowedEfforts = new Set(supportedEfforts.length ? supportedEfforts : ['off']);
  const availableThinking = THINKING_OPTIONS.filter((opt) => allowedEfforts.has(opt.id));
  const hasConfigurableThinking = availableThinking.length > 1 || (availableThinking.length === 1 && availableThinking[0].id !== 'off');
  const activeThinkingOpt = availableThinking.find((o) => o.id === thinkingDepth) ?? availableThinking[0] ?? THINKING_OPTIONS[THINKING_OPTIONS.length - 1];

  const slashMatch = text.startsWith('/') ? text.match(/^(\/[A-Za-z0-9_.:-]+)([\s\S]*)$/) : null;
  const isKnownSlash = slashMatch ? mergedCmds.some((c) => c.cmd.toLowerCase() === slashMatch[1].toLowerCase()) : false;

  return (
    <div ref={wrapRef} className="composer-wrap">
      {slashMatches.length > 0 && (
        <div className="slash-menu">
          {slashMatches.map((item, i) => (
            <button
              key={item.cmd}
              className={`slash-item${i === slashIdx ? ' active' : ''}`}
              onClick={() => selectSlashItem(item)}
            >
              <span className="cmd">{item.cmd}</span>
              <span className="desc">{item.desc}</span>
            </button>
          ))}
        </div>
      )}
      <div
        className={`composer-card${streaming ? ' streaming' : ''}${dragging ? ' dragging' : ''}`}
        onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={async (e) => {
          e.preventDefault();
          setDragging(false);
          const added = await filesToImages(Array.from(e.dataTransfer.files || []));
          if (added.length) setImages((prev) => [...prev, ...added]);
        }}
      >
        {streaming && queuedSteers.length > 0 && (
          <div className="steer-queue-bar" role="status" aria-live="polite">
            <span className="steer-queue-label">
              ↳ Queued steer{queuedSteers.length > 1 ? ` (${queuedSteers.length})` : ''}:
            </span>
            <span className="steer-queue-text" title={queuedSteers.join(' / ')}>
              {queuedSteers[queuedSteers.length - 1]}
            </span>
            <div className="steer-queue-actions">
              {onForceSteer && (
                <button
                  type="button"
                  className="steer-btn force"
                  title="Interrupt current thinking or tool call and apply steer immediately"
                  onClick={onForceSteer}
                >
                  <Zap size={11} aria-hidden="true" />
                  <span>Force steer</span>
                </button>
              )}
              {onCancelSteer && (
                <button
                  type="button"
                  className="steer-btn cancel"
                  title="Cancel queued steer"
                  onClick={onCancelSteer}
                >
                  Cancel
                </button>
              )}
            </div>
          </div>
        )}
        {images.length > 0 && (
          <div className="attach-strip">
            {images.map((img, i) => (
              <div key={i} className="attach-chip">
                <button
                  type="button"
                  className="attach-chip-preview"
                  title={`Preview ${img.filename}`}
                  onClick={() => onPreviewImage?.(img)}
                >
                  <img src={`data:${img.mime_type};base64,${img.data_base64}`} alt={img.filename} />
                  <span>{img.filename}</span>
                </button>
                <button type="button" aria-label="Remove image" onClick={() => setImages((prev) => prev.filter((_, idx) => idx !== i))}>×</button>
              </div>
            ))}
          </div>
        )}
        <div className="composer-input-wrap">
          {slashMatch && (
            <div ref={backdropRef} className="composer-backdrop" aria-hidden="true">
              <span className={`composer-slash-token${isKnownSlash ? ' matched' : ''}`}>{slashMatch[1]}</span>
              {slashMatch[2]}
              {text.endsWith('\n') ? '\u200b' : ''}
            </div>
          )}
          <textarea
            ref={taRef}
            className={`composer-input${slashMatch ? ' has-slash-highlight' : ''}`}
            value={text}
            placeholder={
              streaming
                ? 'Agent is working… type to steer or press Stop'
                : !hasSelectedModel
                  ? 'Select a model first before sending a message...'
                  : 'Ask anything...  (/ for commands · paste or drop images)'
            }
            onScroll={(e) => {
              if (backdropRef.current) backdropRef.current.scrollTop = e.currentTarget.scrollTop;
            }}
            onChange={(e) => { setText(e.target.value); setSlashIdx(0); }}
          onPaste={async (e) => {
            const files = Array.from(e.clipboardData?.files || []).filter((f) => f.type.startsWith('image/'));
            if (!files.length) return;
            e.preventDefault();
            const added = await filesToImages(files);
            if (added.length) setImages((prev) => [...prev, ...added]);
          }}
          onKeyDown={(e) => {
            if (slashMatches.length) {
              if (e.key === 'ArrowUp') { e.preventDefault(); setSlashIdx((v) => Math.max(0, v - 1)); return; }
              if (e.key === 'ArrowDown') { e.preventDefault(); setSlashIdx((v) => Math.min(slashMatches.length - 1, v + 1)); return; }
              if (e.key === 'Escape') { e.preventDefault(); setText(''); return; }
            }
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault();
              submit();
            }
          }}
          />
        </div>
        <div className="composer-meta">
          <div className="pills">
            <div className="menu-anchor">
              <button className="pill-btn accent" aria-expanded={openMenu === 'permission'} onClick={() => setOpenMenu((m) => (m === 'permission' ? null : 'permission'))}>
                {curPerm.short} ▾
              </button>
              {openMenu === 'permission' && (
                <div className="popover-menu" role="menu">
                  <div className="popover-title">Permission Mode</div>
                  {PERMISSION_OPTIONS.map((opt) => (
                    <button key={opt.id} role="menuitem" className={`popover-item${opt.id === mode ? ' selected' : ''}`} onClick={() => { onSelectPermission(opt.id); setOpenMenu(null); }}>
                      <div className="popover-item-head">
                        <span>{opt.label}</span>
                        {opt.id === mode && <span style={{ color: 'var(--green)' }}>✓</span>}
                      </div>
                      <div className="popover-item-desc">{opt.desc}</div>
                    </button>
                  ))}
                </div>
              )}
            </div>

            <button
              className={`pill-btn model-pill${!hasSelectedModel ? ' accent' : ''}`}
              title={hasSelectedModel ? `${modelLabel} (click to switch)` : 'Switch provider / model'}
              onClick={onOpenModels}
            >
              {hasSelectedModel ? `${modelLabel} ▾` : 'Select a model ▾'}
            </button>

            <div className="menu-anchor">
              {hasConfigurableThinking ? (
                <>
                  <button
                    className="pill-btn amber"
                    aria-expanded={openMenu === 'thinking'}
                    title={`Thinking depth for ${modelLabel || 'active model'} (${supportedEfforts.join(' / ')})`}
                    onClick={() => setOpenMenu((m) => (m === 'thinking' ? null : 'thinking'))}
                  >
                    {activeThinkingOpt.icon} {activeThinkingOpt.label} ▾
                  </button>
                  {openMenu === 'thinking' && (
                    <div className="popover-menu" role="menu">
                      <div className="popover-title">Thinking Depth · {modelLabel || 'model'}</div>
                      {availableThinking.map((opt) => (
                        <button
                          key={opt.id}
                          role="menuitem"
                          className={`popover-item${opt.id === activeThinkingOpt.id ? ' selected' : ''}`}
                          onClick={() => { onSelectThinking(opt.id); setOpenMenu(null); }}
                        >
                          <div className="popover-item-head">
                            <span>
                              {opt.icon} {opt.label}{opt.id === defaultEffort ? ' (default)' : ''}
                            </span>
                            {opt.id === activeThinkingOpt.id && <span style={{ color: 'var(--green)' }}>✓</span>}
                          </div>
                          <div className="popover-item-desc">{opt.desc}</div>
                        </button>
                      ))}
                    </div>
                  )}
                </>
              ) : (
                <button
                  type="button"
                  className="pill-btn"
                  disabled
                  style={{ opacity: 0.45, cursor: 'default' }}
                  title={`${modelLabel || 'This model'} does not support configurable thinking depth`}
                >
                  ◌ no thinking
                </button>
              )}
            </div>

          </div>

          <div className="pills" style={{ flexShrink: 0 }}>
            <input
              ref={fileRef}
              type="file"
              accept="image/*"
              multiple
              style={{ display: 'none' }}
              onChange={async (e) => {
                const added = await filesToImages(Array.from(e.target.files || []));
                if (added.length) setImages((prev) => [...prev, ...added]);
                e.target.value = '';
              }}
            />
            {streaming && (
              <span className="working-indicator" role="status" aria-live="polite">
                <span className="working-bars" aria-hidden="true"><i /><i /><i /></span>
                <span className="working-shimmer">Working</span>
                <span className="working-elapsed">{elapsedSec.toFixed(1)}s</span>
              </span>
            )}
            {canContinue && !streaming && (
              <button className="pill-btn accent" title="Continue from stopped turn using active model" onClick={onContinue}>
                Continue
              </button>
            )}
            <button
              type="button"
              className="icon-btn"
              title={`Intelligent UI: ${genuiEnabled ? 'ON' : 'OFF'} (click to toggle interactive widgets & charts)`}
              aria-label="Toggle Intelligent UI"
              style={genuiEnabled ? { color: 'var(--green)' } : undefined}
              onClick={onToggleGenui}
            >
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                <path d="M12 3l1.9 4.5L18.5 9l-4.6 1.5L12 15l-1.9-4.5L5.5 9l4.6-1.5L12 3z" />
                <path d="M19 15l.9 2.1L22 18l-2.1.9L19 21l-.9-2.1L16 18l2.1-.9L19 15z" />
              </svg>
            </button>
            <button className="icon-btn" title="Attach image" aria-label="Attach image" onClick={() => fileRef.current?.click()}>
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                <path d="M21.44 11.05l-9.19 9.19a6 6 0 0 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48" />
              </svg>
            </button>
            {streaming ? (
              <button className="send-circle stop" title="Stop" aria-label="Stop" onClick={onCancel}>
                <svg width="12" height="12" viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="6" width="12" height="12" rx="2" /></svg>
              </button>
            ) : (
              <button
                className="send-circle"
                disabled={!hasSelectedModel}
                style={!hasSelectedModel ? { opacity: 0.4, cursor: 'not-allowed' } : undefined}
                title={hasSelectedModel ? 'Send' : 'Select a model first'}
                aria-label="Send"
                onClick={submit}
              >
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round">
                  <line x1="12" y1="19" x2="12" y2="5" />
                  <polyline points="5 12 12 5 19 12" />
                </svg>
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

/** Full-screen TypeScript TUI for ZeroHarness (zero deps). */

import { exec, execFile } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import type { HarnessClient, HarnessStreamEvent, SessionInfo } from './network/client.ts';
import { parseInputChunk, type InputEvent } from './input/parser.ts';
import { copyTextToClipboard, readClipboardImage } from './input/clipboard.ts';
import { createVimState, stepVimKey, type VimState } from './input/vim.ts';
import { sendTerminalNotification, startPreventSleep, stopPreventSleep } from './os/notify.ts';
import { renderMarkdownLines } from './render/markdown.ts';
import {
  PALETTE_IDS,
  PALETTES,
  bgFg,
  bgLine,
  fg,
  fgBold,
  fgItalic,
  formatCtxCompact,
  shortHomePath,
  type Palette,
} from './render/palettes.ts';

const ANSI_RE = /\x1b\[[0-9;]*m/g;
const MODES = ['read-only', 'workspace-write', 'full-access'] as const;
const MODE_DESCS: Record<string, string> = {
  'read-only': 'Inspect only; block writes and shell commands',
  'workspace-write': 'Read anywhere; write only inside workspace root',
  'full-access': 'Unrestricted file and command access',
};
const SPINNER_FRAMES = ['·', '✢', '✳', '✶', '✻', '✽'] as const;
const EFFORT_ICONS: Record<string, string> = {
  off: '◌',
  low: '○',
  medium: '◐',
  high: '●',
  xhigh: '◉',
  max: '◈',
};

function formatDoneStamp(elapsedMs: number): string {
  const sec = Math.max(1, Math.round(elapsedMs / 1000));
  const dur = sec >= 60 ? `${Math.floor(sec / 60)}m ${sec % 60}s` : `${sec}s`;
  const now = new Date();
  let h = now.getHours();
  const m = String(now.getMinutes()).padStart(2, '0');
  const ampm = h >= 12 ? 'PM' : 'AM';
  h = h % 12 || 12;
  return `✻ Baked for ${dur} · done ${h}:${m} ${ampm}`;
}

const THINK_DEPTHS = ['off', 'low', 'medium', 'high', 'xhigh', 'max'] as const;
const THINK_LABELS: Record<string, string> = {
  off: '◌ Off',
  low: '○ Low effort',
  medium: '◐ Medium effort',
  high: '● High effort (default)',
  xhigh: '◉ xHigh effort',
  max: '◈ Max effort',
};
const THINK_DESCS: Record<string, string> = {
  off: 'Disable thinking for fastest direct response',
  low: 'Brief reasoning for simple tasks',
  medium: 'Moderate reasoning depth',
  high: 'Balanced deep reasoning for coding and complex tasks',
  xhigh: 'Extended deep reasoning for hard architecture or debugging',
  max: 'May use excessive tokens resulting in long response times or overthinking. Use sparingly for the hardest tasks.',
};
const MODE_LABELS: Record<string, string> = {
  'read-only': 'Read Only',
  'workspace-write': 'Workspace Write',
  'full-access': 'Full access',
};

function describeToolAction(name: string, args: Record<string, unknown>): string {
  const path = String(args.path ?? args.file_path ?? '');
  const shortPath = path ? path.split(/[\\/]/).slice(-2).join('/') : '';
  switch (name) {
    case 'read_file': return shortPath ? `Reading ${shortPath}` : 'Reading file';
    case 'write_file': return shortPath ? `Writing ${shortPath}` : 'Writing file';
    case 'edit_file': return shortPath ? `Editing ${shortPath}` : 'Editing file';
    case 'glob_files': return `Finding files ${String(args.pattern ?? '')}`.trim();
    case 'grep_text': return `Searching for "${String(args.pattern ?? '').slice(0, 28)}"`;
    case 'run_shell': return `Running: ${String(args.command ?? '').slice(0, 36)}`;
    case 'todo_write': return 'Updating checklist';
    case 'todo_read': return 'Checking checklist';
    case 'web_fetch': return `Fetching ${String(args.url ?? '').slice(0, 36)}`;
    case 'web_search': return `Searching web for "${String(args.query ?? '').slice(0, 28)}"`;
    case 'update_goal': return 'Updating goal';
    case 'get_goal': return 'Checking goal';
    case 'ask_user_question': return 'Asking user a question';
    case 'exit_plan_mode': return 'Submitting plan';
    default: return `Working with ${name.replace(/_/g, ' ')}`;
  }
}

const SLASH_COMMANDS = [
  { cmd: '/settings', desc: 'Open Settings panel (Mirage, Time Context, Providers)' },
  { cmd: '/config', desc: 'Open Configuration & Effort panel' },
  { cmd: '/recap', desc: 'Generate idle recap now (or /recap on|off)' },
  { cmd: '/image', desc: 'Send an image now: /image <path> [prompt]' },
  { cmd: '/attach', desc: 'Attach an image to the next prompt: /attach <path>' },
  { cmd: '/unattach', desc: 'Clear attached images' },
  { cmd: '/permission', desc: 'Open permission picker: read-only | workspace-write | full-access' },
  { cmd: '/thinking', desc: 'Open thinking depth picker: off | low | medium | high' },
  { cmd: '/sessions', desc: 'Open sessions picker' },
  { cmd: '/models', desc: 'Switch active model (from configured providers)' },
  { cmd: '/providers', desc: 'Configure unconfigured providers & API keys' },
  { cmd: '/plugin', desc: 'Install or manage plugins: /plugin install <github_url>' },
  { cmd: '/search', desc: 'Cross-session FTS5 search' },
  { cmd: '/compact', desc: 'Compact conversation history' },
  { cmd: '/context', desc: 'Show context token breakdown' },
  { cmd: '/btw', desc: 'Ask an ephemeral side-question' },
  { cmd: '/loop', desc: 'Repeat a prompt or command on an interval (e.g. /loop 5m /foo)' },
  { cmd: '/oauth', desc: 'Connect or inspect OAuth providers (github_copilot | openai_chatgpt)' },
  { cmd: '/diff', desc: 'Show git status and diff' },
  { cmd: '/cost', desc: 'Show session token usage' },
  { cmd: '/doctor', desc: 'Run environment diagnostics' },
  { cmd: '/add-dir', desc: 'Grant access to an additional directory' },
  { cmd: '/export', desc: 'Export session transcript as Markdown' },
  { cmd: '/rename', desc: 'Rename current session' },
  { cmd: '/pin', desc: 'Pin or unpin current session (/pin [off])' },
  { cmd: '/archive', desc: 'Archive or unarchive current session (/archive [off])' },
  { cmd: '/branch', desc: 'Fork session into a new branch' },
  { cmd: '/memory', desc: 'Inspect MEMORY.md and project instructions' },
  { cmd: '/skills', desc: 'List loaded skills' },
  { cmd: '/agents', desc: 'List built-in subagent presets' },
  { cmd: '/output-style', desc: 'Set output style (built-in or custom .md)' },
  { cmd: '/stats', desc: 'Show session stats and cache hit rate' },
  { cmd: '/files', desc: 'List files touched in this session' },
  { cmd: '/tag', desc: 'Tag the current session for /resume search' },
  { cmd: '/copy', desc: 'Copy last assistant response to clipboard' },
  { cmd: '/resume', desc: 'Search and resume past sessions' },
  { cmd: '/coordinator', desc: 'Toggle Coordinator Mode (on | off)' },
  { cmd: '/cache', desc: 'Inspect prompt cache break telemetry' },
  { cmd: '/magic-docs', desc: 'List or update tracked # MAGIC DOC: files' },
  { cmd: '/vim', desc: 'Toggle Vim Normal/Insert editing mode' },
  { cmd: '/init', desc: 'Generate AGENTS.md for repo' },
  { cmd: '/review', desc: 'Code review uncommitted changes' },
  { cmd: '/security-review', desc: 'Security review uncommitted changes' },
  { cmd: '/commit', desc: 'Stage and commit changes' },
  { cmd: '/undo', desc: 'Revert last user turn and restore prompt to composer' },
  { cmd: '/revert', desc: 'Pick a user turn to revert to (or /revert <n>)' },
  { cmd: '/new', desc: 'Start a fresh session' },
  { cmd: '/clear', desc: 'Clear transcript view' },
  { cmd: '/cancel', desc: 'Cancel active streaming run' },
  { cmd: '/help', desc: 'Show keyboard shortcuts & commands' },
  { cmd: '/exit', desc: 'Quit TUI' },
];

type ModalKind = null | 'palette' | 'sessions' | 'revert' | 'models' | 'providers' | 'provider_config' | 'permissions' | 'thinking' | 'settings' | 'themes' | 'plugins' | 'mcps' | 'media' | 'help';

interface Hitbox {
  row: number;
  colStart: number;
  colEnd: number;
  onClick: () => void;
}

interface WorkingStep {
  kind: 'thinking' | 'tool' | 'injection';
  text: string;
}

type WorkingSection = 'thinking' | 'tool' | 'injection' | 'other';

function formatClock(ts?: number): string {
  if (!ts) return '';
  const d = new Date(ts);
  let h = d.getHours();
  const m = String(d.getMinutes()).padStart(2, '0');
  const ampm = h >= 12 ? 'PM' : 'AM';
  h = h % 12 || 12;
  return `${h}:${m} ${ampm}`;
}

interface ChatEntry {
  kind: 'user' | 'assistant' | 'working' | 'error' | 'system';
  text: string;
  ts?: number;
  meta?: string;
  expanded?: boolean;
  sectionExpanded?: Partial<Record<WorkingSection, boolean>>;
  latestAction?: string;
  steps?: WorkingStep[];
  durationMs?: number;
  tokPerSec?: number;
  modelLabel?: string;
}

/** Adapted from OpenCode `packages/tui/src/context/thinking.ts`. */
function reasoningSummary(text: string): { title: string | null; body: string } {
  const content = text.trim();
  const match = content.match(/^\*\*([^*\n]+)\*\*(?:\r?\n\r?\n|$)/);
  if (!match) return { title: null, body: content };
  return { title: match[1].trim(), body: content.slice(match[0].length).trimEnd() };
}

interface TodoItem {
  content: string;
  status: string;
}

function visibleLen(s: string): number {
  return s.replace(ANSI_RE, '').length;
}

function padRight(s: string, width: number): string {
  const diff = width - visibleLen(s);
  return diff > 0 ? s + ' '.repeat(diff) : s;
}

function clipAnsi(s: string, maxWidth: number): string {
  if (visibleLen(s) <= maxWidth) return s;
  const plain = s.replace(ANSI_RE, '');
  if (maxWidth <= 1) return plain.slice(0, maxWidth);
  return plain.slice(0, maxWidth - 1) + '…';
}

function wrapText(text: string, width: number): string[] {
  const maxW = Math.max(10, width);
  const out: string[] = [];
  for (const para of text.split('\n')) {
    if (para.length === 0) {
      out.push('');
      continue;
    }
    let cur = '';
    for (const word of para.split(' ')) {
      if (!cur) {
        if (word.length <= maxW) {
          cur = word;
        } else {
          for (let i = 0; i < word.length; i += maxW) {
            out.push(word.slice(i, i + maxW));
          }
        }
      } else if (cur.length + 1 + word.length <= maxW) {
        cur += ' ' + word;
      } else {
        out.push(cur);
        if (word.length <= maxW) {
          cur = word;
        } else {
          for (let i = 0; i < word.length; i += maxW) {
            const slice = word.slice(i, i + maxW);
            if (i + maxW < word.length) out.push(slice);
            else cur = slice;
          }
        }
      }
    }
    if (cur) out.push(cur);
  }
  return out.length ? out : [''];
}

const c = {
  reset: '\x1b[0m',
  bold: (s: string) => `\x1b[1m${s}\x1b[0m`,
  dim: (s: string) => `\x1b[2m${s}\x1b[0m`,
  italic: (s: string) => `\x1b[3;2m${s}\x1b[0m`,
  cyan: (s: string) => `\x1b[36m${s}\x1b[0m`,
  green: (s: string) => `\x1b[32m${s}\x1b[0m`,
  yellow: (s: string) => `\x1b[33m${s}\x1b[0m`,
  red: (s: string) => `\x1b[31m${s}\x1b[0m`,
  magenta: (s: string) => `\x1b[35m${s}\x1b[0m`,
  bgBar: (s: string) => `\x1b[48;5;236m${s}\x1b[0m`,
  bgSel: (s: string) => `\x1b[48;5;24m\x1b[97m${s}\x1b[0m`,
  pill: (s: string, fg = '97') => `\x1b[48;5;239m\x1b[${fg}m ${s} \x1b[0m`,
};

export class OpenCodeTUI {
  private readonly client: HarnessClient;
  private readonly url: string;
  private sessionId: string;
  private sessionTitle = 'New session';
  private openTabs: Array<{ id: string; title: string }> = [];
  private providerId = '';
  private modelId = '';
  private contextWindow = 128_000;
  private mirageEnabled = false;
  private timeContextEnabled = true;
  private genuiEnabled = false;
  private paletteId = 'opencode';
  private thinkingDisplay: 'show' | 'hide' = 'hide';
  private sidebarMode: 'off' | 'auto' | 'on' = 'off';
  private showTurnSummary = true;
  private thinkingDepth: (typeof THINK_DEPTHS)[number] = 'high';
  private supportedEfforts: (typeof THINK_DEPTHS)[number][] = [...THINK_DEPTHS];
  private permissionMode = 'workspace-write';
  private totalTokens = 0;
  private cachedTokens = 0;
  private contextTokens = 0;
  private lastTtftMs = 0;
  private lastTokPerSec = 0;
  private firstDeltaSeen = false;
  private entries: ChatEntry[] = [];
  private todos: TodoItem[] = [];
  private injections: string[] = [];
  private scrollOffset = 0; // lines from bottom (0 = pinned to bottom)
  private streaming = false;
  private activeRunId = '';
  private activeAbort: AbortController | null = null;
  private streamStartedAt = 0;
  private lastLatencyMs = 0;
  private agentState = 'Idle';
  private pendingQuestion: { questionId: string; question: string; options: string[] } | null = null;

  // Composer state
  private inputText = '';
  private cursor = 0;
  private slashIdx = 0;
  private slashScroll = 0;
  private attachedImages: Array<{ path: string; name: string }> = [];
  private promptHistory: string[] = [];
  private historyIdx = -1;

  // Modal state
  private modal: ModalKind = null;
  private modalIdx = 0;
  private modalScroll = 0;
  private modalSessions: SessionInfo[] = [];
  private modalProviders: string[] = [];
  private modalConfiguredProviders: Set<string> = new Set();
  private modalProvidersTotal = 0;
  private modalModels: Array<{ provider: string; provider_name: string; model_id: string; model: string; context_window: number; active: boolean }> = [];
  private modalPlugins: Array<{ name: string; format: string; enabled: boolean; skills: string[]; mcp_servers: string[]; source: string }> = [];
  private modalMcps: Array<{ name: string; transport: string; enabled: boolean; plugin: string; command: string; url: string }> = [];
  private cfgProvider: {
    id: string;
    name: string;
    base_url: string;
    env: string[];
    transport: string;
    has_api_key: boolean;
    models: string[];
  } | null = null;
  private cfgModel = '';
  private cfgApiKey = '';
  private cfgField: 'model' | 'key' = 'model';
  private mediaDir = process.cwd();
  private mediaEntries: Array<{ name: string; fullPath: string; isDir: boolean; sizeText: string }> = [];

  // Interaction & lifecycle
  private hitboxes: Hitbox[] = [];
  private hoverCol = -1;
  private hoverRow = -1;
  private running = false;
  private renderScheduled = false;
  private exitResolve: (() => void) | null = null;
  private composerTopRow = 1;
  private composerBottomRow = 1;
  private statusText = 'Ready';

  constructor(client: HarnessClient, url: string, sessionId: string) {
    this.client = client;
    this.url = url;
    this.sessionId = sessionId;
    this.openTabs = [{ id: sessionId, title: 'New session' }];
    this.entries = [];
  }

  async init(): Promise<void> {
    try {
      const h = await this.client.health();
      if (h.provider) this.providerId = h.provider;
      if (h.model_id) this.modelId = h.model_id;
      else if (h.model) this.modelId = h.model;
      if (h.context_window) this.contextWindow = h.context_window;
      if (typeof h.mirage_enabled === 'boolean') this.mirageEnabled = h.mirage_enabled;
      if (typeof h.time_context === 'boolean') this.timeContextEnabled = h.time_context;
    } catch {
      // ignore
    }
    try {
      const hist = await this.client.history(this.sessionId);
      if (hist.permission?.mode) this.permissionMode = hist.permission.mode;
      if (hist.messages.length > 0) {
        this.entries = [];
        for (const m of hist.messages) {
          this.entries.push({
            kind: m.role === 'user' ? 'user' : m.role === 'assistant' ? 'assistant' : 'system',
            text: m.content,
          });
        }
      }
    } catch {
      // fresh session
    }
  }

  async start(): Promise<void> {
    await this.init();
    this.running = true;

    const out = process.stdout;
    const inp = process.stdin;
    // CRITICAL (OpenTUI/OpenCode order): enable raw mode FIRST so libuv does not
    // overwrite ENABLE_MOUSE_INPUT / ENABLE_VIRTUAL_TERMINAL_INPUT on Windows ConPTY.
    if (inp.isTTY) inp.setRawMode(true);
    inp.resume();
    inp.setEncoding('utf8');
    out.write('\x1b[?1049h\x1b[?1000h\x1b[?1002h\x1b[?1003h\x1b[?1006h\x1b[?25l');

    const onData = (chunk: string) => {
      for (const ev of parseInputChunk(chunk)) {
        // Only reset idle recap timer on real user activity, not stray mouse moves (?1003h)
        if (ev.kind !== 'mouse' || (ev.action !== 'move' && ev.action !== 'release')) {
          this.resetIdleRecapTimer();
        }
        this.handleInput(ev);
      }
    };
    const onResize = () => {
      this.prevFrame = [];
      this.scheduleRender();
    };
    inp.on('data', onData);
    out.on('resize', onResize);
    this.resetIdleRecapTimer();
    this.startBackgroundEventListener();

    this.render();

    await new Promise<void>((resolve) => {
      this.exitResolve = resolve;
    });

    if (this.idleRecapTimer) {
      clearTimeout(this.idleRecapTimer);
      this.idleRecapTimer = null;
    }
    if (this.renderTimer) {
      clearTimeout(this.renderTimer);
      this.renderTimer = null;
    }
    this.bgEventsAbort?.abort();
    this.bgEventsAbort = null;
    inp.off('data', onData);
    out.off('resize', onResize);
    out.write('\x1b[?1006l\x1b[?1003l\x1b[?1002l\x1b[?1000l\x1b[?25h\x1b[?1049l');
    if (inp.isTTY) inp.setRawMode(false);
    inp.pause();
  }

  private recapEnabled = true;
  private recapSentForTurn = false;
  private idleRecapTimer: ReturnType<typeof setTimeout> | null = null;
  private promptSuggestion = '';
  private prevFrame: string[] = [];
  private prevFrameCols = 0;
  private lastRenderAt = 0;
  private renderTimer: ReturnType<typeof setTimeout> | null = null;
  private bgEventsAbort: AbortController | null = null;

  private startBackgroundEventListener(): void {
    this.bgEventsAbort?.abort();
    const ac = new AbortController();
    this.bgEventsAbort = ac;
    const sid = this.sessionId;
    const seenBg = new Set<string>();
    void (async () => {
      try {
        for await (const ev of this.client.subscribeEvents(sid, ac.signal)) {
          if (!this.running || this.sessionId !== sid) break;
          if (ev.type === 'ui.brief' && ev.run_id && !seenBg.has(ev.run_id)) {
            seenBg.add(ev.run_id);
            const msg = String((ev.data ?? {}).message ?? '').trim();
            if (msg) {
              this.entries.push({ kind: 'assistant', text: msg, ts: Date.now() });
              sendTerminalNotification(msg, 'ZeroHarness Brief');
              this.scheduleRender();
            }
            continue;
          }
          if (ev.type === 'ui.file' && ev.run_id && !seenBg.has(ev.run_id)) {
            seenBg.add(ev.run_id);
            const fname = String((ev.data ?? {}).name ?? (ev.data ?? {}).path ?? '').trim();
            const fpath = String((ev.data ?? {}).path ?? fname);
            const cap = String((ev.data ?? {}).caption ?? '').trim();
            if (fname) {
              this.entries.push({ kind: 'assistant', text: `📎 ${fname}${cap ? ` — ${cap}` : ''} (${fpath})`, ts: Date.now() });
              this.scheduleRender();
            }
            continue;
          }
          if (ev.type === 'run.end' && ev.run_id && ev.run_id !== this.activeRunId && !seenBg.has(ev.run_id)) {
            seenBg.add(ev.run_id);
            const out = String((ev.data ?? {}).output ?? '').trim();
            if (out) {
              this.entries.push({ kind: 'assistant', text: out, ts: Date.now() });
              this.scheduleRender();
            }
          }
        }
      } catch {
        // ignore abort or disconnect
      }
    })();
  }
  private verboseMode = false;
  private spinnerIdx = 0;
  private spinnerTimer: ReturnType<typeof setInterval> | null = null;
  private lastEscAt = 0;
  private questionIdx = 0;
  private queuedPrompts: string[] = [];

  private startSpinner(): void {
    if (this.spinnerTimer) return;
    this.spinnerTimer = setInterval(() => {
      this.spinnerIdx = (this.spinnerIdx + 1) % SPINNER_FRAMES.length;
      if (this.streaming && this.running) this.scheduleRender();
    }, 120);
  }

  private stopSpinner(): void {
    if (this.spinnerTimer) {
      clearInterval(this.spinnerTimer);
      this.spinnerTimer = null;
    }
  }

  private resetIdleRecapTimer(): void {
    if (this.idleRecapTimer) clearTimeout(this.idleRecapTimer);
    if (!this.recapEnabled || !this.running || this.streaming) return;
    const rawMs = Number(process.env.ZEROHARNESS_RECAP_IDLE_MS ?? process.env.MICRO_HARNESS_RECAP_IDLE_MS ?? '');
    const idleMs = Number.isFinite(rawMs) && rawMs >= 5_000 ? rawMs : 90_000;
    this.idleRecapTimer = setTimeout(() => {
      this.idleRecapTimer = null;
      if (!this.running || this.streaming || !this.recapEnabled || this.recapSentForTurn) return;
      if (this.entries.length === 0) return;
      this.recapSentForTurn = true;
      void this.client.requestRecap(this.sessionId).then((res) => {
        if (res?.recap && this.running) {
          this.entries.push({
            kind: 'system',
            text: `※ recap: ${res.recap} (turn off recaps in /config)`,
          });
          this.scheduleRender();
        }
      }).catch(() => {});
    }, idleMs);
  }

  private quit(): void {
    if (!this.running) return;
    this.running = false;
    this.stopSpinner();
    if (this.idleRecapTimer) {
      clearTimeout(this.idleRecapTimer);
      this.idleRecapTimer = null;
    }
    if (this.renderTimer) {
      clearTimeout(this.renderTimer);
      this.renderTimer = null;
    }
    this.bgEventsAbort?.abort();
    this.bgEventsAbort = null;
    this.activeAbort?.abort();
    this.exitResolve?.();
  }

  private scheduleRender(): void {
    if (this.renderScheduled || !this.running) return;
    this.renderScheduled = true;
    const now = performance.now();
    const minIntervalMs = this.streaming ? 33 : 0;
    const waitMs = Math.max(0, minIntervalMs - (now - this.lastRenderAt));
    const flush = () => {
      this.renderScheduled = false;
      this.renderTimer = null;
      if (this.running) this.render();
    };
    if (waitMs > 0) {
      this.renderTimer = setTimeout(flush, waitMs);
    } else {
      setImmediate(flush);
    }
  }

  private openThinkingModal(): void {
    this.modal = 'thinking';
    const list = this.supportedEfforts.length ? this.supportedEfforts : [...THINK_DEPTHS];
    this.modalIdx = Math.max(0, list.indexOf(this.thinkingDepth));
    this.modalScroll = 0;
    this.scheduleRender();
  }

  private openPermissionsModal(): void {
    this.modal = 'permissions';
    this.modalIdx = Math.max(0, MODES.indexOf(this.permissionMode as (typeof MODES)[number]));
    this.modalScroll = 0;
    this.scheduleRender();
  }

  private async setThinking(depth: (typeof THINK_DEPTHS)[number]): Promise<void> {
    this.modal = null;
    try {
      await this.client.setThinkingDepth(this.sessionId, depth);
      this.thinkingDepth = depth;
      this.statusText = `Thinking: ${depth}`;
    } catch (err) {
      this.entries.push({ kind: 'error', text: String(err) });
    }
    this.scheduleRender();
  }

  private async setPermission(mode: string): Promise<void> {
    this.modal = null;
    try {
      const res = await this.client.setPermission(this.sessionId, mode);
      this.permissionMode = res.permission.mode;
      this.entries.push({ kind: 'system', text: `Permission -> ${MODE_LABELS[this.permissionMode] ?? this.permissionMode}` });
      this.statusText = `Mode: ${MODE_LABELS[this.permissionMode] ?? this.permissionMode}`;
    } catch (err) {
      this.entries.push({ kind: 'error', text: String(err) });
    }
    this.scheduleRender();
  }

  private async cycleThinking(): Promise<void> {
    this.openThinkingModal();
  }

  private async cyclePermission(): Promise<void> {
    this.openPermissionsModal();
  }

  private getUserTurnEntries(): Array<{ turnIndex: number; entryIndex: number; text: string }> {
    const out: Array<{ turnIndex: number; entryIndex: number; text: string }> = [];
    let turnIndex = 0;
    for (let i = 0; i < this.entries.length; i += 1) {
      const e = this.entries[i];
      if (e.kind === 'user') {
        out.push({ turnIndex, entryIndex: i, text: e.text });
        turnIndex += 1;
      }
    }
    return out;
  }

  private openRevertModal(): void {
    this.modalIdx = 0;
    this.modalScroll = 0;
    this.modal = 'revert';
    this.scheduleRender();
  }

  private async revertToTurn(userTurnIndex: number): Promise<void> {
    if (this.streaming) {
      await this.cancelActiveRun();
    }
    const turns = this.getUserTurnEntries();
    if (userTurnIndex < 0 || userTurnIndex >= turns.length) {
      this.entries.push({ kind: 'error', text: `Turn #${userTurnIndex + 1} is out of range.` });
      this.scheduleRender();
      return;
    }
    try {
      const res = await this.client.revertSession(this.sessionId, userTurnIndex);
      const cutAt = turns[userTurnIndex].entryIndex;
      this.entries = this.entries.slice(0, cutAt);
      this.inputText = res.reverted_prompt;
      this.cursor = this.inputText.length;
      this.modal = null;
      this.scrollOffset = 0;
      this.statusText = `Reverted turn #${userTurnIndex + 1} (removed ${res.removed_count} msgs)`;
      this.entries.push({
        kind: 'system',
        text: `Reverted to before turn #${userTurnIndex + 1}. Prompt restored to composer.`,
      });
    } catch (err) {
      this.modal = null;
      this.entries.push({ kind: 'error', text: `Revert failed: ${String(err)}` });
    }
    this.scheduleRender();
  }

  private async openSessionsModal(): Promise<void> {
    try {
      const res = await this.client.sessions();
      this.modalSessions = res.sessions;
      this.modalIdx = 0;
      this.modal = 'sessions';
    } catch (err) {
      this.entries.push({ kind: 'error', text: String(err) });
    }
    this.scheduleRender();
  }

  private async openProviderConfig(providerId: string): Promise<void> {
    try {
      const info = await this.client.getProvider(providerId);
      this.cfgProvider = info;
      this.cfgModel = this.providerId === providerId && this.modelId
        ? this.modelId
        : (info.models[0] ?? '');
      this.cfgApiKey = '';
      this.cfgField = 'model';
      this.modal = 'provider_config';
      this.modalIdx = 0;
      this.modalScroll = 0;
    } catch (err) {
      this.entries.push({ kind: 'error', text: String(err) });
      this.modal = null;
    }
    this.scheduleRender();
  }

  private async saveProviderConfig(): Promise<void> {
    if (!this.cfgProvider) return;
    const modelId = this.cfgModel.trim() || this.cfgProvider.models[0] || '';
    const fullSpec = modelId ? `${this.cfgProvider.id}:${modelId}` : this.cfgProvider.id;
    try {
      const res = await this.client.updateSettings({
        provider: this.cfgProvider.id,
        model: fullSpec,
        ...(this.cfgApiKey.trim() ? { api_key: this.cfgApiKey.trim() } : {}),
      });
      this.providerId = res.provider;
      this.modelId = res.model_id;
      this.contextWindow = res.context_window;
      if (Array.isArray(res.supported_efforts) && res.supported_efforts.length > 0) {
        this.supportedEfforts = res.supported_efforts.filter((e): e is (typeof THINK_DEPTHS)[number] =>
          THINK_DEPTHS.includes(e as (typeof THINK_DEPTHS)[number]),
        );
        if (!this.supportedEfforts.includes(this.thinkingDepth)) {
          const fallback = (res.default_effort || this.supportedEfforts[0] || 'off') as (typeof THINK_DEPTHS)[number];
          this.thinkingDepth = fallback;
          void this.client.setThinkingDepth(this.sessionId, fallback).catch(() => {});
        }
      }
      this.statusText = `Switched to ${res.model}`;
      this.entries.push({ kind: 'system', text: `Active model -> ${res.model} (ctx ${Math.round(res.context_window / 1000)}k)` });
      this.modal = null;
    } catch (err) {
      this.entries.push({ kind: 'error', text: String(err) });
    }
    this.scheduleRender();
  }

  private async openModelsModal(query = ''): Promise<void> {
    try {
      const res = await this.client.models(query);
      this.modalModels = res.models ?? [];
      this.modalIdx = Math.max(0, this.modalModels.findIndex((m) => m.active));
      this.modalScroll = Math.max(0, this.modalIdx - 4);
      this.modal = 'models';
    } catch (err) {
      this.entries.push({ kind: 'error', text: String(err) });
    }
    this.scheduleRender();
  }

  private async selectModel(fullSpec: string): Promise<void> {
    try {
      const res = await this.client.updateSettings({ model: fullSpec });
      this.providerId = res.provider;
      this.modelId = res.model_id;
      this.contextWindow = res.context_window;
      if (Array.isArray(res.supported_efforts) && res.supported_efforts.length > 0) {
        this.supportedEfforts = res.supported_efforts.filter((e): e is (typeof THINK_DEPTHS)[number] =>
          THINK_DEPTHS.includes(e as (typeof THINK_DEPTHS)[number]),
        );
        if (!this.supportedEfforts.includes(this.thinkingDepth)) {
          const fallback = (res.default_effort || this.supportedEfforts[0] || 'off') as (typeof THINK_DEPTHS)[number];
          this.thinkingDepth = fallback;
          void this.client.setThinkingDepth(this.sessionId, fallback).catch(() => {});
        }
      }
      this.modal = null;
      this.statusText = `Model: ${res.model}`;
    } catch (err) {
      this.entries.push({ kind: 'error', text: String(err) });
    }
    this.scheduleRender();
  }

  private async openProvidersModal(query = ''): Promise<void> {
    try {
      const res = await this.client.providers(query);
      this.modalProviders = res.providers;
      this.modalConfiguredProviders = new Set(res.configured ?? []);
      this.modalProvidersTotal = res.total;
      this.modalIdx = 0;
      this.modalScroll = 0;
      this.modal = 'providers';
    } catch (err) {
      this.entries.push({ kind: 'error', text: String(err) });
    }
    this.scheduleRender();
  }

  private stripVisualArtifacts(content: string): string {
    return content.replace(/<visual_artifact\b[^>]*>[\s\S]*?<\/visual_artifact>\s*/gi, '').trim();
  }

  private async resumeSession(sid: string): Promise<void> {
    this.modal = null;
    this.sessionId = sid;
    this.scrollOffset = 0;
    this.sessionTitle = 'New session';
    this.totalTokens = 0;
    this.contextTokens = 0;
    this.cachedTokens = 0;
    this.lastTtftMs = 0;
    this.lastTokPerSec = 0;
    this.todos = [];
    this.injections = [];
    this.entries = [];
    try {
      const hist = await this.client.history(sid);
      this.permissionMode = hist.permission?.mode ?? 'workspace-write';
      const events = hist.events ?? [];
      if (events.length > 0) {
        let pendingInjections: HarnessStreamEvent[] = [];
        const flushPendingInjections = () => {
          for (const inj of pendingInjections) this.applyEvent(inj);
          pendingInjections = [];
        };
        for (const ev of events) {
          const d = ev.data ?? {};
          if (ev.type === 'session.title') {
            this.applyEvent(ev);
          } else if (ev.type === 'context.injection') {
            // Mirage injections are emitted just before run.start; attach them
            // under the Working block AFTER the user bubble for clean ordering.
            if (d.source === 'mirage' && this.entries.length === 0) {
              pendingInjections.push(ev);
            } else {
              this.applyEvent(ev);
            }
          } else if (ev.type === 'run.start') {
            const prompt = this.stripVisualArtifacts(String(d.prompt ?? ''));
            if (prompt) this.entries.push({ kind: 'user', text: prompt });
            flushPendingInjections();
          } else if (ev.type === 'step.end') {
            const usage = (d.usage ?? {}) as Record<string, number>;
            const inTok = Number(usage.input_tokens ?? 0);
            const cachedTok = Number(usage.cached_tokens ?? 0);
            if (inTok > 0) this.contextTokens = inTok;
            if (cachedTok > 0) this.cachedTokens += cachedTok;
          } else if (ev.type === 'tool.call' || ev.type === 'tool.result' || ev.type === 'todo.updated' || ev.type === 'error') {
            this.applyEvent(ev);
          } else if (ev.type === 'run.end') {
            flushPendingInjections();
            const usage = (d.usage ?? {}) as Record<string, number>;
            const tot = Number(usage.total_tokens ?? 0);
            const inTok = Number(usage.input_tokens ?? 0);
            const cachedTok = Number(usage.cached_tokens ?? 0);
            if (tot > 0) this.totalTokens += tot;
            if (inTok > 0) this.contextTokens = inTok;
            if (cachedTok > 0) this.cachedTokens += cachedTok;
            const out = String(d.output ?? '').trim();
            if (out) this.entries.push({ kind: 'assistant', text: out });
          }
        }
        flushPendingInjections();
      } else {
        this.entries = hist.messages
          .map((m) => ({
            kind: (m.role === 'user' ? 'user' : m.role === 'assistant' ? 'assistant' : 'system') as ChatEntry['kind'],
            text: m.role === 'user' ? this.stripVisualArtifacts(m.content) : m.content,
          }))
          .filter((e) => e.text.length > 0);
      }
      if (this.entries.length === 0) {
        this.entries.push({ kind: 'system', text: `Resumed empty session ${sid}` });
      }
      this.statusText = `Resumed ${sid}`;
    } catch (err) {
      this.entries.push({ kind: 'error', text: String(err) });
    }
    this.scheduleRender();
  }

  private startNewSession(): void {
    this.modal = null;
    const newId = `sess_${Math.random().toString(16).slice(2, 14)}`;
    // Keep existing tab title synced, then append and switch to the new tab.
    const cur = this.openTabs.find((t) => t.id === this.sessionId);
    if (cur) cur.title = this.sessionTitle || cur.title;
    const tabTitle = this.openTabs.length >= 1 ? `New session ${this.openTabs.length + 1}` : 'New session';
    this.openTabs.push({ id: newId, title: tabTitle });
    if (this.openTabs.length > 6) this.openTabs.shift();
    this.sessionId = newId;
    this.sessionTitle = tabTitle;
    this.entries = [];
    this.todos = [];
    this.injections = [];
    this.totalTokens = 0;
    this.contextTokens = 0;
    this.cachedTokens = 0;
    this.lastTtftMs = 0;
    this.lastTokPerSec = 0;
    this.scrollOffset = 0;
    this.statusText = tabTitle;
    this.scheduleRender();
  }

  private async cancelActiveRun(): Promise<void> {
    if (!this.streaming) return;
    this.activeAbort?.abort();
    if (this.activeRunId) {
      await this.client.cancelRun(this.activeRunId).catch(() => {});
    }
    this.streaming = false;
    this.activeRunId = '';
    this.statusText = 'Cancelled';
    this.entries.push({ kind: 'system', text: 'Run cancelled.' });
    this.scheduleRender();
  }

  private openMediaExplorer(dir?: string): void {
    const target = dir ? path.resolve(dir) : this.mediaDir;
    const entries: Array<{ name: string; fullPath: string; isDir: boolean; sizeText: string }> = [];
    const home = os.homedir();
    const oneDrive = process.env.OneDrive || process.env.OneDriveConsumer || path.join(home, 'OneDrive');
    const shortcuts: Array<{ name: string; p: string }> = [
      { name: '[Home] Pictures', p: path.join(home, 'Pictures') },
      { name: '[Home] Downloads', p: path.join(home, 'Downloads') },
      { name: '[Home] Desktop', p: path.join(home, 'Desktop') },
    ];
    if (oneDrive && fs.existsSync(oneDrive)) {
      shortcuts.push({ name: '[OneDrive] Root', p: oneDrive });
      for (const sub of ['Pictures', 'Desktop', 'Documents', 'Screenshots']) {
        const sp = path.join(oneDrive, sub);
        if (fs.existsSync(sp)) {
          shortcuts.push({ name: `[OneDrive] ${sub}`, p: sp });
        }
      }
      const picShots = path.join(oneDrive, 'Pictures', 'Screenshots');
      if (fs.existsSync(picShots)) {
        shortcuts.push({ name: '[OneDrive] Screenshots', p: picShots });
      }
    }
    const localShots = path.join(home, 'Pictures', 'Screenshots');
    if (fs.existsSync(localShots)) {
      shortcuts.push({ name: '[Home] Screenshots', p: localShots });
    }
    for (const sc of shortcuts) {
      if (fs.existsSync(sc.p) && path.resolve(sc.p) !== target) {
        entries.push({ name: sc.name, fullPath: sc.p, isDir: true, sizeText: 'shortcut' });
      }
    }
    const parent = path.dirname(target);
    if (parent !== target) {
      entries.push({ name: '..', fullPath: parent, isDir: true, sizeText: 'parent' });
    }
    try {
      const dirents = fs.readdirSync(target, { withFileTypes: true });
      const dirs: Array<{ name: string; fullPath: string; isDir: boolean; sizeText: string }> = [];
      const imgs: Array<{ name: string; fullPath: string; isDir: boolean; sizeText: string }> = [];
      for (const d of dirents) {
        if (d.name.startsWith('.')) continue;
        const fp = path.join(target, d.name);
        if (d.isDirectory()) {
          dirs.push({ name: d.name + '/', fullPath: fp, isDir: true, sizeText: 'dir' });
        } else if (/\.(png|jpe?g|gif|webp)$/i.test(d.name)) {
          let kb = '?';
          try {
            const bytes = fs.statSync(fp).size;
            kb = bytes >= 1024 * 1024 ? `${(bytes / (1024 * 1024)).toFixed(1)} MB` : `${(bytes / 1024).toFixed(1)} KB`;
          } catch { /* ignore */ }
          imgs.push({ name: d.name, fullPath: fp, isDir: false, sizeText: kb });
        }
      }
      dirs.sort((a, b) => a.name.localeCompare(b.name));
      imgs.sort((a, b) => a.name.localeCompare(b.name));
      entries.push(...dirs, ...imgs);
    } catch (err) {
      this.statusText = `Cannot read ${target}`;
    }
    this.mediaDir = target;
    this.mediaEntries = entries;
    this.modal = 'media';
    this.modalIdx = 0;
    this.modalScroll = 0;
    this.scheduleRender();
  }

  private async attachFromClipboard(): Promise<void> {
    if (process.platform !== 'win32') {
      this.statusText = 'Clipboard image paste supported on Windows; paste file path directly';
      this.scheduleRender();
      return;
    }
    const outPath = path.join(os.tmpdir(), `zeroharness_clip_${Date.now()}.png`);
    const ps = [
      'Add-Type -AssemblyName System.Windows.Forms,System.Drawing',
      '$img = [System.Windows.Forms.Clipboard]::GetImage()',
      `if ($img -ne $null) { $img.Save('${outPath.replace(/'/g, "''")}', [System.Drawing.Imaging.ImageFormat]::Png); 'IMAGE' }`,
      'elseif ([System.Windows.Forms.Clipboard]::ContainsFileDropList()) { [System.Windows.Forms.Clipboard]::GetFileDropList() -join "`n" }',
      'else { [System.Windows.Forms.Clipboard]::GetText() }',
    ].join('; ');
    this.statusText = 'Reading clipboard...';
    this.scheduleRender();
    execFile('powershell', ['-NoProfile', '-STA', '-Command', ps], { timeout: 8000 }, (err, stdout) => {
      if (err) {
        this.statusText = 'Clipboard read failed';
        this.scheduleRender();
        return;
      }
      const out = stdout.trim();
      if (out === 'IMAGE' && fs.existsSync(outPath)) {
        this.attachedImages.push({ path: outPath, name: path.basename(outPath) });
        this.statusText = `Attached clipboard image (${this.attachedImages.length})`;
      } else if (out) {
        const consumed = this.extractAndAttachImagePaths(out);
        if (consumed.attached > 0) {
          this.statusText = `Attached ${consumed.attached} image(s)`;
          if (consumed.remaining) {
            this.inputText = this.inputText.slice(0, this.cursor) + consumed.remaining + this.inputText.slice(this.cursor);
            this.cursor += consumed.remaining.length;
          }
        } else {
          this.inputText = this.inputText.slice(0, this.cursor) + out + this.inputText.slice(this.cursor);
          this.cursor += out.length;
          this.statusText = 'Idle';
        }
      } else {
        this.statusText = 'Clipboard is empty';
      }
      this.scheduleRender();
    });
  }

  private async openImagePicker(): Promise<void> {
    if (process.platform !== 'win32') {
      this.statusText = 'Drag & drop or paste an image file path directly';
      this.scheduleRender();
      return;
    }
    const ps = [
      'Add-Type -AssemblyName System.Windows.Forms',
      '$dlg = New-Object System.Windows.Forms.OpenFileDialog',
      "$dlg.Filter = 'Images (*.png;*.jpg;*.jpeg;*.gif;*.webp)|*.png;*.jpg;*.jpeg;*.gif;*.webp'",
      '$dlg.Multiselect = $true',
      'if ($dlg.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { $dlg.FileNames -join "`n" }',
    ].join('; ');
    this.statusText = 'Opening image picker...';
    this.scheduleRender();
    execFile('powershell', ['-NoProfile', '-STA', '-Command', ps], { timeout: 60000 }, (err, stdout) => {
      if (!err && stdout.trim()) {
        for (const raw of stdout.trim().split(/\r?\n/)) {
          const p = raw.trim();
          if (p && fs.existsSync(p)) {
            this.attachedImages.push({ path: path.resolve(p), name: path.basename(p) });
          }
        }
        this.statusText = `Attached ${this.attachedImages.length} image(s)`;
      } else {
        this.statusText = 'Idle';
      }
      this.scheduleRender();
    });
  }

  private extractAndAttachImagePaths(raw: string): { attached: number; remaining: string } {
    const imgExtRe = /(?:"([^"]+\.(?:png|jpe?g|gif|webp))"|'([^']+\.(?:png|jpe?g|gif|webp))'|((?:[A-Za-z]:\\|\/|\.\.?[\\/])?\S+\.(?:png|jpe?g|gif|webp)))/gi;
    let attached = 0;
    const remaining = raw.replace(imgExtRe, (full, q1, q2, bare) => {
      const candidate = String(q1 || q2 || bare || '').trim();
      if (candidate && fs.existsSync(candidate)) {
        const abs = path.resolve(candidate);
        this.attachedImages.push({ path: abs, name: path.basename(abs) });
        attached += 1;
        return '';
      }
      return full;
    });
    return { attached, remaining: remaining.replace(/\s{2,}/g, ' ').trim() };
  }

  private getSlashMatches(): Array<{ cmd: string; desc: string }> {
    if (this.modal || !this.inputText.startsWith('/') || this.inputText.includes(' ') || this.inputText.includes('\n')) {
      return [];
    }
    const q = this.inputText.toLowerCase();
    return SLASH_COMMANDS.filter((s) => s.cmd.toLowerCase().startsWith(q));
  }

  private runSlashSelection(cmd: string): void {
    const needsArg = cmd === '/attach' || cmd === '/image' || cmd === '/search' || cmd === '/plugin';
    if (needsArg) {
      this.inputText = (cmd === '/plugin' ? '/plugin install ' : cmd + ' ');
      this.cursor = this.inputText.length;
    } else {
      this.inputText = '';
      this.cursor = 0;
      void this.handleSlash(cmd);
    }
    this.slashIdx = 0;
    this.slashScroll = 0;
    this.scheduleRender();
  }

  private async submitPrompt(): Promise<void> {
    let text = this.inputText.trim();
    if (!text && this.attachedImages.length === 0) return;
    this.inputText = '';
    this.cursor = 0;
    this.historyIdx = -1;

    if (!text.startsWith('/')) {
      const extracted = this.extractAndAttachImagePaths(text);
      if (extracted.attached > 0) {
        text = extracted.remaining || 'Describe this image clearly.';
      }
    }

    if (text && this.promptHistory[this.promptHistory.length - 1] !== text) {
      this.promptHistory.push(text);
    }

    // Direct shell escape: `! <command>`
    if (text.startsWith('!') && text.length > 1) {
      const cmd = text.slice(1).trim();
      this.entries.push({ kind: 'user', text: `! ${cmd}` });
      this.scheduleRender();
      exec(cmd, { cwd: process.cwd(), timeout: 15_000, maxBuffer: 512 * 1024 }, (err, stdout, stderr) => {
        const raw = [stdout, stderr, err && !stderr ? err.message : ''].filter(Boolean).join('\n').trim() || '(no output)';
        const lines = raw.split(/\r?\n/);
        const maxLines = this.verboseMode ? 80 : 12;
        const preview = lines.slice(0, maxLines).map((l, idx) => (idx === 0 ? `  ⎿  ${l}` : `     ${l}`));
        if (lines.length > maxLines) preview.push(`     … +${lines.length - maxLines} lines (ctrl+o to expand)`);
        this.entries.push({ kind: 'system', text: preview.join('\n') });
        this.scheduleRender();
      });
      return;
    }

    if (this.pendingQuestion) {
      const pq = this.pendingQuestion;
      this.pendingQuestion = null;
      const isSkip = text.toLowerCase() === '/skip' || text.toLowerCase() === 'skip';
      const numIdx = /^\d+$/.test(text) ? Number.parseInt(text, 10) - 1 : -1;
      const chosen = numIdx >= 0 && numIdx < pq.options.length ? pq.options[numIdx] : '';
      const payload = isSkip
        ? { skipped: true }
        : chosen
          ? { answers: { [pq.question]: chosen }, selected: [chosen], skipped: false }
          : { answers: { [pq.question]: text }, custom: text, skipped: false };
      this.entries.push({ kind: 'user', text: isSkip ? '[Skipped question]' : (chosen || text) });
      this.statusText = 'Sending answer...';
      this.scheduleRender();
      try {
        await this.client.answerQuestion(pq.questionId, payload);
        this.statusText = 'Answer submitted';
      } catch (err) {
        this.entries.push({ kind: 'error', text: `Answer failed: ${String(err)}` });
      }
      this.scheduleRender();
      return;
    }

    if (text.startsWith('/')) {
      await this.handleSlash(text);
      return;
    }

    if (this.streaming) {
      if (text) {
        this.statusText = 'Queuing steer...';
        this.scheduleRender();
        try {
          await this.client.steerSession(this.sessionId, text);
          this.statusText = 'Steer queued for next step';
          this.entries.push({ kind: 'system', text: `Steer queued: ${text}` });
        } catch (err) {
          this.entries.push({ kind: 'error', text: `Steer failed: ${String(err)}` });
        }
      } else {
        this.statusText = 'Wait or press Esc to cancel active run';
      }
      this.scheduleRender();
      return;
    }

    const imagesToSend = this.attachedImages.map((img) => ({ path: img.path, filename: img.name }));
    const imgBadge = this.attachedImages.length > 0
      ? ` [${this.attachedImages.map((i) => i.name).join(', ')}]`
      : '';
    this.attachedImages = [];

    this.entries.push({ kind: 'user', text: text + imgBadge, ts: Date.now() });
    this.scrollOffset = 0;
    this.streaming = true;
    this.firstDeltaSeen = false;
    this.streamStartedAt = performance.now();
    this.agentState = 'Starting...';
    this.statusText = 'Working';
    this.activeAbort = new AbortController();
    this.scheduleRender();

    try {
      for await (const ev of this.client.streamRun(text, {
        sessionId: this.sessionId,
        images: imagesToSend,
        signal: this.activeAbort.signal,
      })) {
        this.applyEvent(ev);
        this.scheduleRender();
      }
    } catch (err) {
      if ((err as { name?: string })?.name !== 'AbortError') {
        this.entries.push({ kind: 'error', text: String(err) });
      }
    } finally {
      this.streaming = false;
      this.activeRunId = '';
      this.activeAbort = null;
      this.lastLatencyMs = Math.round(performance.now() - this.streamStartedAt);
      this.agentState = 'Idle';
      this.statusText = `Idle · ${this.lastLatencyMs}ms`;
      this.recapSentForTurn = false;
      this.resetIdleRecapTimer();
      const sidForSug = this.sessionId;
      void this.client.requestSuggestion(sidForSug).then((res) => {
        if (res?.suggestion && this.running && !this.streaming && !this.inputText && this.sessionId === sidForSug) {
          this.promptSuggestion = res.suggestion;
          this.scheduleRender();
        }
      }).catch(() => {});
      this.scheduleRender();
    }
  }

  private async handleSlash(line: string): Promise<void> {
    const [cmd, ...rest] = line.split(/\s+/);
    const arg = rest.join(' ').trim();
    switch (cmd) {
      case '/exit':
      case '/quit':
        this.quit();
        return;
      case '/help':
        this.modal = 'help';
        break;
      case '/clear':
        this.entries = [];
        this.scrollOffset = 0;
        break;
      case '/new':
        this.startNewSession();
        return;
      case '/sessions':
        await this.openSessionsModal();
        return;
      case '/settings':
      case '/config':
        this.modal = 'settings';
        this.modalIdx = 0;
        this.modalScroll = 0;
        break;
      case '/recap': {
        const sub = arg.toLowerCase();
        if (sub === 'off') {
          this.recapEnabled = false;
          this.statusText = 'Idle recaps: OFF';
          this.entries.push({ kind: 'system', text: 'Idle recaps turned off.' });
        } else if (sub === 'on') {
          this.recapEnabled = true;
          this.resetIdleRecapTimer();
          this.statusText = 'Idle recaps: ON';
          this.entries.push({ kind: 'system', text: 'Idle recaps turned on.' });
        } else {
          this.statusText = 'Generating recap...';
          this.scheduleRender();
          try {
            const res = await this.client.requestRecap(this.sessionId);
            if (res?.recap) {
              this.entries.push({ kind: 'system', text: `※ recap: ${res.recap} (turn off recaps in /config)` });
            } else {
              this.entries.push({ kind: 'system', text: '(nothing to recap yet)' });
            }
          } catch (err) {
            this.entries.push({ kind: 'error', text: String(err) });
          }
          this.statusText = 'Ready';
        }
        break;
      }
      case '/vim': {
        const cur = (this as unknown as { vimEnabled?: boolean }).vimEnabled ?? false;
        const next = arg ? arg.toLowerCase() === 'on' : !cur;
        (this as unknown as { vimEnabled?: boolean; vimState?: VimState }).vimEnabled = next;
        (this as unknown as { vimState?: VimState }).vimState = createVimState(next ? 'normal' : 'insert');
        this.statusText = `Vim mode: ${next ? 'ON (NORMAL)' : 'OFF'}`;
        this.entries.push({ kind: 'system', text: `Vim editing mode: ${next ? 'ON' : 'OFF'}` });
        break;
      }
      case '/copy': {
        let lastText = '';
        for (let i = this.entries.length - 1; i >= 0; i--) {
          if (this.entries[i]!.kind === 'assistant' && this.entries[i]!.text.trim()) {
            lastText = this.entries[i]!.text;
            break;
          }
        }
        if (!lastText) {
          this.entries.push({ kind: 'system', text: '(no assistant message to copy yet)' });
        } else {
          const ok = copyTextToClipboard(lastText);
          this.entries.push({
            kind: 'system',
            text: ok ? `Copied last response (${lastText.length} chars) to clipboard.` : 'Clipboard copy unavailable on this platform.',
          });
        }
        break;
      }
      case '/unattach':
        this.attachedImages = [];
        this.statusText = 'Cleared image attachments';
        break;
      case '/attach': {
        const cleaned = arg.replace(/^["']|["']$/g, '').trim();
        if (!cleaned || !fs.existsSync(cleaned)) {
          this.entries.push({ kind: 'error', text: `Image not found: ${cleaned || '(empty path)'}` });
        } else {
          const abs = path.resolve(cleaned);
          this.attachedImages.push({ path: abs, name: path.basename(abs) });
          this.statusText = `Attached ${path.basename(abs)} (${this.attachedImages.length})`;
        }
        break;
      }
      case '/image': {
        if (!arg) {
          this.entries.push({ kind: 'error', text: 'Usage: /image <path> [prompt]' });
          break;
        }
        let imgPath = '';
        let prompt = 'Describe this image clearly.';
        if (arg.startsWith('"') || arg.startsWith("'")) {
          const q = arg[0];
          const endQ = arg.indexOf(q, 1);
          if (endQ > 0) {
            imgPath = arg.slice(1, endQ);
            prompt = arg.slice(endQ + 1).trim() || prompt;
          }
        } else {
          const sp = arg.split(/\s+/);
          imgPath = sp[0];
          prompt = sp.slice(1).join(' ').trim() || prompt;
        }
        if (!fs.existsSync(imgPath)) {
          this.entries.push({ kind: 'error', text: `Image not found: ${imgPath}` });
          break;
        }
        const abs = path.resolve(imgPath);
        this.attachedImages.push({ path: abs, name: path.basename(abs) });
        this.inputText = prompt;
        await this.submitPrompt();
        return;
      }
      case '/models':
        await this.openModelsModal(arg);
        return;
      case '/providers':
        await this.openProvidersModal(arg);
        return;
      case '/plugin': {
        const subParts = arg.split(/\s+/);
        const subCmd = (subParts[0] || '').toLowerCase();
        const urlArg = subParts.slice(1).join(' ').trim();
        if (subCmd === 'install' && urlArg) {
          this.statusText = 'Installing plugin...';
          this.scheduleRender();
          try {
            const res = await this.client.installPlugin(urlArg);
            const p = res.plugin;
            const skCount = p.skills?.length ?? 0;
            const mcpCount = p.mcp_servers?.length ?? 0;
            const counts = `${skCount} skill(s), ${mcpCount} tool(s)/MCP(s) added`;
            this.entries.push({
              kind: 'system',
              text: `Installed plugin ${p.name} (${p.format}) · ${counts}${skCount ? ` · skills: ${p.skills.join(', ')}` : ''}`,
            });
            this.statusText = `Installed ${p.name} (${counts})`;
          } catch (err) {
            this.entries.push({ kind: 'error', text: `Plugin install failed: ${String(err)}` });
            this.statusText = 'Plugin install failed';
          }
          break;
        }
        await this.openExtensionsModal('plugins');
        return;
      }
      case '/cancel':
        await this.cancelActiveRun();
        return;
      case '/undo': {
        const turns = this.getUserTurnEntries();
        if (turns.length === 0) {
          this.entries.push({ kind: 'system', text: 'Nothing to undo in this session.' });
          break;
        }
        await this.revertToTurn(turns.length - 1);
        return;
      }
      case '/revert': {
        const turns = this.getUserTurnEntries();
        if (turns.length === 0) {
          this.entries.push({ kind: 'system', text: 'No user turns to revert in this session.' });
          break;
        }
        if (!arg) {
          this.openRevertModal();
          return;
        }
        if (arg.toLowerCase() === 'last') {
          await this.revertToTurn(turns.length - 1);
          return;
        }
        const parsed = Number(arg);
        if (!Number.isInteger(parsed) || parsed < 1 || parsed > turns.length) {
          this.entries.push({ kind: 'error', text: `Usage: /revert [1..${turns.length} | last]` });
          break;
        }
        await this.revertToTurn(parsed - 1);
        return;
      }
      case '/pin': {
        const pinned = arg.toLowerCase() !== 'off' && arg.toLowerCase() !== 'false';
        try {
          await this.client.pinSession(this.sessionId, pinned);
          this.entries.push({ kind: 'system', text: `Session ${pinned ? 'pinned' : 'unpinned'}.` });
        } catch (err) {
          this.entries.push({ kind: 'error', text: String(err) });
        }
        return;
      }
      case '/archive': {
        const archived = arg.toLowerCase() !== 'off' && arg.toLowerCase() !== 'false';
        try {
          await this.client.archiveSession(this.sessionId, archived);
          this.entries.push({ kind: 'system', text: `Session ${archived ? 'archived' : 'unarchived'}.` });
        } catch (err) {
          this.entries.push({ kind: 'error', text: String(err) });
        }
        return;
      }
      case '/thinking':
        if (!arg) await this.cycleThinking();
        else if (THINK_DEPTHS.includes(arg as (typeof THINK_DEPTHS)[number])) {
          const d = arg as (typeof THINK_DEPTHS)[number];
          const r = await this.client.setThinkingDepth(this.sessionId, d).catch(() => null);
          const applied = (r?.thinking_depth || d) as (typeof THINK_DEPTHS)[number];
          this.thinkingDepth = applied;
          this.entries.push({ kind: 'system', text: `Thinking depth -> ${applied}` });
        } else {
          this.entries.push({ kind: 'error', text: `Usage: /thinking ${this.supportedEfforts.join('|')}` });
        }
        break;
      case '/permission':
        if (!arg) await this.cyclePermission();
        else {
          try {
            const res = await this.client.setPermission(this.sessionId, arg);
            this.permissionMode = res.permission.mode;
            this.entries.push({ kind: 'system', text: `Permission -> ${MODE_LABELS[this.permissionMode] ?? this.permissionMode}` });
          } catch (err) {
            this.entries.push({ kind: 'error', text: String(err) });
          }
        }
        break;
      case '/search':
        if (!arg) {
          this.entries.push({ kind: 'system', text: 'Usage: /search <query>' });
        } else {
          try {
            const res = await this.client.searchSessions(arg);
            if (res.hits.length === 0) {
              this.entries.push({ kind: 'system', text: `No matches for "${arg}".` });
            } else {
              const summary = res.hits.map((h) => `• ${h.session_id} (${h.role}): ${h.snippet}`).join('\n');
              this.entries.push({ kind: 'system', text: `Search "${arg}":\n${summary}` });
            }
          } catch (err) {
            this.entries.push({ kind: 'error', text: String(err) });
          }
        }
        break;
      default:
        try {
          const res = await this.client.runSlashCommand(line.trim(), this.sessionId);
          if (res.new_session_id) {
            this.sessionId = res.new_session_id;
          }
          if (res.output) {
            this.entries.push({ kind: 'system', text: res.output });
          }
          if (res.run_prompt) {
            if (res.run_prompt.trim().startsWith('/')) {
              await this.handleSlash(res.run_prompt.trim());
            } else {
              this.inputText = res.run_prompt;
              void this.submitPrompt();
            }
          }
        } catch (err) {
          this.entries.push({ kind: 'error', text: String(err) });
        }
    }
    this.scheduleRender();
  }

  private ensureWorkingBlock(): ChatEntry {
    const last = this.entries[this.entries.length - 1];
    if (last && last.kind === 'working') return last;
    const block: ChatEntry = {
      kind: 'working',
      text: 'Working',
      expanded: false,
      latestAction: 'Thinking...',
      steps: [],
    };
    this.entries.push(block);
    return block;
  }

  private toggleLastWorking(): void {
    for (let i = this.entries.length - 1; i >= 0; i--) {
      if (this.entries[i].kind === 'working') {
        this.entries[i].expanded = !this.entries[i].expanded;
        this.scheduleRender();
        return;
      }
    }
  }

  private applyEvent(ev: HarnessStreamEvent): void {
    const d = ev.data ?? {};
    switch (ev.type) {
      case 'run.start':
        this.activeRunId = ev.run_id;
        this.recapSentForTurn = false;
        startPreventSleep();
        this.resetIdleRecapTimer();
        this.startSpinner();
        return;
      case 'session.title':
        if (typeof d.title === 'string' && d.title) this.sessionTitle = d.title;
        return;
      case 'context.injection': {
        const src = String(d.source ?? 'context');
        let extra = '';
        if (src === 'mirage') extra = ` (${d.cache_hit ? 'cached' : 'fresh'})`;
        else if (src === 'agent-instructions' && Array.isArray(d.files)) extra = ` (${d.files.join(', ')})`;
        else if (src === 'time-context' && d.time_zone) extra = ` (${String(d.time_zone)})`;
        const label = `${src}${extra}`;
        this.injections.push(label);
        if (this.injections.length > 8) this.injections.shift();
        const block = this.ensureWorkingBlock();
        block.latestAction = `Loaded ${src}`;
        this.agentState = `Loading ${src}...`;
        block.steps!.push({ kind: 'injection', text: `Context injection: ${label}` });
        return;
      }
      case 'thinking.delta': {
        if (!this.firstDeltaSeen && this.streamStartedAt > 0) {
          this.firstDeltaSeen = true;
          this.lastTtftMs = Math.round(performance.now() - this.streamStartedAt);
        }
        this.agentState = 'Thinking...';
        const delta = String(d.delta ?? '');
        const block = this.ensureWorkingBlock();
        const lastStep = block.steps![block.steps!.length - 1];
        if (lastStep && lastStep.kind === 'thinking') {
          lastStep.text += delta;
        } else {
          block.steps!.push({ kind: 'thinking', text: delta });
        }
        const { title, body } = reasoningSummary(lastStep && lastStep.kind === 'thinking' ? lastStep.text : delta);
        const firstLine = (title ?? body.replace(/\s+/g, ' ').trim()).slice(0, 48);
        if (firstLine) block.latestAction = firstLine;
        return;
      }
      case 'token.delta': {
        if (!this.firstDeltaSeen && this.streamStartedAt > 0) {
          this.firstDeltaSeen = true;
          this.lastTtftMs = Math.round(performance.now() - this.streamStartedAt);
        }
        this.agentState = 'Responding...';
        const last = this.entries[this.entries.length - 1];
        if (last && last.kind === 'assistant') last.text += String(d.delta ?? '');
        else this.entries.push({ kind: 'assistant', text: String(d.delta ?? '') });
        return;
      }
      case 'tool.call': {
        const name = String(d.name ?? 'tool');
        const args = (d.args ?? {}) as Record<string, unknown>;
        const target = String(args.path ?? args.file_path ?? args.command ?? args.url ?? args.pattern ?? args.query ?? '').replace(/\s+/g, ' ').slice(0, 68);
        const desc = target ? `${name}(${target})` : describeToolAction(name, args);
        this.agentState = desc;
        const block = this.ensureWorkingBlock();
        block.latestAction = desc;
        block.steps!.push({ kind: 'tool', text: desc });
        return;
      }
      case 'tool.result': {
        const name = String(d.name ?? 'tool');
        const spill = d.spill_ref ? ' (spilled)' : '';
        const block = this.ensureWorkingBlock();
        const rawOut = String(d.ok ? (d.content ?? '') : (d.error ?? 'error')).trim();
        const outLines = rawOut ? rawOut.split(/\r?\n/).filter((l) => l.trim().length > 0) : [];
        const maxPrev = this.verboseMode ? 30 : 3;
        const shown = outLines.slice(0, maxPrev);
        const label = shown.length > 0
          ? shown.map((l, idx) => (idx === 0 ? `  ⎿  ${l.slice(0, 120)}` : `     ${l.slice(0, 120)}`)).join('\n')
            + (outLines.length > maxPrev ? `\n     … +${outLines.length - maxPrev} lines (ctrl+o to expand)` : '')
          : `  ⎿  ${d.ok ? 'Done' : 'Failed'}: ${name.replace(/_/g, ' ')}${spill}`;
        block.latestAction = shown[0] ? `⎿ ${shown[0].slice(0, 48)}` : `${d.ok ? 'Done' : 'Failed'}: ${name}`;
        block.steps!.push({ kind: 'tool', text: label });
        return;
      }
      case 'todo.updated':
        if (Array.isArray(d.todos)) {
          this.todos = d.todos as TodoItem[];
        }
        return;
      case 'ui.present': {
        if (d.component === 'FlowGraph') {
          const title = String(d.title ?? 'FlowGraph');
          const nodes = Array.isArray(d.nodes) ? (d.nodes as Array<Record<string, unknown>>) : [];
          const edges = Array.isArray(d.edges) ? (d.edges as Array<Record<string, unknown>>) : [];
          const lines = [`FlowGraph: ${title}`];
          nodes.forEach((n, i) => {
            const mark = n.status === 'done' ? '[x]' : n.status === 'active' ? '[~]' : '[ ]';
            const sub = n.subtitle ? ` (${String(n.subtitle)})` : '';
            lines.push(`  ${mark} ${String(n.label ?? n.id ?? '')}${sub}`);
            if (i < nodes.length - 1) lines.push('   ↓');
          });
          if (edges.length > 0) {
            lines.push(`  edges: ${edges.slice(0, 6).map((e) => `${String(e.from)}->${String(e.to)}`).join(', ')}`);
          }
          this.entries.push({ kind: 'system', text: lines.join('\n') });
        }
        return;
      }
      case 'ui.question': {
        const qid = String(d.question_id ?? '').trim();
        const rawQs = Array.isArray(d.questions) ? (d.questions as Array<Record<string, unknown>>) : [];
        const first = rawQs[0];
        const q = String(first?.question ?? d.question ?? '').trim();
        const header = String(first?.header ?? d.header ?? 'Question').trim();
        const rawOpts = Array.isArray(first?.options) ? first.options : (Array.isArray(d.options) ? d.options : []);
        const opts = rawOpts.map((o) =>
          o && typeof o === 'object' ? String((o as Record<string, unknown>).label ?? '').trim() : String(o).trim(),
        ).filter(Boolean);
        if (q) {
          if (qid) {
            this.pendingQuestion = { questionId: qid, question: q, options: opts };
          }
          const lines = [`? [${header}] ${q}`];
          rawOpts.forEach((o, i) => {
            if (o && typeof o === 'object') {
              const lbl = String((o as Record<string, unknown>).label ?? '').trim();
              const desc = String((o as Record<string, unknown>).description ?? '').trim();
              lines.push(`  ${i + 1}. ${lbl}${desc ? ` — ${desc}` : ''}`);
            } else {
              lines.push(`  ${i + 1}. ${String(o)}`);
            }
          });
          lines.push('  (Use ↑/↓ + Enter, type number, type custom Other answer, or /skip)');
          this.entries.push({ kind: 'system', text: lines.join('\n') });
          this.statusText = 'Waiting for answer (↑/↓ + Enter, type reply, or /skip)';
        }
        return;
      }
      case 'ui.question.settled':
        this.pendingQuestion = null;
        return;
      case 'permission.mode':
        if (typeof d.mode === 'string') this.permissionMode = d.mode;
        return;
      case 'error':
        this.stopSpinner();
        this.pendingQuestion = null;
        this.entries.push({ kind: 'error', text: String(d.error ?? 'error') });
        return;
      case 'run.end': {
        this.stopSpinner();
        stopPreventSleep();
        this.queuedPrompts = [];
        this.pendingQuestion = null;
        const elapsedMs = this.streamStartedAt > 0 ? performance.now() - this.streamStartedAt : 1000;
        if (elapsedMs >= 10_000) {
          sendTerminalNotification(`Finished in ${Math.round(elapsedMs / 1000)}s`, 'ZeroHarness');
        }
        if (this.entries.length > 0) {
          this.entries.push({ kind: 'system', text: formatDoneStamp(elapsedMs) });
        }
        const usage = (d.usage ?? {}) as Record<string, number>;
        const outTok = Number(usage.output_tokens ?? 0);
        const inTok = Number(usage.input_tokens ?? 0);
        const cachedTok = Number(usage.cached_tokens ?? 0);
        const totalTok = Number(usage.total_tokens ?? 0);
        this.totalTokens += totalTok;
        this.cachedTokens += cachedTok;
        if (inTok > 0) this.contextTokens = inTok;
        const elapsedSec = Math.max(0.05, (performance.now() - this.streamStartedAt) / 1000);
        if (outTok > 0) {
          this.lastTokPerSec = Math.round((outTok / elapsedSec) * 10) / 10;
        }
        return;
      }
    }
  }

  private handleInput(ev: InputEvent): void {
    if (ev.kind === 'mouse') {
      if (ev.action === 'move') {
        if (this.hoverCol !== ev.col || this.hoverRow !== ev.row) {
          this.hoverCol = ev.col;
          this.hoverRow = ev.row;
          this.scheduleRender();
        }
        return;
      }
      if (ev.button === 'wheel_up') {
        if (this.modal) {
          this.modalScroll = Math.max(0, this.modalScroll - 2);
          this.modalIdx = Math.max(0, this.modalIdx - 2);
        } else {
          this.scrollOffset += 3;
        }
        this.scheduleRender();
        return;
      }
      if (ev.button === 'wheel_down') {
        if (this.modal) {
          const maxLen = Math.max(0, this.getModalItems().length - 1);
          this.modalIdx = Math.min(maxLen, this.modalIdx + 2);
          this.modalScroll = Math.min(Math.max(0, this.getModalItems().length - 10), this.modalScroll + 2);
        } else {
          this.scrollOffset = Math.max(0, this.scrollOffset - 3);
        }
        this.scheduleRender();
        return;
      }
      if (ev.button === 'left' && ev.action === 'press') {
        for (const hb of this.hitboxes) {
          if (ev.row === hb.row && ev.col >= hb.colStart && ev.col <= hb.colEnd) {
            hb.onClick();
            return;
          }
        }
        if (this.modal && (ev.row < this.composerTopRow || ev.row > this.composerBottomRow)) {
          this.modal = null;
          this.scheduleRender();
        }
      }
      return;
    }

    // Global shortcuts
    if (ev.ctrl && ev.name === 'c') {
      if (this.streaming) void this.cancelActiveRun();
      else this.quit();
      return;
    }
    if (ev.name === 'escape') {
      if (this.modal) {
        this.modal = null;
        this.scheduleRender();
      } else if (this.streaming) {
        void this.cancelActiveRun();
      }
      return;
    }
    if ((ev.ctrl && ev.name === 'p') || ev.name === 'f1') {
      this.modal = this.modal === 'palette' ? null : 'palette';
      this.modalIdx = 0;
      this.scheduleRender();
      return;
    }
    if (ev.ctrl && ev.name === 's') {
      void this.openSessionsModal();
      return;
    }
    if (ev.ctrl && ev.name === 'm') {
      void this.cyclePermission();
      return;
    }
    if (ev.ctrl && ev.name === 't') {
      void this.cycleThinking();
      return;
    }
    if (ev.ctrl && ev.name === 'o') {
      this.toggleLastWorking();
      return;
    }
    if (ev.ctrl && ev.name === 'g') {
      this.modal = this.modal === 'settings' ? null : 'settings';
      this.modalIdx = 0;
      this.modalScroll = 0;
      this.scheduleRender();
      return;
    }
    if (ev.ctrl && (ev.name === 'v' || ev.name === 'y')) {
      void this.attachFromClipboard();
      return;
    }
    if (ev.ctrl && ev.name === 'f') {
      this.openMediaExplorer();
      return;
    }
    if (ev.ctrl && ev.name === 'l') {
      this.entries = [];
      this.scrollOffset = 0;
      this.scheduleRender();
      return;
    }
    if (ev.ctrl && ev.name === 'n') {
      this.startNewSession();
      return;
    }

    // Provider config inline form input handling
    if (this.modal === 'provider_config' && this.cfgProvider) {
      if (ev.name === 'tab' || ev.name === 'up' || ev.name === 'down') {
        this.cfgField = this.cfgField === 'model' ? 'key' : 'model';
        this.scheduleRender();
        return;
      }
      if (ev.name === 'enter') {
        void this.saveProviderConfig();
        return;
      }
      if (ev.name === 'backspace') {
        if (this.cfgField === 'model') this.cfgModel = this.cfgModel.slice(0, -1);
        else this.cfgApiKey = this.cfgApiKey.slice(0, -1);
        this.scheduleRender();
        return;
      }
      if (ev.char && !ev.ctrl && !ev.meta) {
        if (this.cfgField === 'model') this.cfgModel += ev.char;
        else this.cfgApiKey += ev.char;
        this.scheduleRender();
        return;
      }
      return;
    }

    // Modal navigation (with scrollable viewport)
    if (this.modal) {
      const items = this.getModalItems();
      const pageSize = 12;
      if (ev.name === 'up') {
        this.modalIdx = Math.max(0, this.modalIdx - 1);
        if (this.modalIdx < this.modalScroll) this.modalScroll = this.modalIdx;
        this.scheduleRender();
      } else if (ev.name === 'down') {
        this.modalIdx = Math.min(Math.max(0, items.length - 1), this.modalIdx + 1);
        if (this.modalIdx >= this.modalScroll + pageSize) this.modalScroll = this.modalIdx - pageSize + 1;
        this.scheduleRender();
      } else if (ev.name === 'pageup') {
        this.modalIdx = Math.max(0, this.modalIdx - pageSize);
        this.modalScroll = Math.max(0, this.modalScroll - pageSize);
        this.scheduleRender();
      } else if (ev.name === 'pagedown') {
        this.modalIdx = Math.min(Math.max(0, items.length - 1), this.modalIdx + pageSize);
        this.modalScroll = Math.min(Math.max(0, items.length - pageSize), this.modalScroll + pageSize);
        this.scheduleRender();
      } else if (ev.name === 'enter' && items[this.modalIdx]) {
        items[this.modalIdx].action();
      }
      return;
    }

    // Transcript scrolling
    if (ev.name === 'pageup') {
      this.scrollOffset += 10;
      this.scheduleRender();
      return;
    }
    if (ev.name === 'pagedown') {
      this.scrollOffset = Math.max(0, this.scrollOffset - 10);
      this.scheduleRender();
      return;
    }

    // Anchored slash-command popup navigation (when typing `/` in composer)
    const slashMatches = this.getSlashMatches();
    if (slashMatches.length > 0) {
      const pageSize = 10;
      if (ev.name === 'up') {
        this.slashIdx = Math.max(0, this.slashIdx - 1);
        if (this.slashIdx < this.slashScroll) this.slashScroll = this.slashIdx;
        this.scheduleRender();
        return;
      }
      if (ev.name === 'down') {
        this.slashIdx = Math.min(slashMatches.length - 1, this.slashIdx + 1);
        if (this.slashIdx >= this.slashScroll + pageSize) this.slashScroll = this.slashIdx - pageSize + 1;
        this.scheduleRender();
        return;
      }
      if (ev.name === 'tab') {
        const sel = slashMatches[Math.min(this.slashIdx, slashMatches.length - 1)];
        this.inputText = sel.cmd + ' ';
        this.cursor = this.inputText.length;
        this.slashIdx = 0;
        this.slashScroll = 0;
        this.scheduleRender();
        return;
      }
      if (ev.name === 'enter' && !ev.shift) {
        const sel = slashMatches[Math.min(this.slashIdx, slashMatches.length - 1)];
        this.runSlashSelection(sel.cmd);
        return;
      }
      if (ev.name === 'escape') {
        this.inputText = '';
        this.cursor = 0;
        this.slashIdx = 0;
        this.slashScroll = 0;
        this.scheduleRender();
        return;
      }
    }

    // Global TUI shortcuts: Ctrl+O verbose toggle, Shift+Tab mode cycle, Esc stop stream
    if (ev.ctrl && ev.name === 'o') {
      this.verboseMode = !this.verboseMode;
      for (const e of this.entries) {
        if (e.kind === 'working') e.expanded = this.verboseMode;
      }
      this.statusText = `Verbose transcript: ${this.verboseMode ? 'ON' : 'OFF'}`;
      this.scheduleRender();
      return;
    }
    if (ev.shift && ev.name === 'tab') {
      const next = MODES[(MODES.indexOf(this.permissionMode as (typeof MODES)[number]) + 1) % MODES.length];
      void this.setPermission(next);
      return;
    }
    if (ev.name === 'escape' && this.streaming && !this.inputText.startsWith('/')) {
      void this.cancelActiveRun();
      return;
    }

    // Interactive arrow-key selection when a multi-choice question is active
    if (this.pendingQuestion && this.pendingQuestion.options.length > 0 && !this.inputText) {
      if (ev.name === 'up') {
        this.questionIdx = Math.max(0, this.questionIdx - 1);
        this.scheduleRender();
        return;
      }
      if (ev.name === 'down') {
        this.questionIdx = Math.min(this.pendingQuestion.options.length - 1, this.questionIdx + 1);
        this.scheduleRender();
        return;
      }
      if (ev.name === 'enter' && !ev.shift) {
        this.inputText = String(this.questionIdx + 1);
        this.questionIdx = 0;
        void this.submitPrompt();
        return;
      }
      if (ev.name === 'escape') {
        this.inputText = '/skip';
        this.questionIdx = 0;
        void this.submitPrompt();
        return;
      }
    }

    // Double-Esc on empty composer opens Rewind / Revert checkpoint picker
    if (ev.name === 'escape' && !this.streaming && !this.inputText) {
      const now = Date.now();
      if (now - this.lastEscAt < 600) {
        this.lastEscAt = 0;
        void this.handleSlash('/revert');
        return;
      }
      this.lastEscAt = now;
      this.statusText = 'Press Esc again to rewind turn';
      this.scheduleRender();
      return;
    }

    // Composer editing
    if (ev.name === 'enter' && !ev.shift) {
      void this.submitPrompt();
      return;
    }
    if ((ev.name === 'enter' && ev.shift) || (ev.ctrl && ev.name === 'j')) {
      this.inputText = this.inputText.slice(0, this.cursor) + '\n' + this.inputText.slice(this.cursor);
      this.cursor += 1;
      this.scheduleRender();
      return;
    }
    if (ev.name === 'tab' && !this.inputText && this.promptSuggestion) {
      this.inputText = this.promptSuggestion;
      this.cursor = this.inputText.length;
      this.promptSuggestion = '';
      this.scheduleRender();
      return;
    }
    if (ev.name === 'tab' && this.inputText.startsWith('/')) {
      const match = SLASH_COMMANDS.find((s) => s.cmd.startsWith(this.inputText));
      if (match) {
        this.inputText = match.cmd + ' ';
        this.cursor = this.inputText.length;
        this.scheduleRender();
      }
      return;
    }
    if (ev.name === 'backspace') {
      if (this.cursor > 0) {
        this.inputText = this.inputText.slice(0, this.cursor - 1) + this.inputText.slice(this.cursor);
        this.cursor -= 1;
        this.scheduleRender();
      }
      return;
    }
    if (ev.name === 'delete') {
      if (this.cursor < this.inputText.length) {
        this.inputText = this.inputText.slice(0, this.cursor) + this.inputText.slice(this.cursor + 1);
        this.scheduleRender();
      }
      return;
    }
    if (ev.name === 'left') {
      this.cursor = Math.max(0, this.cursor - 1);
      this.scheduleRender();
      return;
    }
    if (ev.name === 'right') {
      this.cursor = Math.min(this.inputText.length, this.cursor + 1);
      this.scheduleRender();
      return;
    }
    if (ev.name === 'home' || (ev.ctrl && ev.name === 'a')) {
      this.cursor = 0;
      this.scheduleRender();
      return;
    }
    if (ev.name === 'end' || (ev.ctrl && ev.name === 'e')) {
      this.cursor = this.inputText.length;
      this.scheduleRender();
      return;
    }
    if (ev.ctrl && ev.name === 'u') {
      this.inputText = '';
      this.cursor = 0;
      this.scheduleRender();
      return;
    }
    if (ev.ctrl && ev.name === 'w') {
      const before = this.inputText.slice(0, this.cursor).replace(/\S+\s*$/, '');
      this.inputText = before + this.inputText.slice(this.cursor);
      this.cursor = before.length;
      this.scheduleRender();
      return;
    }
    if (ev.name === 'up' && this.promptHistory.length > 0 && !this.inputText.includes('\n')) {
      if (this.historyIdx === -1) this.historyIdx = this.promptHistory.length - 1;
      else this.historyIdx = Math.max(0, this.historyIdx - 1);
      this.inputText = this.promptHistory[this.historyIdx];
      this.cursor = this.inputText.length;
      this.scheduleRender();
      return;
    }
    if (ev.name === 'down' && this.historyIdx !== -1 && !this.inputText.includes('\n')) {
      if (this.historyIdx < this.promptHistory.length - 1) {
        this.historyIdx += 1;
        this.inputText = this.promptHistory[this.historyIdx];
      } else {
        this.historyIdx = -1;
        this.inputText = '';
      }
      this.cursor = this.inputText.length;
      this.scheduleRender();
      return;
    }
    if (ev.char && !ev.ctrl && !ev.meta) {
      this.inputText = this.inputText.slice(0, this.cursor) + ev.char + this.inputText.slice(this.cursor);
      this.cursor += ev.char.length;
      this.scheduleRender();
    }
  }

  private async toggleMirage(): Promise<void> {
    try {
      const res = await this.client.updateSettings({ mirage_enabled: !this.mirageEnabled });
      this.mirageEnabled = res.mirage_enabled;
      this.statusText = `Mirage: ${this.mirageEnabled ? 'ON (forced)' : 'AUTO (fallback)'}`;
    } catch (err) {
      this.entries.push({ kind: 'error', text: String(err) });
    }
    this.scheduleRender();
  }

  private async toggleTimeContext(): Promise<void> {
    try {
      const res = await this.client.updateSettings({ time_context: !this.timeContextEnabled });
      this.timeContextEnabled = res.time_context;
      this.statusText = `Time context: ${this.timeContextEnabled ? 'ON' : 'OFF'}`;
    } catch (err) {
      this.entries.push({ kind: 'error', text: String(err) });
    }
    this.scheduleRender();
  }

  private async toggleGenui(): Promise<void> {
    try {
      const res = await this.client.updateSettings({ genui_enabled: !this.genuiEnabled });
      this.genuiEnabled = Boolean(res.genui_enabled);
      this.statusText = `Flow Graph UI: ${this.genuiEnabled ? 'ON' : 'OFF'}`;
    } catch (err) {
      this.entries.push({ kind: 'error', text: String(err) });
    }
    this.scheduleRender();
  }

  private async openExtensionsModal(kind: 'plugins' | 'mcps'): Promise<void> {
    try {
      const res = await this.client.extensions();
      this.modalPlugins = res.plugins ?? [];
      this.modalMcps = res.mcps ?? [];
      this.modalIdx = 0;
      this.modalScroll = 0;
      this.modal = kind;
    } catch (err) {
      this.entries.push({ kind: 'error', text: String(err) });
    }
    this.scheduleRender();
  }

  private async togglePluginItem(name: string, enabled: boolean): Promise<void> {
    try {
      await this.client.togglePlugin(name, enabled);
      const res = await this.client.extensions();
      this.modalPlugins = res.plugins ?? [];
      this.modalMcps = res.mcps ?? [];
      this.statusText = `Plugin ${name}: ${enabled ? 'ON' : 'OFF'}`;
    } catch (err) {
      this.entries.push({ kind: 'error', text: String(err) });
    }
    this.scheduleRender();
  }

  private async toggleMcpItem(name: string, enabled: boolean): Promise<void> {
    try {
      await this.client.toggleMcp(name, enabled);
      const res = await this.client.extensions();
      this.modalPlugins = res.plugins ?? [];
      this.modalMcps = res.mcps ?? [];
      this.statusText = `MCP ${name}: ${enabled ? 'ON' : 'OFF'}`;
    } catch (err) {
      this.entries.push({ kind: 'error', text: String(err) });
    }
    this.scheduleRender();
  }

  private get pal(): Palette {
    return PALETTES[this.paletteId] ?? PALETTES.opencode;
  }

  private getModalItems(): Array<{ label: string; desc: string; action: () => void }> {
    if (this.modal === 'themes') {
      return PALETTE_IDS.map((id) => {
        const p = PALETTES[id];
        return {
          label: `${id === this.paletteId ? '* ' : '  '}${p.label}`,
          desc: id,
          action: () => {
            this.paletteId = id;
            this.statusText = `Theme: ${p.label}`;
            this.modal = 'settings';
            this.modalIdx = 0;
            this.scheduleRender();
          },
        };
      });
    }
    if (this.modal === 'plugins') {
      return this.modalPlugins.map((p) => ({
        label: `${p.enabled ? '[ON] ' : '[OFF]'} ${p.name}`,
        desc: `${p.format} · ${p.skills.length} skills · ${p.mcp_servers.length} mcps`,
        action: () => void this.togglePluginItem(p.name, !p.enabled),
      }));
    }
    if (this.modal === 'mcps') {
      return this.modalMcps.map((m) => ({
        label: `${m.enabled ? '[ON] ' : '[OFF]'} ${m.name}`,
        desc: `${m.transport}${m.plugin ? ` · from ${m.plugin}` : ''}`,
        action: () => void this.toggleMcpItem(m.name, !m.enabled),
      }));
    }
    if (this.modal === 'settings') {
      const curTheme = PALETTES[this.paletteId]?.label ?? this.paletteId;
      return [
        {
          label: `Theme`,
          desc: `${curTheme} (click to switch)`,
          action: () => {
            this.modal = 'themes';
            this.modalIdx = Math.max(0, PALETTE_IDS.indexOf(this.paletteId));
            this.modalScroll = 0;
            this.scheduleRender();
          },
        },
        {
          label: `Thinking: ${this.thinkingDisplay}`,
          desc: this.thinkingDisplay === 'show' ? 'Expand thoughts by default' : 'Collapse thoughts to "1 thought"',
          action: () => {
            this.thinkingDisplay = this.thinkingDisplay === 'show' ? 'hide' : 'show';
            this.scheduleRender();
          },
        },
        {
          label: `Sidebar: ${this.sidebarMode}`,
          desc: 'Toggle right metrics panel (off | auto | on)',
          action: () => {
            const order: Array<'off' | 'auto' | 'on'> = ['off', 'auto', 'on'];
            this.sidebarMode = order[(order.indexOf(this.sidebarMode) + 1) % order.length];
            this.scheduleRender();
          },
        },
        {
          label: `Turn Summary: ${this.showTurnSummary ? 'ON' : 'OFF'}`,
          desc: 'Show "Build · model · 8.2s · tok/s" footer under replies',
          action: () => {
            this.showTurnSummary = !this.showTurnSummary;
            this.scheduleRender();
          },
        },
        {
          label: `Mirage: ${this.mirageEnabled ? 'ON' : 'AUTO'}`,
          desc: this.mirageEnabled
            ? 'All images routed through Mirage pipeline'
            : 'Direct if vision model, fallback to Mirage',
          action: () => void this.toggleMirage(),
        },
        {
          label: `Time Context: ${this.timeContextEnabled ? 'ON' : 'OFF'}`,
          desc: 'Inject current time, zone, and elapsed duration',
          action: () => void this.toggleTimeContext(),
        },
        {
          label: `Flow Graph UI: ${this.genuiEnabled ? 'ON' : 'OFF'}`,
          desc: 'Expose present_flow_graph tool & emit ui.present events',
          action: () => void this.toggleGenui(),
        },
        {
          label: `Plugins`,
          desc: `Enable/disable installed plugins (${this.modalPlugins.length})`,
          action: () => void this.openExtensionsModal('plugins'),
        },
        {
          label: `MCPs`,
          desc: `Enable/disable installed MCP servers (${this.modalMcps.length})`,
          action: () => void this.openExtensionsModal('mcps'),
        },
        {
          label: `Permission`,
          desc: `${MODE_LABELS[this.permissionMode] ?? this.permissionMode} (click to choose)`,
          action: () => this.openPermissionsModal(),
        },
        {
          label: `Thinking Depth`,
          desc: `${this.thinkingDepth} (click to choose)`,
          action: () => this.openThinkingModal(),
        },
        {
          label: `Providers`,
          desc: `Browse 225+ built-in providers (active: ${this.providerId || '-'})`,
          action: () => void this.openProvidersModal(),
        },
      ];
    }
    if (this.modal === 'permissions') {
      return MODES.map((m) => ({
        label: `${m === this.permissionMode ? '* ' : '  '}${MODE_LABELS[m]}`,
        desc: MODE_DESCS[m],
        action: () => void this.setPermission(m),
      }));
    }
    if (this.modal === 'thinking') {
      const list = this.supportedEfforts.length ? this.supportedEfforts : [...THINK_DEPTHS];
      return [...list].reverse().map((d) => ({
        label: `${d === this.thinkingDepth ? '* ' : '  '}${THINK_LABELS[d] ?? d}`,
        desc: THINK_DESCS[d] ?? '',
        action: () => void this.setThinking(d),
      }));
    }
    if (this.modal === 'palette') {
      return SLASH_COMMANDS.map((sc) => ({
        label: sc.cmd,
        desc: sc.desc,
        action: () => {
          this.modal = null;
          void this.handleSlash(sc.cmd);
        },
      }));
    }
    if (this.modal === 'sessions') {
      return this.modalSessions.map((s) => ({
        label: s.session_id,
        desc: s.summary || s.agent_id,
        action: () => void this.resumeSession(s.session_id),
      }));
    }
    if (this.modal === 'revert') {
      return this.getUserTurnEntries()
        .slice()
        .reverse()
        .map((t) => ({
          label: `Turn #${t.turnIndex + 1}`,
          desc: t.text.replace(/\s+/g, ' ').slice(0, 44),
          action: () => void this.revertToTurn(t.turnIndex),
        }));
    }
    if (this.modal === 'media') {
      return this.mediaEntries.map((e) => ({
        label: e.name.slice(0, 28),
        desc: e.isDir ? e.sizeText : `image · ${e.sizeText}`,
        action: () => {
          if (e.isDir) {
            this.openMediaExplorer(e.fullPath);
          } else {
            this.attachedImages.push({ path: e.fullPath, name: path.basename(e.fullPath) });
            this.modal = null;
            this.statusText = `Attached ${path.basename(e.fullPath)} (${this.attachedImages.length})`;
            this.scheduleRender();
          }
        },
      }));
    }
    if (this.modal === 'models') {
      return this.modalModels.map((m) => ({
        label: `${m.active ? '* ' : '  '}${m.model_id}`,
        desc: m.context_window > 0 ? `${m.provider_name} · ${Math.round(m.context_window / 1000)}k` : m.provider_name,
        action: () => void this.selectModel(m.model),
      }));
    }
    if (this.modal === 'providers') {
      return this.modalProviders.map((p) => {
        const isCfg = this.modalConfiguredProviders.has(p);
        return {
          label: `${isCfg ? '[ok] ' : '     '}${p}`,
          desc: p === this.providerId ? 'active · click to configure' : isCfg ? 'configured · click to edit' : 'unconfigured · click to add key',
          action: () => void this.openProviderConfig(p),
        };
      });
    }
    return [];
  }

  private render(): void {
    const cols = Math.max(50, process.stdout.columns ?? 100);
    const rows = Math.max(16, process.stdout.rows ?? 30);
    const pal = this.pal;
    const showSidebar = this.sidebarMode === 'on' || (this.sidebarMode === 'auto' && cols >= 118);
    const sideW = showSidebar ? 28 : 0;
    const mainW = cols - (showSidebar ? sideW + 1 : 0);
    const padX = Math.max(1, Math.min(2, Math.floor(mainW / 40)));
    const innerMainW = Math.max(20, mainW - padX * 2);

    this.hitboxes = [];
    const frame: string[] = [];

    // Row 1: OpenCode session tab bar (no x button; clicking + opens a new tab)
    if (this.openTabs.length === 0) {
      this.openTabs.push({ id: this.sessionId, title: this.sessionTitle || 'New session' });
    }
    const activeTab = this.openTabs.find((t) => t.id === this.sessionId);
    if (activeTab && this.sessionTitle) activeTab.title = this.sessionTitle;

    let topLeft = ' '.repeat(padX);
    let tabCol = 1 + padX;
    for (const tab of this.openTabs) {
      const label = clipAnsi(tab.title || 'New session', 20);
      const isActive = tab.id === this.sessionId;
      const part = `  ${label}  `;
      const partW = visibleLen(part);
      topLeft += isActive ? bgFg(pal.bgTab, pal.text, part) : fg(pal.muted, part);
      this.hitboxes.push({
        row: 1,
        colStart: tabCol,
        colEnd: tabCol + partW - 1,
        onClick: isActive ? () => void this.openSessionsModal() : () => void this.resumeSession(tab.id),
      });
      tabCol += partW;
    }
    const plusStr = ' + ';
    topLeft += fg(pal.muted, plusStr);
    this.hitboxes.push({ row: 1, colStart: tabCol, colEnd: tabCol + plusStr.length, onClick: () => this.startNewSession() });
    const rightBar = this.streaming ? fg(pal.gold, ` ${this.agentState} `) : '';
    const topGap = Math.max(0, cols - visibleLen(topLeft) - visibleLen(rightBar));
    frame.push(bgLine(pal.bgBase, padRight(topLeft + ' '.repeat(topGap) + rightBar, cols)));

    // Composer card height: top pad + input lines + meta row + bottom pad + footer
    const inputLines = this.inputText.split('\n');
    const compBodyRows = Math.max(1, Math.min(4, inputLines.length));
    const composerHeight = compBodyRows + 3; // top pad + input + meta row + bottom pad
    const footerRows = 1;
    const mainRows = Math.max(4, rows - 1 - composerHeight - footerRows);

    // Build OpenCode transcript lines
    const transcriptLines: string[] = [];
    const transcriptClickMap: Array<{ lineIdx: number; onClick: () => void }> = [];
    const contentW = Math.max(16, innerMainW - 4);
    const leftMargin = ' '.repeat(padX);

    const pushUserCard = (text: string) => {
      transcriptLines.push('');
      const promptMark = fgBold(pal.accent, '❯');
      const wrapped = wrapText(text, innerMainW - 4);
      wrapped.forEach((l, idx) => {
        const pfx = idx === 0 ? `${promptMark} ` : '  ';
        transcriptLines.push(`${leftMargin}${pfx}${fgBold(pal.text, l)}`);
      });
    };

    if (this.entries.length === 0 && !this.modal && !this.getSlashMatches().length) {
      const boxW = Math.min(68, Math.max(40, innerMainW - 4));
      const shortM = (this.modelId || 'model').split('/').pop() || 'model';
      const topRule = fg(pal.border, '╭─ ') + fgBold(pal.accent, 'ZeroHarness v0.4.0') + fg(pal.border, ' ' + '─'.repeat(Math.max(2, boxW - 22)) + '╮');
      const botRule = fg(pal.border, '╰' + '─'.repeat(Math.max(2, boxW - 2)) + '╯');
      const rowBox = (inner: string) => {
        const pad = Math.max(0, boxW - 4 - visibleLen(inner));
        return fg(pal.border, '│ ') + inner + ' '.repeat(pad) + fg(pal.border, ' │');
      };
      const heroLines = [
        topRule,
        rowBox(fg(pal.muted, 'Model: ') + fg(pal.text, shortM) + fg(pal.dim, ` (${this.providerId || 'local'})`)),
        rowBox(fg(pal.muted, 'Dir:   ') + fg(pal.text, clipAnsi(shortHomePath(process.cwd(), os.homedir()), Math.max(12, boxW - 14)))),
        rowBox(fg(pal.cyan, '/help') + fg(pal.dim, ' · ') + fg(pal.cyan, '/doctor') + fg(pal.dim, ' · ') + fg(pal.cyan, '/compact') + fg(pal.dim, ' · ') + fg(pal.cyan, '/cost')),
        botRule,
      ];
      const topPad = Math.max(1, Math.floor((mainRows - heroLines.length) / 2));
      for (let i = 0; i < topPad; i++) transcriptLines.push('');
      for (const hl of heroLines) {
        const pad = Math.max(0, Math.floor((mainW - visibleLen(hl)) / 2));
        transcriptLines.push(' '.repeat(pad) + hl);
      }
    }

    for (const entry of this.entries) {
      if (entry.kind === 'user') {
        pushUserCard(entry.text);
        if (entry.ts) {
          transcriptLines.push(`${leftMargin}  ${fg(pal.dim, formatClock(entry.ts))}`);
        }
      } else if (entry.kind === 'assistant') {
        transcriptLines.push('');
        const mdLines = renderMarkdownLines(entry.text, contentW);
        mdLines.forEach((l, idx) => {
          const bullet = idx === 0 ? fg(pal.text, '● ') : '  ';
          transcriptLines.push(`${leftMargin}${bullet}${l}`);
        });
        if (this.showTurnSummary) {
          const shortModel = (entry.modelLabel || this.modelId || 'model').split('/').pop() || 'model';
          const dur = entry.durationMs ? `${(entry.durationMs / 1000).toFixed(1)}s` : `${(this.lastLatencyMs / 1000).toFixed(1)}s`;
          const tps = entry.tokPerSec ?? this.lastTokPerSec;
          const parts = [fg(pal.accent, shortModel)];
          if (dur !== '0.0s') parts.push(fg(pal.muted, dur));
          if (tps > 0) parts.push(fg(pal.muted, `${tps.toFixed(1)} tok/s`));
          if (entry.ts) parts.push(fg(pal.dim, formatClock(entry.ts)));
          transcriptLines.push('');
          transcriptLines.push(`${leftMargin}  ${parts.join(fg(pal.dim, ' · '))}`);
        }
      } else if (entry.kind === 'working') {
        const steps = entry.steps ?? [];
        const thinkCount = steps.filter((s) => s.kind === 'thinking').length;
        const toolCount = steps.filter((s) => s.kind === 'tool').length;
        const injCount = steps.filter((s) => s.kind === 'injection').length;
        const summaryParts: string[] = [];
        if (thinkCount > 0) summaryParts.push(`${thinkCount} thought${thinkCount === 1 ? '' : 's'}`);
        if (toolCount > 0) summaryParts.push(`${toolCount} tool${toolCount === 1 ? '' : 's'}`);
        if (injCount > 0) summaryParts.push(`${injCount} context`);
        const summaryText = summaryParts.join(' · ') || entry.latestAction || `${steps.length} steps`;

        const isOpen = entry.expanded ?? (this.thinkingDisplay === 'show');
        transcriptLines.push('');
        const headerIdx = transcriptLines.length;
        transcriptLines.push(`${leftMargin}  ${fg(pal.muted, `- ${summaryText}`)}`);
        transcriptClickMap.push({
          lineIdx: headerIdx,
          onClick: () => {
            entry.expanded = !isOpen;
            this.scheduleRender();
          },
        });

        if (isOpen && steps.length > 0) {
          const secState = (entry.sectionExpanded ??= {});
          const renderSection = (
            key: WorkingSection,
            header: string,
            headerColor: string,
            lines: string[],
            defaultOpen: boolean,
          ) => {
            if (lines.length === 0) return;
            const secOpen = secState[key] ?? defaultOpen;
            transcriptLines.push('');
            const secIdx = transcriptLines.length;
            transcriptLines.push(`${leftMargin}  ${fg(headerColor, `- ${header}`)}`);
            transcriptClickMap.push({
              lineIdx: secIdx,
              onClick: () => {
                secState[key] = !secOpen;
                this.scheduleRender();
              },
            });
            if (!secOpen) return;
            transcriptLines.push('');
            for (const ln of lines) {
              transcriptLines.push(`${leftMargin}  ${fg(pal.border, '│')}  ${ln}`);
            }
          };

          const injLines: string[] = [];
          for (const st of steps) {
            if (st.kind === 'injection') {
              for (const l of wrapText(st.text, contentW - 4)) injLines.push(fg(pal.accent, l));
            }
          }
          renderSection('injection', `Context · ${injCount}`, pal.accent, injLines, false);

          const durTag = this.lastTtftMs > 0 ? ` · ${this.lastTtftMs}ms` : '';
          let thinkIdx = 0;
          const thinkOpen = secState.thinking ?? (this.thinkingDisplay === 'show');
          for (const st of steps) {
            if (st.kind === 'thinking') {
              thinkIdx += 1;
              const label = `Thought #${thinkIdx}${thinkIdx === 1 ? durTag : ''}`;
              transcriptLines.push('');
              const thIdx = transcriptLines.length;
              transcriptLines.push(`${leftMargin}  ${fg(pal.gold, `- ${label}`)}`);
              transcriptClickMap.push({
                lineIdx: thIdx,
                onClick: () => {
                  secState.thinking = !thinkOpen;
                  this.scheduleRender();
                },
              });
              if (thinkOpen) {
                const { title, body } = reasoningSummary(st.text);
                const content = title ? `${title}\n${body}` : body;
                for (const l of wrapText(content, contentW - 4)) {
                  transcriptLines.push(`${leftMargin}  ${fg(pal.border, '│')}  ${fg(pal.muted, l)}`);
                }
              }
            } else if (st.kind === 'tool') {
              const isResult = st.text.startsWith('  ⎿') || st.text.startsWith('  └');
              if (isResult) {
                for (const rawLine of st.text.split('\n')) {
                  for (const l of wrapText(rawLine, contentW - 4)) {
                    const trimmedL = l.trimStart();
                    const color = l.includes('Failed:') || l.includes('ERROR:') || (trimmedL.startsWith('-') && !trimmedL.startsWith('---'))
                      ? pal.red
                      : trimmedL.startsWith('+') && !trimmedL.startsWith('+++')
                        ? pal.green
                        : trimmedL.startsWith('@@')
                          ? pal.cyan
                          : pal.muted;
                    transcriptLines.push(`${leftMargin}  ${fg(color, l)}`);
                  }
                }
              } else {
                transcriptLines.push('');
                const wrapped = wrapText(st.text, contentW - 4);
                for (let wi = 0; wi < wrapped.length; wi++) {
                  const prefix = wi === 0 ? `${fg(pal.green, '●')} ` : '  ';
                  transcriptLines.push(`${leftMargin}  ${prefix}${wi === 0 ? fgBold(pal.text, wrapped[wi]) : fg(pal.cyan, wrapped[wi])}`);
                }
              }
            }
          }
        }
      } else if (entry.kind === 'error') {
        transcriptLines.push('');
        for (const l of wrapText('Error: ' + entry.text, contentW)) {
          transcriptLines.push(`${leftMargin}  ${fg(pal.red, l)}`);
        }
      } else {
        transcriptLines.push('');
        if (entry.text.startsWith('※ recap:')) {
          const rest = entry.text.slice('※ recap:'.length);
          const wrapped = wrapText(rest.trim(), contentW - 10);
          wrapped.forEach((l, idx) => {
            if (idx === 0) {
              transcriptLines.push(`${leftMargin}  ${fg(pal.accent, '※')} ${fgBold(pal.muted, 'recap:')} ${fgItalic(pal.muted, l)}`);
            } else {
              transcriptLines.push(`${leftMargin}    ${fgItalic(pal.muted, l)}`);
            }
          });
        } else if (entry.text.startsWith('✻ ')) {
          transcriptLines.push(`${leftMargin}  ${fg(pal.muted, entry.text)}`);
        } else {
          for (const l of wrapText(entry.text, contentW)) {
            transcriptLines.push(`${leftMargin}  ${fg(pal.dim, l)}`);
          }
        }
      }
    }

    const maxScroll = Math.max(0, transcriptLines.length - mainRows);
    if (this.scrollOffset > maxScroll) this.scrollOffset = maxScroll;
    const endIdx = transcriptLines.length - this.scrollOffset;
    const startIdx = Math.max(0, endIdx - mainRows);
    const visibleMain = transcriptLines.slice(startIdx, endIdx);
    for (const tc of transcriptClickMap) {
      if (tc.lineIdx >= startIdx && tc.lineIdx < endIdx) {
        const screenRow = 2 + (tc.lineIdx - startIdx);
        this.hitboxes.push({ row: screenRow, colStart: 1, colEnd: mainW, onClick: tc.onClick });
      }
    }

    // Optional toggleable sidebar (off by default to match OpenCode screenshot)
    const sideLines: string[] = [];
    if (showSidebar) {
      const ctxPct = this.contextWindow > 0 ? Math.min(100, (this.contextTokens / this.contextWindow) * 100) : 0;
      const barFill = Math.round((ctxPct / 100) * 10);
      const ctxBar = fg(pal.accent, '█'.repeat(barFill)) + fg(pal.border, '░'.repeat(Math.max(0, 10 - barFill)));
      sideLines.push(` ${fgBold(pal.text, 'Model')}`);
      sideLines.push(` ${fg(pal.dim, 'prov:')} ${fg(pal.muted, clipAnsi(this.providerId || '-', sideW - 7))}`);
      sideLines.push(` ${fg(pal.dim, 'name:')} ${fg(pal.muted, clipAnsi(this.modelId || '-', sideW - 7))}`);
      sideLines.push(` ${fg(pal.dim, 'think:')} ${fg(pal.gold, this.thinkingDepth)}`);
      sideLines.push('');
      sideLines.push(` ${fgBold(pal.text, 'Context')}`);
      sideLines.push(` ${ctxBar} ${fg(pal.muted, `${ctxPct.toFixed(0)}%`)}`);
      sideLines.push(` ${fg(pal.dim, 'tok:')} ${fg(pal.muted, `${this.totalTokens}  cache:${this.cachedTokens}`)}`);
      sideLines.push(` ${fg(pal.dim, 'ttft:')} ${fg(pal.muted, `${this.lastTtftMs}ms  ${this.lastTokPerSec}t/s`)}`);
      sideLines.push(` ${fg(pal.dim, 'mirage:')} ${this.mirageEnabled ? fg(pal.green, 'ON') : fg(pal.muted, 'AUTO')}`);
      sideLines.push('');
      sideLines.push(` ${fgBold(pal.text, `Todo (${this.todos.length})`)}`);
      for (const t of this.todos.slice(0, 4)) {
        const mark = t.status === 'completed' ? fg(pal.green, 'x') : t.status === 'in_progress' ? fg(pal.gold, '~') : ' ';
        sideLines.push(` [${mark}] ${fg(pal.muted, clipAnsi(t.content, sideW - 6))}`);
      }
      sideLines.push('');
      sideLines.push(` ${fgBold(pal.text, 'Context Injections')}`);
      for (const inj of this.injections.slice(-4)) {
        sideLines.push(` ${fg(pal.accent, '-')} ${fg(pal.muted, clipAnsi(inj, sideW - 4))}`);
      }
    }

    for (let r = 0; r < mainRows; r++) {
      const mLine = bgLine(pal.bgBase, padRight(clipAnsi(visibleMain[r] ?? '', mainW), mainW));
      if (showSidebar) {
        const sLine = bgLine(pal.bgBase, padRight(clipAnsi(sideLines[r] ?? '', sideW), sideW));
        frame.push(mLine + fg(pal.border, '│') + sLine);
      } else {
        frame.push(mLine);
      }
    }

    if (this.modal) {
      this.overlayModal(frame, cols, mainRows);
    } else {
      const slashMatches = this.getSlashMatches();
      if (slashMatches.length > 0) {
        const maxVis = Math.max(3, Math.min(10, mainRows - 1));
        if (this.slashIdx >= slashMatches.length) this.slashIdx = slashMatches.length - 1;
        if (this.slashIdx < this.slashScroll) this.slashScroll = this.slashIdx;
        if (this.slashIdx >= this.slashScroll + maxVis) this.slashScroll = this.slashIdx - maxVis + 1;
        const maxScroll = Math.max(0, slashMatches.length - maxVis);
        if (this.slashScroll > maxScroll) this.slashScroll = maxScroll;
        const visible = slashMatches.slice(this.slashScroll, this.slashScroll + maxVis);
        const menuW = innerMainW;
        const startFrameIdx = frame.length - visible.length;
        const thumbPos = maxScroll > 0 ? Math.round((this.slashScroll / maxScroll) * (visible.length - 1)) : -1;

        visible.forEach((item, i) => {
          const absIdx = this.slashScroll + i;
          const isSel = absIdx === this.slashIdx;
          const leftBar = isSel ? fg(pal.cyan, '▍') : ' ';
          const cmdTxt = item.cmd.padEnd(14);
          const descMax = Math.max(8, menuW - 18);
          const descTxt = clipAnsi(item.desc, descMax);
          const rowPlain = padRight(` ${cmdTxt} ${descTxt}`, menuW - 2);
          const rowStyled = isSel
            ? bgLine(pal.bgSel, `${leftBar}${fgBold(pal.text, ` ${cmdTxt}`)} ${fg(pal.text, descTxt)}${' '.repeat(Math.max(0, menuW - 2 - visibleLen(` ${cmdTxt} ${descTxt}`)))}`)
            : bgLine(pal.bgPanel, `${leftBar}${fg(pal.text, ` ${cmdTxt}`)} ${fg(pal.muted, descTxt)}${' '.repeat(Math.max(0, menuW - 2 - visibleLen(` ${cmdTxt} ${descTxt}`)))}`);
          const scrollChar = i === thumbPos ? fg(pal.muted, '▐') : fg(pal.border, '│');
          const rowIdx = startFrameIdx + i;
          if (rowIdx >= 1 && rowIdx < frame.length) {
            frame[rowIdx] = bgLine(pal.bgBase, padRight(`${leftMargin}${rowStyled}${scrollChar}`, cols));
            const screenRow = rowIdx + 1;
            this.hitboxes.push({
              row: screenRow,
              colStart: 1 + padX,
              colEnd: padX + menuW,
              onClick: () => this.runSlashSelection(item.cmd),
            });
          }
          void rowPlain;
        });
      }
    }

    // Live spinner / queued chips / interactive question hint above composer
    if (this.pendingQuestion && this.pendingQuestion.options.length > 0) {
      const qOpt = this.pendingQuestion.options[Math.min(this.questionIdx, this.pendingQuestion.options.length - 1)] ?? '';
      const qLine = `${leftMargin}  ${fg(pal.gold, '❯')} ${fgBold(pal.text, `${this.questionIdx + 1}. ${qOpt}`)} ${fg(pal.dim, '(↑/↓ pick · Enter confirm · Esc skip)')}`;
      if (frame.length > 1) frame[frame.length - 1] = bgLine(pal.bgBase, padRight(clipAnsi(qLine, cols), cols));
    } else if (this.queuedPrompts.length > 0) {
      const qPreview = this.queuedPrompts.map((q) => `[queued] ${q.slice(0, 36)}`).join('  ');
      const qLine = `${leftMargin}  ${fg(pal.gold, qPreview)}`;
      if (frame.length > 1) frame[frame.length - 1] = bgLine(pal.bgBase, padRight(clipAnsi(qLine, cols), cols));
    } else if (this.streaming) {
      const spin = SPINNER_FRAMES[this.spinnerIdx % SPINNER_FRAMES.length];
      const elapsedS = this.streamStartedAt > 0 ? Math.max(0, Math.floor((performance.now() - this.streamStartedAt) / 1000)) : 0;
      const spinLine = `${leftMargin}  ${fg(pal.accent, spin)} ${fg(pal.text, this.agentState || 'Thinking…')} ${fg(pal.dim, `(${elapsedS}s · esc to interrupt)`)}`;
      if (frame.length > 1) frame[frame.length - 1] = bgLine(pal.bgBase, padRight(clipAnsi(spinLine, cols), cols));
    }
    this.composerTopRow = frame.length + 1;
    const compBar = fgBold(pal.accent, '❯');
    const compW = innerMainW;
    frame.push(bgLine(pal.bgBase, padRight(leftMargin + fg(pal.border, '─'.repeat(Math.max(10, compW))), cols)));

    const showLines = inputLines.slice(-compBodyRows);
    for (let i = 0; i < compBodyRows; i++) {
      let content = showLines[i] ?? '';
      if (!this.inputText && i === 0) {
        const hint = this.promptSuggestion
          ? ` ${this.promptSuggestion}  (Tab to accept)`
          : ' Try "/help", "! <cmd>", or ask anything…';
        content = fg(pal.text, '█') + fg(pal.dim, hint);
      } else if (i === showLines.length - 1) {
        content = fg(pal.text, content) + fg(pal.text, '█');
      } else {
        content = fg(pal.text, content);
      }
      const pfx = i === 0 ? `${compBar} ` : '  ';
      const lineBody = padRight(clipAnsi(`${pfx}${content}`, compW), compW);
      frame.push(bgLine(pal.bgBase, padRight(leftMargin + lineBody, cols)));
    }

    frame.push(bgLine(pal.bgBase, padRight(leftMargin + fg(pal.border, '─'.repeat(Math.max(10, compW))), cols)));

    // Clean status row below composer:
    //   ⏵⏵ accept edits on (shift+tab) · nemotron-3.5-super-vl-120b-a12b · ● high      +img  settings
    const metaRow = frame.length + 1;
    const modeBadge = this.permissionMode === 'full-access'
      ? '⚡ full access'
      : this.permissionMode === 'read-only'
        ? '⏸ plan mode'
        : '⏵⏵ accept edits on';
    const shortModel = (this.modelId || 'model').split('/').pop() || 'model';
    const effortIcon = EFFORT_ICONS[this.thinkingDepth] ?? '●';
    const effortLabel = `${effortIcon} ${this.thinkingDepth}`;
    const leftSegs: Array<{ label: string; styled: string; onClick: () => void }> = [
      { label: modeBadge, styled: fg(this.permissionMode === 'full-access' ? pal.gold : pal.accent, modeBadge), onClick: () => this.openPermissionsModal() },
      { label: shortModel, styled: fg(pal.text, shortModel), onClick: () => void this.openModelsModal() },
      { label: effortLabel, styled: fg(pal.gold, effortLabel), onClick: () => this.openThinkingModal() },
    ];
    let metaLeft = '  ';
    let colCursor = padX + 3;
    leftSegs.forEach((seg, idx) => {
      if (idx > 0) {
        metaLeft += fg(pal.dim, ' · ');
        colCursor += 3;
      }
      const segW = visibleLen(seg.label);
      this.hitboxes.push({ row: metaRow, colStart: colCursor, colEnd: colCursor + segW, onClick: seg.onClick });
      metaLeft += seg.styled;
      colCursor += segW;
    });

    const rightControls: Array<{ label: string; color: string; onClick: () => void }> = [];
    if (this.attachedImages.length > 0) {
      rightControls.push({ label: `img:${this.attachedImages.length}`, color: pal.green, onClick: () => { this.attachedImages = []; this.scheduleRender(); } });
    }
    rightControls.push({ label: this.verboseMode ? 'ctrl+o:on' : 'ctrl+o', color: this.verboseMode ? pal.green : pal.dim, onClick: () => { this.verboseMode = !this.verboseMode; this.scheduleRender(); } });
    rightControls.push({ label: '+img', color: pal.muted, onClick: () => this.openMediaExplorer() });
    rightControls.push({ label: 'settings', color: pal.muted, onClick: () => { this.modal = 'settings'; this.modalIdx = 0; this.modalScroll = 0; this.scheduleRender(); } });
    if (this.streaming) {
      rightControls.push({ label: 'esc stop', color: pal.red, onClick: () => void this.cancelActiveRun() });
    }

    const rightPlain = rightControls.map((rc) => rc.label).join('  ');
    const innerPad = Math.max(2, compW - visibleLen(metaLeft) - rightPlain.length - 2);
    let metaRight = '';
    let rCol = colCursor + innerPad;
    rightControls.forEach((rc, idx) => {
      if (idx > 0) {
        metaRight += '  ';
        rCol += 2;
      }
      this.hitboxes.push({ row: metaRow, colStart: rCol, colEnd: rCol + rc.label.length, onClick: rc.onClick });
      metaRight += fg(rc.color, rc.label);
      rCol += rc.label.length;
    });
    const metaBody = padRight(metaLeft + ' '.repeat(innerPad) + metaRight, compW);
    frame.push(bgLine(pal.bgBase, padRight(leftMargin + metaBody, cols)));
    this.composerBottomRow = frame.length;

    // Minimal OpenCode footer: ~/path/to/workspace        5.0K (0%)   ctrl+p commands
    const footerRow = frame.length + 1;
    const cwdShort = shortHomePath(process.cwd(), os.homedir());
    const ctxPct = this.contextWindow > 0 ? Math.round((this.contextTokens / this.contextWindow) * 100) : 0;
    const ctxLabel = `${formatCtxCompact(this.contextTokens)} (${ctxPct}%)`;
    const scrollTag = this.scrollOffset > 0 ? `  ↑${this.scrollOffset}` : '';
    const cmdHint = 'ctrl+p commands';
    const leftFooter = `${leftMargin}${fg(pal.dim, clipAnsi(cwdShort, Math.max(12, cols - 34)))}${fg(pal.gold, scrollTag)}`;
    const rightFooter = `${fg(pal.muted, ctxLabel)}   ${fg(pal.text, cmdHint)}${leftMargin}`;
    const cmdColStart = cols - padX - cmdHint.length;
    this.hitboxes.push({ row: footerRow, colStart: cmdColStart, colEnd: cols, onClick: () => { this.modal = 'palette'; this.modalIdx = 0; this.modalScroll = 0; this.scheduleRender(); } });
    const fGap = Math.max(1, cols - visibleLen(leftFooter) - visibleLen(rightFooter));
    frame.push(bgLine(pal.bgBase, padRight(leftFooter + ' '.repeat(fGap) + rightFooter, cols)));

    this.lastRenderAt = performance.now();
    // Differential line-buffer paint with DEC synchronized output (\x1b[?2026h/l)
    if (this.prevFrame.length === frame.length && this.prevFrameCols === cols) {
      const diffs: string[] = [];
      for (let i = 0; i < frame.length; i++) {
        if (frame[i] !== this.prevFrame[i]) {
          diffs.push(`\x1b[${i + 1};1H\x1b[2K${frame[i]}`);
        }
      }
      if (diffs.length > 0) {
        process.stdout.write('\x1b[?2026h\x1b[?7l' + diffs.join('') + '\x1b[?7h\x1b[?2026l');
      }
    } else {
      process.stdout.write('\x1b[?2026h\x1b[?7l\x1b[H' + frame.map((l) => '\x1b[2K' + l).join('\n') + '\x1b[?7h\x1b[?2026l');
    }
    this.prevFrame = frame;
    this.prevFrameCols = cols;
  }

  private overlayModal(frame: string[], cols: number, mainRows: number): void {
    const items = this.getModalItems();
    const posTag = items.length > 0 ? ` [${this.modalIdx + 1}/${items.length}]` : '';
    const title =
      this.modal === 'provider_config' && this.cfgProvider
        ? `Configure ${this.cfgProvider.name} (${this.cfgProvider.id})`
        : this.modal === 'media'
          ? `Media Explorer · ${path.basename(this.mediaDir) || this.mediaDir}${posTag}`
        : this.modal === 'settings'
          ? `Settings (Ctrl+G)${posTag}`
        : this.modal === 'themes'
          ? `Theme Palette${posTag}`
        : this.modal === 'plugins'
          ? `Plugins (Enter/Click to toggle)${posTag}`
        : this.modal === 'mcps'
          ? `MCP Servers (Enter/Click to toggle)${posTag}`
        : this.modal === 'permissions'
          ? `Permission Mode${posTag}`
        : this.modal === 'thinking'
          ? `Thinking Depth${posTag}`
          : this.modal === 'palette'
            ? `Command Palette (Ctrl+P)${posTag}`
            : this.modal === 'sessions'
              ? `Sessions (Ctrl+S)${posTag}`
              : this.modal === 'revert'
                ? `Revert Turn (Enter to undo & edit)${posTag}`
              : this.modal === 'models'
                ? `Models (configured providers)${posTag}`
              : this.modal === 'providers'
                ? `Providers (${this.modalProvidersTotal} built-in)${posTag}`
                : 'Keyboard Shortcuts & Commands';

    const boxW = Math.min(cols - 6, 70);
    const visibleCount = Math.max(4, Math.min(12, mainRows - 4));
    const maxScroll = Math.max(0, items.length - visibleCount);
    if (this.modalScroll > maxScroll) this.modalScroll = maxScroll;
    const slice = items.slice(this.modalScroll, this.modalScroll + visibleCount);

    const bodyLines: string[] = [];
    if (this.modal === 'provider_config' && this.cfgProvider) {
      const p = this.cfgProvider;
      const keyState = p.has_api_key ? 'SET' : 'missing';
      const masked = this.cfgApiKey ? '*'.repeat(Math.min(24, this.cfgApiKey.length)) : `(leave blank to keep ${keyState})`;
      bodyLines.push(`URL: ${p.base_url || '(custom)'}  [${p.transport}]`);
      bodyLines.push(`Env: ${p.env.join(', ') || '(none)'}  Key: ${keyState}`);
      bodyLines.push('');
      bodyLines.push(`${this.cfgField === 'model' ? '> ' : '  '}Model: ${this.cfgModel || '(enter model id)'}`);
      bodyLines.push(`${this.cfgField === 'key' ? '> ' : '  '}API Key: ${masked}`);
      bodyLines.push('');
      if (p.models.length > 0) {
        bodyLines.push(`Sample models: ${p.models.slice(0, 4).join(', ')}`);
      }
      bodyLines.push('[Tab] switch field   [Enter] Save & Activate   [Esc] Cancel');
    } else if (this.modal === 'help') {
      bodyLines.push('Ctrl+P / F1  Open command palette');
      bodyLines.push('Ctrl+S       Open sessions picker');
      bodyLines.push('Ctrl+M       Open permission picker');
      bodyLines.push('Ctrl+T       Open thinking depth picker');
      bodyLines.push('Ctrl+O       Expand/collapse latest Working block');
      bodyLines.push('Ctrl+N       Start new session');
      bodyLines.push('Ctrl+L       Clear transcript');
      bodyLines.push('Esc / Ctrl+C Close modal or cancel active run');
      bodyLines.push('Mouse wheel  Scroll chat or modal list');
      bodyLines.push('Tab          Autocomplete slash command');
      bodyLines.push('/undo        Revert last turn & edit prompt');
      bodyLines.push('/revert [n]  Pick a user turn to revert to');
    } else if (slice.length === 0) {
      bodyLines.push('(no entries)');
    } else {
      slice.forEach((it) => {
        bodyLines.push(`${it.label.padEnd(20)} ${it.desc}`.slice(0, boxW - 4));
      });
    }

    const boxH = Math.min(mainRows - 2, bodyLines.length + 2);
    const startRow = Math.max(2, Math.floor((mainRows - boxH) / 2) + 1);
    const leftPad = Math.max(1, Math.floor((cols - boxW) / 2));

    const drawAt = (rowIdx: number, line: string) => {
      if (rowIdx >= 1 && rowIdx < frame.length) {
        const prefix = ' '.repeat(leftPad);
        frame[rowIdx] = prefix + line;
      }
    };

    const inner = boxW - 2;
    const tLabel = ` ${title} `;
    drawAt(startRow - 1, c.cyan(`╭─${c.bold(tLabel)}${'─'.repeat(Math.max(0, inner - tLabel.length - 1))}╮`));
    for (let i = 0; i < boxH - 2; i++) {
      const text = padRight(bodyLines[i] ?? '', inner - 2);
      const absIdx = this.modalScroll + i;
      const isSel = this.modal !== 'help' && this.modal !== 'provider_config' && absIdx === this.modalIdx;
      const styled = isSel ? c.bgSel(' ' + text + ' ') : ' ' + text + ' ';
      drawAt(startRow + i, c.cyan('│') + styled + c.cyan('│'));
      if (this.modal === 'provider_config' && i === 3) {
        this.hitboxes.push({ row: startRow + i + 1, colStart: leftPad + 1, colEnd: leftPad + boxW, onClick: () => { this.cfgField = 'model'; this.scheduleRender(); } });
      } else if (this.modal === 'provider_config' && i === 4) {
        this.hitboxes.push({ row: startRow + i + 1, colStart: leftPad + 1, colEnd: leftPad + boxW, onClick: () => { this.cfgField = 'key'; this.scheduleRender(); } });
      } else if (this.modal === 'provider_config' && i === bodyLines.length - 1) {
        this.hitboxes.push({ row: startRow + i + 1, colStart: leftPad + 1, colEnd: leftPad + boxW, onClick: () => void this.saveProviderConfig() });
      } else if (this.modal !== 'help' && this.modal !== 'provider_config' && slice[i]) {
        const target = slice[i];
        this.hitboxes.push({
          row: startRow + i + 1,
          colStart: leftPad + 1,
          colEnd: leftPad + boxW,
          onClick: target.action,
        });
      }
    }
    drawAt(startRow + boxH - 2, c.cyan(`╰${'─'.repeat(inner)}╯`));
  }
}

// Copyright (c) 2026 TrixSec - MIT License
// File: web-app/src/components/FileExplorerPanel.tsx - Right-side File Explorer, Markdown/Code Viewer, and Live Editor.

import katex from 'katex';
import {
  ChevronDown,
  ChevronRight,
  Code2,
  Columns2,
  Copy,
  Eye,
  File,
  FileCode2,
  FileImage,
  FileJson,
  FilePlus2,
  FileText,
  Folder,
  FolderOpen,
  FolderPlus,
  Globe,
  Pencil,
  RefreshCw,
  RotateCcw,
  Save,
  Search,
  WrapText,
  X,
} from 'lucide-react';
import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import type { HarnessApi } from '../api';

const MermaidDiagram = lazy(() =>
  import('./MermaidDiagram').then((m) => ({ default: m.MermaidDiagram })),
);
import {
  detectLanguage,
  formatBytes,
  highlightCodeLines,
  isMarkdownFile,
  parseFrontmatter,
} from '../utils/syntaxHighlight';

interface FileEntry {
  name: string;
  path: string;
  is_dir: boolean;
  size: number;
  ext: string;
  mtime: number;
  hidden: boolean;
  mime_type: string;
}

type ViewMode = 'preview' | 'code' | 'edit' | 'split';

interface OpenFileTab {
  path: string;
  name: string;
  ext: string;
  size: number;
  mimeType: string;
  isBinary: boolean;
  isImage: boolean;
  truncated: boolean;
  dataBase64: string;
  originalContent: string;
  draftContent: string;
  mode: ViewMode;
  loading: boolean;
  saving: boolean;
  externallyModified?: boolean;
  error: string;
}

function isHtmlFile(path: string): boolean {
  const low = (path || '').toLowerCase();
  return low.endsWith('.html') || low.endsWith('.htm');
}

function fileIcon(name: string, isDir: boolean, expanded = false): ReactNode {
  if (isDir) {
    return expanded ? <FolderOpen size={14} className="fe-icon folder open" /> : <Folder size={14} className="fe-icon folder" />;
  }
  const low = name.toLowerCase();
  if (low.endsWith('.md') || low.endsWith('.mdx') || low.endsWith('.markdown')) {
    return <FileText size={14} className="fe-icon md" />;
  }
  if (low.endsWith('.json') || low.endsWith('.jsonc') || low.endsWith('.yaml') || low.endsWith('.yml') || low.endsWith('.toml')) {
    return <FileJson size={14} className="fe-icon json" />;
  }
  if (/\.(png|jpe?g|gif|webp|svg|ico|bmp)$/.test(low)) {
    return <FileImage size={14} className="fe-icon img" />;
  }
  if (/\.(tsx?|jsx?|py|rs|go|c|cpp|h|hpp|java|css|scss|html?|sh|ps1|sql)$/.test(low)) {
    return <FileCode2 size={14} className="fe-icon code" />;
  }
  return <File size={14} className="fe-icon plain" />;
}

function HighlightedName({ name, query }: { name: string; query: string }) {
  const q = query.trim();
  if (!q) return <>{name}</>;
  const idx = name.toLowerCase().indexOf(q.toLowerCase());
  if (idx === -1) return <>{name}</>;
  return (
    <>
      {name.slice(0, idx)}
      <mark className="fe-match">{name.slice(idx, idx + q.length)}</mark>
      {name.slice(idx + q.length)}
    </>
  );
}

function renderKatexHtml(expr: string, displayMode: boolean): string {
  try {
    return katex.renderToString(expr.trim(), { displayMode, throwOnError: false });
  } catch {
    return expr;
  }
}

function MarkdownCodeFence({ lang, code }: { lang: string; code: string }) {
  const [copied, setCopied] = useState(false);
  const normLang = (lang || '').trim().toLowerCase();
  const lines = useMemo(
    () => (normLang === 'mermaid' ? [] : highlightCodeLines(code, lang || 'text')),
    [code, lang, normLang],
  );
  if (normLang === 'mermaid') {
    return (
      <Suspense fallback={<div className="mermaid-loading">Loading diagram…</div>}>
        <MermaidDiagram code={code} />
      </Suspense>
    );
  }
  return (
    <div className="fe-md-codeblock">
      <div className="fe-md-codeblock-head">
        <span>{lang || 'text'}</span>
        <button
          type="button"
          className="fe-mini-btn"
          onClick={() => {
            navigator.clipboard?.writeText(code).catch(() => {});
            setCopied(true);
            window.setTimeout(() => setCopied(false), 1200);
          }}
        >
          {copied ? 'Copied' : 'Copy'}
        </button>
      </div>
      <pre className="fe-code-pre">
        <code>
          {lines.map((toks, idx) => (
            <div key={idx} className="fe-code-line-plain">
              {toks.map((t, ti) =>
                t.type === 'plain' ? (
                  <span key={ti}>{t.text}</span>
                ) : (
                  <span key={ti} className={`tok-${t.type}`}>{t.text}</span>
                ),
              )}
              {toks.length === 1 && toks[0].text === '' ? '\n' : null}
            </div>
          ))}
        </code>
      </pre>
    </div>
  );
}

function MarkdownDocument({
  content,
  currentPath,
  onOpenRelativeFile,
}: {
  content: string;
  currentPath: string;
  onOpenRelativeFile: (relPath: string) => void;
}) {
  const { frontmatter, body } = useMemo(() => parseFrontmatter(content), [content]);

  const resolveRel = (href: string): string => {
    const clean = href.split('#')[0].split('?')[0];
    if (clean.startsWith('/')) return clean.replace(/^\/+/, '');
    const baseParts = currentPath.split('/').slice(0, -1);
    for (const seg of clean.split('/')) {
      if (!seg || seg === '.') continue;
      if (seg === '..') baseParts.pop();
      else baseParts.push(seg);
    }
    return baseParts.join('/');
  };

  const renderInline = (text: string): ReactNode[] => {
    const re = /(`[^`]+`|\$\$[^$]+\$\$|\$[^$\n]+\$|\*\*[^*]+\*\*|~~[^~]+~~|\[[^\]]+\]\([^)]+\)|\*[^*\n]+\*)/g;
    return text.split(re).map((part, i) => {
      if (!part) return null;
      if (part.startsWith('`') && part.endsWith('`') && part.length >= 2) {
        return <code key={i} className="fe-inline-code">{part.slice(1, -1)}</code>;
      }
      if (part.startsWith('$$') && part.endsWith('$$') && part.length > 4) {
        return <span key={i} dangerouslySetInnerHTML={{ __html: renderKatexHtml(part.slice(2, -2), false) }} />;
      }
      if (part.startsWith('$') && part.endsWith('$') && part.length > 2) {
        return <span key={i} dangerouslySetInnerHTML={{ __html: renderKatexHtml(part.slice(1, -1), false) }} />;
      }
      if (part.startsWith('**') && part.endsWith('**') && part.length >= 4) {
        return <strong key={i}>{part.slice(2, -2)}</strong>;
      }
      if (part.startsWith('~~') && part.endsWith('~~') && part.length >= 4) {
        return <del key={i}>{part.slice(2, -2)}</del>;
      }
      const linkM = part.match(/^\[([^\]]+)\]\(([^)]+)\)$/);
      if (linkM) {
        const href = linkM[2].trim();
        if (/^https?:\/\//i.test(href)) {
          return (
            <a key={i} href={href} target="_blank" rel="noreferrer" className="md-link">
              {linkM[1]}
            </a>
          );
        }
        return (
          <button
            key={i}
            type="button"
            className="fe-md-file-link"
            onClick={() => onOpenRelativeFile(resolveRel(href))}
            title={`Open ${resolveRel(href)}`}
          >
            {linkM[1]}
          </button>
        );
      }
      if (part.startsWith('*') && part.endsWith('*') && part.length >= 3) {
        return <em key={i}>{part.slice(1, -1)}</em>;
      }
      return part;
    });
  };

  const blocks = useMemo(() => {
    const lines = body.split('\n');
    const out: ReactNode[] = [];
    let i = 0;

    while (i < lines.length) {
      const line = lines[i];

      // Block math $$ ... $$
      if (line.trim() === '$$') {
        const buf: string[] = [];
        i++;
        while (i < lines.length && lines[i].trim() !== '$$') {
          buf.push(lines[i]);
          i++;
        }
        if (i < lines.length) i++;
        out.push(
          <div
            key={`math-${i}`}
            className="fe-md-math"
            dangerouslySetInnerHTML={{ __html: renderKatexHtml(buf.join('\n'), true) }}
          />,
        );
        continue;
      }

      // Fenced code
      const fence = line.match(/^```([A-Za-z0-9_.+-]*)\s*$/);
      if (fence) {
        const lang = fence[1] || '';
        const buf: string[] = [];
        i++;
        while (i < lines.length && !lines[i].startsWith('```')) {
          buf.push(lines[i]);
          i++;
        }
        if (i < lines.length) i++;
        out.push(<MarkdownCodeFence key={`cf-${i}`} lang={lang} code={buf.join('\n')} />);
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
      const h = line.match(/^(#{1,6})\s+(.*)$/);
      if (h) {
        const lvl = Math.min(4, h[1].length);
        const Tag = `h${lvl}` as 'h1' | 'h2' | 'h3' | 'h4';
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
        out.push(
          <blockquote key={`bq-${i}`} className="md-quote">
            {qLines.map((ql, qi) => <div key={qi}>{renderInline(ql)}</div>)}
          </blockquote>,
        );
        continue;
      }

      // Unordered / task list
      if (/^\s*[-*+]\s+/.test(line)) {
        const items: ReactNode[] = [];
        while (i < lines.length && /^\s*[-*+]\s+/.test(lines[i])) {
          const itemRaw = lines[i].replace(/^\s*[-*+]\s+/, '');
          const taskM = itemRaw.match(/^\[( |x|X)\]\s+(.*)$/);
          if (taskM) {
            const done = taskM[1].toLowerCase() === 'x';
            items.push(
              <li key={i} className="fe-md-task">
                <span className={`fe-task-box${done ? ' done' : ''}`}>{done ? '✓' : ''}</span>
                <span>{renderInline(taskM[2])}</span>
              </li>,
            );
          } else {
            items.push(<li key={i}>{renderInline(itemRaw)}</li>);
          }
          i++;
        }
        out.push(<ul key={`ul-${i}`}>{items}</ul>);
        continue;
      }

      // Ordered list
      if (/^\s*\d+\.\s+/.test(line)) {
        const items: ReactNode[] = [];
        while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
          items.push(<li key={i}>{renderInline(lines[i].replace(/^\s*\d+\.\s+/, ''))}</li>);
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
  }, [body, currentPath]);

  return (
    <div className="fe-md-doc">
      {frontmatter.length > 0 && (
        <div className="fe-frontmatter">
          {frontmatter.map((item, idx) => (
            <span key={`${item.key}-${idx}`} className="fe-fm-pill">
              <span className="fe-fm-k">{item.key}</span>
              <span className="fe-fm-v">{item.value}</span>
            </span>
          ))}
        </div>
      )}
      <div className="fe-md-body">{blocks}</div>
    </div>
  );
}

function CodeViewer({
  content,
  path,
  wrap,
  findQuery,
  activeMatchLine,
}: {
  content: string;
  path: string;
  wrap: boolean;
  findQuery: string;
  activeMatchLine: number | null;
}) {
  const [selectedLine, setSelectedLine] = useState<number | null>(null);
  const lines = useMemo(() => highlightCodeLines(content, path), [content, path]);
  const lineRefs = useRef<Map<number, HTMLDivElement>>(new Map());
  const qLower = findQuery.trim().toLowerCase();

  useEffect(() => {
    if (activeMatchLine === null) return;
    const el = lineRefs.current.get(activeMatchLine);
    el?.scrollIntoView({ block: 'center', behavior: 'smooth' });
  }, [activeMatchLine]);

  return (
    <div className={`fe-code-view${wrap ? ' wrap' : ''}`}>
      <div className="fe-code-table">
        {lines.map((toks, idx) => {
          const ln = idx + 1;
          const rawLine = toks.map((t) => t.text).join('');
          const isMatch = Boolean(qLower && rawLine.toLowerCase().includes(qLower));
          const isActiveMatch = activeMatchLine === ln;
          return (
            <div
              key={ln}
              ref={(el) => {
                if (el) lineRefs.current.set(ln, el);
                else lineRefs.current.delete(ln);
              }}
              className={`fe-code-row${selectedLine === ln ? ' selected' : ''}${isActiveMatch ? ' match-active' : isMatch ? ' match' : ''}`}
            >
              <button
                type="button"
                className="fe-gutter-num"
                onClick={() => setSelectedLine((prev) => (prev === ln ? null : ln))}
                tabIndex={-1}
              >
                {ln}
              </button>
              <div className="fe-code-cell">
                {toks.map((t, ti) =>
                  t.type === 'plain' ? (
                    <span key={ti}>{t.text}</span>
                  ) : (
                    <span key={ti} className={`tok-${t.type}`}>{t.text}</span>
                  ),
                )}
                {rawLine === '' ? ' ' : null}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function LiveCodeEditor({
  value,
  path,
  wrap,
  onChange,
  onSave,
}: {
  value: string;
  path: string;
  wrap: boolean;
  onChange: (next: string) => void;
  onSave: () => void;
}) {
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const preRef = useRef<HTMLPreElement | null>(null);
  const gutterRef = useRef<HTMLDivElement | null>(null);

  const lines = useMemo(() => highlightCodeLines(value, path), [value, path]);

  const syncScroll = () => {
    const ta = textareaRef.current;
    if (!ta) return;
    if (preRef.current) {
      preRef.current.scrollTop = ta.scrollTop;
      preRef.current.scrollLeft = ta.scrollLeft;
    }
    if (gutterRef.current) {
      gutterRef.current.scrollTop = ta.scrollTop;
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
      e.preventDefault();
      onSave();
      return;
    }
    if (e.key === 'Tab') {
      e.preventDefault();
      const ta = e.currentTarget;
      const start = ta.selectionStart;
      const end = ta.selectionEnd;
      if (e.shiftKey) {
        const lineStart = value.lastIndexOf('\n', start - 1) + 1;
        const prefix = value.slice(lineStart, lineStart + 2);
        if (prefix === '  ') {
          const next = value.slice(0, lineStart) + value.slice(lineStart + 2);
          onChange(next);
          window.requestAnimationFrame(() => {
            ta.selectionStart = Math.max(lineStart, start - 2);
            ta.selectionEnd = Math.max(lineStart, end - 2);
          });
        }
      } else {
        const next = value.slice(0, start) + '  ' + value.slice(end);
        onChange(next);
        window.requestAnimationFrame(() => {
          ta.selectionStart = start + 2;
          ta.selectionEnd = start + 2;
        });
      }
    }
  };

  return (
    <div className={`fe-editor-wrap${wrap ? ' wrap' : ''}`}>
      <div ref={gutterRef} className="fe-editor-gutter" aria-hidden="true">
        {lines.map((_, idx) => (
          <div key={idx} className="fe-editor-gnum">{idx + 1}</div>
        ))}
      </div>
      <div className="fe-editor-stage">
        <pre ref={preRef} className="fe-editor-highlight" aria-hidden="true">
          <code>
            {lines.map((toks, idx) => (
              <div key={idx} className="fe-editor-hline">
                {toks.map((t, ti) =>
                  t.type === 'plain' ? (
                    <span key={ti}>{t.text}</span>
                  ) : (
                    <span key={ti} className={`tok-${t.type}`}>{t.text}</span>
                  ),
                )}
                {'\n'}
              </div>
            ))}
          </code>
        </pre>
        <textarea
          ref={textareaRef}
          className="fe-editor-textarea"
          value={value}
          spellCheck={false}
          autoCapitalize="off"
          autoCorrect="off"
          wrap={wrap ? 'soft' : 'off'}
          onChange={(e) => onChange(e.target.value)}
          onScroll={syncScroll}
          onKeyDown={handleKeyDown}
        />
      </div>
    </div>
  );
}

export function FileExplorerPanel({
  visible,
  api,
  workspaceRoot,
  lastFileChange,
  fileToOpen,
  onClose,
  onSwitchToBrowser,
  onToast,
}: {
  visible: boolean;
  api: HarnessApi;
  workspaceRoot: string;
  lastFileChange?: { path: string; ts: number } | null;
  fileToOpen?: { path: string; ts: number } | null;
  onClose: () => void;
  onSwitchToBrowser: () => void;
  onToast: (text: string, kind?: 'ok' | 'err' | 'info') => void;
}) {
  const [panelWidth, setPanelWidth] = useState(560);
  const [activeTab, setActiveTab] = useState<string>('__files__');
  const [openTabs, setOpenTabs] = useState<OpenFileTab[]>([]);

  // File tree state
  const [dirMap, setDirMap] = useState<Record<string, FileEntry[]>>({});
  const [loadingDirs, setLoadingDirs] = useState<Record<string, boolean>>({});
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set());
  const [treeError, setTreeError] = useState('');
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [searchResults, setSearchResults] = useState<FileEntry[] | null>(null);
  const [searchTruncated, setSearchTruncated] = useState(false);

  // Create file / folder bar
  const [createKind, setCreateKind] = useState<'file' | 'dir' | null>(null);
  const [createPath, setCreatePath] = useState('');

  // Viewer toolbar state
  const [wordWrap, setWordWrap] = useState(false);
  const [findOpen, setFindOpen] = useState(false);
  const [findQuery, setFindQuery] = useState('');
  const [findMatchIdx, setFindMatchIdx] = useState(0);
  const [imgFit, setImgFit] = useState(true);

  const searchInputRef = useRef<HTMLInputElement | null>(null);
  const findInputRef = useRef<HTMLInputElement | null>(null);

  const loadDirectory = useCallback(async (relPath: string) => {
    setLoadingDirs((prev) => ({ ...prev, [relPath]: true }));
    setTreeError('');
    try {
      const res = await api.fileTree(relPath);
      setDirMap((prev) => ({ ...prev, [relPath]: res.entries || [] }));
    } catch (err) {
      setTreeError(String(err));
    } finally {
      setLoadingDirs((prev) => ({ ...prev, [relPath]: false }));
    }
  }, [api]);

  // Reset & load root when workspace changes or panel becomes visible
  useEffect(() => {
    if (!visible) return;
    void loadDirectory('');
  }, [visible, workspaceRoot, loadDirectory]);

  // Reset tree cache on workspace change
  const prevWsRef = useRef(workspaceRoot);
  useEffect(() => {
    if (prevWsRef.current !== workspaceRoot) {
      prevWsRef.current = workspaceRoot;
      setDirMap({});
      setExpanded(new Set());
      setOpenTabs([]);
      setActiveTab('__files__');
      setSearchQuery('');
      setSearchResults(null);
      if (visible) void loadDirectory('');
    }
  }, [workspaceRoot, visible, loadDirectory]);

  // Debounced workspace filename search
  useEffect(() => {
    if (!visible) return;
    const q = searchQuery.trim();
    if (!q) {
      setSearchResults(null);
      setSearchTruncated(false);
      return;
    }
    const timer = window.setTimeout(() => {
      api.fileTree('', q)
        .then((res) => {
          setSearchResults(res.entries || []);
          setSearchTruncated(Boolean(res.truncated));
        })
        .catch(() => {});
    }, 180);
    return () => window.clearTimeout(timer);
  }, [api, visible, searchQuery]);

  const toggleDir = useCallback((relPath: string) => {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(relPath)) {
        next.delete(relPath);
      } else {
        next.add(relPath);
        if (!dirMap[relPath]) void loadDirectory(relPath);
      }
      return next;
    });
  }, [dirMap, loadDirectory]);

  const openFile = useCallback(async (relPath: string, opts?: { initialMode?: ViewMode; forceReload?: boolean }) => {
    const raw = (relPath || '').trim().replace(/\\/g, '/');
    const isAbs = /^[a-zA-Z]:\//.test(raw) || raw.startsWith('/');
    const clean = isAbs ? raw : raw.replace(/^\/+/, '');
    if (!clean) return;
    const existing = openTabs.find((t) => t.path === clean);
    if (existing && !opts?.forceReload) {
      setActiveTab(clean);
      if (opts?.initialMode) {
        setOpenTabs((prev) => prev.map((t) => (t.path === clean ? { ...t, mode: opts.initialMode! } : t)));
      }
      return;
    }

    const name = clean.split('/').pop() || clean;
    const dot = name.lastIndexOf('.');
    const ext = dot >= 0 ? name.slice(dot).toLowerCase() : '';
    const defaultMode: ViewMode =
      opts?.initialMode ||
      (isMarkdownFile(clean) || ext === '.svg' ? 'preview' : 'code');

    const placeholder: OpenFileTab = {
      path: clean,
      name,
      ext,
      size: existing?.size ?? 0,
      mimeType: existing?.mimeType ?? '',
      isBinary: false,
      isImage: false,
      truncated: false,
      dataBase64: '',
      originalContent: existing?.originalContent ?? '',
      draftContent: existing?.draftContent ?? '',
      mode: existing?.mode ?? defaultMode,
      loading: true,
      saving: false,
      error: '',
    };

    setOpenTabs((prev) => {
      const idx = prev.findIndex((t) => t.path === clean);
      if (idx >= 0) {
        const copy = [...prev];
        copy[idx] = { ...copy[idx], loading: true, error: '' };
        return copy;
      }
      return [...prev, placeholder];
    });
    setActiveTab(clean);

    try {
      const res = await api.fileRead(clean);
      const nextMode: ViewMode =
        opts?.initialMode ||
        (res.is_image && res.ext !== '.svg'
          ? 'preview'
          : isMarkdownFile(res.path) || res.ext === '.svg'
            ? (existing?.mode || 'preview')
            : (existing?.mode || 'code'));
      setOpenTabs((prev) =>
        prev.map((t) =>
          t.path === clean
            ? {
                ...t,
                name: res.name,
                ext: res.ext,
                size: res.size,
                mimeType: res.mime_type,
                isBinary: res.is_binary,
                isImage: res.is_image,
                truncated: res.truncated,
                dataBase64: res.data_base64,
                originalContent: res.content,
                draftContent: res.content,
                mode: nextMode,
                loading: false,
                externallyModified: false,
                error: '',
              }
            : t,
        ),
      );
    } catch (err) {
      setOpenTabs((prev) =>
        prev.map((t) =>
          t.path === clean ? { ...t, loading: false, error: String(err) } : t,
        ),
      );
    }
  }, [api, openTabs]);

  const saveTab = useCallback(async (tabPath: string) => {
    const tab = openTabs.find((t) => t.path === tabPath);
    if (!tab || tab.saving || tab.isBinary) return;
    setOpenTabs((prev) => prev.map((t) => (t.path === tabPath ? { ...t, saving: true, error: '' } : t)));
    try {
      const res = await api.fileWrite(tab.path, tab.draftContent);
      setOpenTabs((prev) =>
        prev.map((t) =>
          t.path === tabPath
            ? {
                ...t,
                originalContent: t.draftContent,
                size: res.size,
                saving: false,
              }
            : t,
        ),
      );
      onToast(`Saved ${tab.name}`, 'ok');
    } catch (err) {
      setOpenTabs((prev) => prev.map((t) => (t.path === tabPath ? { ...t, saving: false, error: String(err) } : t)));
      onToast(String(err), 'err');
    }
  }, [api, openTabs, onToast]);

  const closeTab = useCallback((tabPath: string) => {
    setOpenTabs((prev) => {
      const idx = prev.findIndex((t) => t.path === tabPath);
      const next = prev.filter((t) => t.path !== tabPath);
      if (activeTab === tabPath) {
        const fallback = next[Math.min(idx, next.length - 1)];
        setActiveTab(fallback ? fallback.path : '__files__');
      }
      return next;
    });
  }, [activeTab]);

  const currentTab = useMemo(
    () => openTabs.find((t) => t.path === activeTab) || null,
    [openTabs, activeTab],
  );

  // Compute in-file find matches
  const matchLines = useMemo(() => {
    if (!currentTab || !findQuery.trim()) return [];
    const q = findQuery.trim().toLowerCase();
    const out: number[] = [];
    currentTab.draftContent.split('\n').forEach((line, i) => {
      if (line.toLowerCase().includes(q)) out.push(i + 1);
    });
    return out;
  }, [currentTab, findQuery]);

  const activeMatchLine = matchLines.length > 0 ? matchLines[findMatchIdx % matchLines.length] : null;

  // Keyboard shortcuts inside panel (Ctrl+F when viewing code)
  useEffect(() => {
    if (!visible || !currentTab) return;
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'f' && currentTab.mode === 'code') {
        e.preventDefault();
        setFindOpen(true);
        window.setTimeout(() => findInputRef.current?.focus(), 0);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [visible, currentTab]);

  // Open a specific file when requested from the Constellation / chat links
  const lastOpenReqTsRef = useRef<number>(0);
  useEffect(() => {
    if (!fileToOpen?.path || fileToOpen.ts === lastOpenReqTsRef.current) return;
    lastOpenReqTsRef.current = fileToOpen.ts;
    void openFile(fileToOpen.path);
  }, [fileToOpen, openFile]);

  // Sync open tabs and tree when the agent writes/edits a workspace file
  useEffect(() => {
    if (!lastFileChange?.path) return;
    const normWs = workspaceRoot.replace(/\\/g, '/').replace(/\/+$/, '');
    let rel = lastFileChange.path.replace(/\\/g, '/');
    if (normWs && rel.toLowerCase().startsWith(normWs.toLowerCase() + '/')) {
      rel = rel.slice(normWs.length + 1);
    }
    rel = rel.replace(/^\/+/, '');
    if (!rel) return;

    const parent = rel.includes('/') ? rel.slice(0, rel.lastIndexOf('/')) : '';
    if (dirMap[parent] !== undefined) {
      void loadDirectory(parent);
    }
    const existing = openTabs.find((t) => t.path.toLowerCase() === rel.toLowerCase());
    if (!existing) return;
    if (existing.draftContent === existing.originalContent) {
      void openFile(existing.path, { forceReload: true });
    } else {
      setOpenTabs((prev) =>
        prev.map((t) => (t.path === existing.path ? { ...t, externallyModified: true } : t)),
      );
    }
  }, [lastFileChange]);

  const startResizeDrag = (e: React.MouseEvent) => {
    e.preventDefault();
    const startX = e.clientX;
    const startW = panelWidth;
    const onMove = (ev: MouseEvent) => {
      const next = Math.max(360, Math.min(1040, startW + (startX - ev.clientX)));
      setPanelWidth(next);
    };
    const onUp = () => {
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
  };

  const handleCreateSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const rel = createPath.trim().replace(/\\/g, '/').replace(/^\/+/, '');
    if (!rel || !createKind) return;
    try {
      const isDir = createKind === 'dir';
      await api.fileCreate(rel, isDir, '');
      const parent = rel.includes('/') ? rel.slice(0, rel.lastIndexOf('/')) : '';
      await loadDirectory(parent);
      if (parent) setExpanded((prev) => new Set(prev).add(parent));
      setCreateKind(null);
      setCreatePath('');
      onToast(`Created ${isDir ? 'folder' : 'file'} ${rel}`, 'ok');
      if (!isDir) {
        void openFile(rel, { initialMode: 'edit', forceReload: true });
      }
    } catch (err) {
      onToast(String(err), 'err');
    }
  };

  const renderTreeLevel = (dirPath: string, depth: number): ReactNode => {
    const items = dirMap[dirPath];
    if (loadingDirs[dirPath] && !items) {
      return (
        <div className="fe-tree-note" style={{ paddingLeft: 14 + depth * 14 }}>
          Loading…
        </div>
      );
    }
    if (!items || items.length === 0) {
      return (
        <div className="fe-tree-note" style={{ paddingLeft: 14 + depth * 14 }}>
          Empty directory
        </div>
      );
    }
    return items.map((entry) => {
      const isExp = expanded.has(entry.path);
      const isCurrent = activeTab === entry.path;
      return (
        <div key={entry.path}>
          <button
            type="button"
            className={`fe-tree-row${entry.hidden ? ' hidden-entry' : ''}${isCurrent ? ' current' : ''}`}
            style={{ paddingLeft: 10 + depth * 14 }}
            onClick={() => {
              if (entry.is_dir) toggleDir(entry.path);
              else void openFile(entry.path);
            }}
            title={entry.path}
          >
            <span className="fe-tree-chev">
              {entry.is_dir ? (isExp ? <ChevronDown size={13} /> : <ChevronRight size={13} />) : null}
            </span>
            {fileIcon(entry.name, entry.is_dir, isExp)}
            <span className="fe-tree-name">{entry.name}</span>
            {!entry.is_dir && <span className="fe-tree-size">{formatBytes(entry.size)}</span>}
          </button>
          {entry.is_dir && isExp && renderTreeLevel(entry.path, depth + 1)}
        </div>
      );
    });
  };

  const wsShort = (workspaceRoot.replace(/\\/g, '/').split('/').filter(Boolean).pop()) || 'workspace';
  const isDirty = Boolean(currentTab && currentTab.draftContent !== currentTab.originalContent);
  const canRenderPreview = Boolean(
    currentTab && (isMarkdownFile(currentTab.path) || isHtmlFile(currentTab.path) || currentTab.isImage),
  );
  const canEdit = Boolean(currentTab && (!currentTab.isBinary || currentTab.ext === '.svg') && !currentTab.truncated);
  const langLabel = currentTab ? detectLanguage(currentTab.path) : '';

  return (
    <aside
      className="browser-panel fe-panel"
      style={{ width: panelWidth, display: visible ? 'flex' : 'none' }}
    >
      <div className="browser-resize-handle" title="Drag to resize panel" onMouseDown={startResizeDrag} />

      {/* Top right-panel tab strip (Files + open file tabs + Browser switch + Close) */}
      <div className="fe-tabbar">
        <div className="fe-tabs-scroll">
          <button
            type="button"
            className={`fe-tab${activeTab === '__files__' ? ' active' : ''}`}
            onClick={() => setActiveTab('__files__')}
            title="Workspace file tree"
          >
            <Folder size={13} />
            <span>Files</span>
          </button>
          {openTabs.map((t) => {
            const dirty = t.draftContent !== t.originalContent;
            return (
              <div
                key={t.path}
                className={`fe-tab${activeTab === t.path ? ' active' : ''}`}
                title={t.path}
              >
                <button
                  type="button"
                  className="fe-tab-main"
                  onClick={() => setActiveTab(t.path)}
                >
                  {fileIcon(t.name, false)}
                  <span className="fe-tab-label">{t.name}</span>
                  {dirty && <span className="fe-dirty-dot" title="Unsaved changes" />}
                </button>
                <button
                  type="button"
                  className="fe-tab-x"
                  aria-label={`Close ${t.name}`}
                  onClick={(e) => {
                    e.stopPropagation();
                    closeTab(t.path);
                  }}
                >
                  <X size={11} />
                </button>
              </div>
            );
          })}
        </div>
        <div className="fe-tabbar-actions">
          <button
            type="button"
            className="icon-btn"
            title="Switch to Live Browser"
            aria-label="Switch to Live Browser"
            onClick={onSwitchToBrowser}
          >
            <Globe size={14} />
          </button>
          <button
            type="button"
            className="icon-btn"
            title="Hide panel"
            aria-label="Hide panel"
            onClick={onClose}
          >
            <X size={14} />
          </button>
        </div>
      </div>

      {/* BODY: Files Tree OR Document Preview / Editor */}
      {activeTab === '__files__' || !currentTab ? (
        <div className="fe-body">
          <div className="fe-toolbar">
            <span className="fe-ws-path" title={workspaceRoot || wsShort}>
              {wsShort}
            </span>
            <div className="fe-tool-group">
              <button
                type="button"
                className="icon-btn"
                title="New file"
                onClick={() => {
                  setCreateKind((prev) => (prev === 'file' ? null : 'file'));
                  setCreatePath('');
                }}
              >
                <FilePlus2 size={14} />
              </button>
              <button
                type="button"
                className="icon-btn"
                title="New folder"
                onClick={() => {
                  setCreateKind((prev) => (prev === 'dir' ? null : 'dir'));
                  setCreatePath('');
                }}
              >
                <FolderPlus size={14} />
              </button>
              <button
                type="button"
                className="icon-btn"
                title="Refresh tree"
                onClick={() => {
                  void loadDirectory('');
                  expanded.forEach((d) => void loadDirectory(d));
                }}
              >
                <RefreshCw size={13} />
              </button>
              <button
                type="button"
                className={`icon-btn${searchOpen ? ' active-tool' : ''}`}
                title="Search workspace files"
                onClick={() => {
                  setSearchOpen((v) => {
                    const next = !v;
                    if (!next) {
                      setSearchQuery('');
                      setSearchResults(null);
                    } else {
                      window.setTimeout(() => searchInputRef.current?.focus(), 0);
                    }
                    return next;
                  });
                }}
              >
                <Search size={13} />
              </button>
            </div>
          </div>

          {searchOpen && (
            <div className="fe-search-bar">
              <Search size={13} className="fe-search-ico" />
              <input
                ref={searchInputRef}
                className="fe-search-input"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Filter files by name or path..."
              />
              {searchQuery && (
                <button
                  type="button"
                  className="fe-clear-btn"
                  onClick={() => {
                    setSearchQuery('');
                    setSearchResults(null);
                  }}
                >
                  <X size={12} />
                </button>
              )}
            </div>
          )}

          {createKind && (
            <form className="fe-create-bar" onSubmit={(e) => void handleCreateSubmit(e)}>
              <input
                className="field-input"
                autoFocus
                value={createPath}
                onChange={(e) => setCreatePath(e.target.value)}
                placeholder={createKind === 'dir' ? 'folder/path' : 'path/to/file.md'}
              />
              <button type="submit" className="mh-btn-primary">Create</button>
              <button type="button" className="icon-btn" onClick={() => setCreateKind(null)}>
                <X size={13} />
              </button>
            </form>
          )}

          {treeError && <div className="fe-error-banner">{treeError}</div>}

          <div className="fe-tree-scroll">
            {searchResults !== null ? (
              searchResults.length === 0 ? (
                <div className="fe-empty-state">No files match &ldquo;{searchQuery}&rdquo;</div>
              ) : (
                <>
                  {searchResults.map((entry) => (
                    <button
                      key={entry.path}
                      type="button"
                      className={`fe-tree-row${entry.hidden ? ' hidden-entry' : ''}`}
                      style={{ paddingLeft: 12 }}
                      onClick={() => {
                        if (entry.is_dir) {
                          setSearchQuery('');
                          setSearchResults(null);
                          const parts = entry.path.split('/');
                          let acc = '';
                          const nextExp = new Set(expanded);
                          for (const p of parts) {
                            acc = acc ? `${acc}/${p}` : p;
                            nextExp.add(acc);
                            void loadDirectory(acc);
                          }
                          setExpanded(nextExp);
                        } else {
                          void openFile(entry.path);
                        }
                      }}
                    >
                      {fileIcon(entry.name, entry.is_dir)}
                      <span className="fe-search-hit">
                        <span className="fe-tree-name">
                          <HighlightedName name={entry.name} query={searchQuery} />
                        </span>
                        <span className="fe-tree-rel">{entry.path}</span>
                      </span>
                    </button>
                  ))}
                  {searchTruncated && (
                    <div className="fe-tree-note" style={{ paddingLeft: 12 }}>
                      Showing first {searchResults.length} matches…
                    </div>
                  )}
                </>
              )
            ) : (
              renderTreeLevel('', 0)
            )}
          </div>
        </div>
      ) : (
        <div className="fe-body">
          {/* Document toolbar */}
          <div className="fe-doc-toolbar">
            <div className="fe-doc-path-wrap" title={currentTab.path}>
              <span className="fe-doc-path">{currentTab.path}</span>
              {currentTab.truncated && <span className="fe-badge warn">truncated</span>}
            </div>

            <div className="fe-doc-controls">
              {/* View / Code / Edit / Split segmented switcher */}
              {!currentTab.loading && (!currentTab.isBinary || currentTab.ext === '.svg') && (
                <div className="fe-mode-seg" role="tablist">
                  {canRenderPreview && (
                    <button
                      type="button"
                      className={`fe-seg-btn${currentTab.mode === 'preview' ? ' active' : ''}`}
                      title="Rendered preview"
                      onClick={() =>
                        setOpenTabs((prev) =>
                          prev.map((t) => (t.path === currentTab.path ? { ...t, mode: 'preview' } : t)),
                        )
                      }
                    >
                      <Eye size={12} />
                      <span>Preview</span>
                    </button>
                  )}
                  <button
                    type="button"
                    className={`fe-seg-btn${currentTab.mode === 'code' ? ' active' : ''}`}
                    title="Syntax highlighted code"
                    onClick={() =>
                      setOpenTabs((prev) =>
                        prev.map((t) => (t.path === currentTab.path ? { ...t, mode: 'code' } : t)),
                      )
                    }
                  >
                    <Code2 size={12} />
                    <span>Code</span>
                  </button>
                  {canEdit && (
                    <button
                      type="button"
                      className={`fe-seg-btn${currentTab.mode === 'edit' ? ' active' : ''}`}
                      title="Edit file"
                      onClick={() =>
                        setOpenTabs((prev) =>
                          prev.map((t) => (t.path === currentTab.path ? { ...t, mode: 'edit' } : t)),
                        )
                      }
                    >
                      <Pencil size={12} />
                      <span>Edit</span>
                    </button>
                  )}
                  {canEdit && (isMarkdownFile(currentTab.path) || isHtmlFile(currentTab.path)) && (
                    <button
                      type="button"
                      className={`fe-seg-btn${currentTab.mode === 'split' ? ' active' : ''}`}
                      title="Live split editor & preview"
                      onClick={() =>
                        setOpenTabs((prev) =>
                          prev.map((t) => (t.path === currentTab.path ? { ...t, mode: 'split' } : t)),
                        )
                      }
                    >
                      <Columns2 size={12} />
                    </button>
                  )}
                </div>
              )}

              <div className="fe-tool-group">
                {(currentTab.mode === 'edit' || currentTab.mode === 'split') && (
                  <>
                    {isDirty && (
                      <button
                        type="button"
                        className="icon-btn"
                        title="Discard unsaved changes"
                        onClick={() =>
                          setOpenTabs((prev) =>
                            prev.map((t) =>
                              t.path === currentTab.path ? { ...t, draftContent: t.originalContent } : t,
                            ),
                          )
                        }
                      >
                        <RotateCcw size={13} />
                      </button>
                    )}
                    <button
                      type="button"
                      className={`fe-save-btn${isDirty ? ' dirty' : ''}`}
                      disabled={!isDirty || currentTab.saving}
                      title="Save file (Ctrl+S)"
                      onClick={() => void saveTab(currentTab.path)}
                    >
                      <Save size={12} />
                      <span>{currentTab.saving ? 'Saving…' : 'Save'}</span>
                    </button>
                  </>
                )}

                {currentTab.mode === 'code' && (
                  <button
                    type="button"
                    className={`icon-btn${findOpen ? ' active-tool' : ''}`}
                    title="Find in file (Ctrl+F)"
                    onClick={() => {
                      setFindOpen((v) => {
                        const next = !v;
                        if (!next) setFindQuery('');
                        else window.setTimeout(() => findInputRef.current?.focus(), 0);
                        return next;
                      });
                    }}
                  >
                    <Search size={13} />
                  </button>
                )}

                {(currentTab.mode === 'code' || currentTab.mode === 'edit' || currentTab.mode === 'split') && (
                  <button
                    type="button"
                    className={`icon-btn${wordWrap ? ' active-tool' : ''}`}
                    title={wordWrap ? 'Disable word wrap' : 'Enable word wrap'}
                    onClick={() => setWordWrap((v) => !v)}
                  >
                    <WrapText size={13} />
                  </button>
                )}

                {!currentTab.isBinary && (
                  <button
                    type="button"
                    className="icon-btn"
                    title="Copy file content"
                    onClick={() => {
                      navigator.clipboard?.writeText(currentTab.draftContent).catch(() => {});
                      onToast(`Copied ${currentTab.name}`, 'ok');
                    }}
                  >
                    <Copy size={13} />
                  </button>
                )}

                <button
                  type="button"
                  className="icon-btn"
                  title="Reload from disk"
                  onClick={() => void openFile(currentTab.path, { forceReload: true })}
                >
                  <RefreshCw size={13} />
                </button>
              </div>
            </div>
          </div>

          {/* External disk modification banner (when agent modified a file with unsaved user edits) */}
          {currentTab.externallyModified && (
            <div className="fe-error-banner" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', color: 'var(--amber)', background: 'rgba(247, 173, 49, 0.08)', borderColor: 'rgba(247, 173, 49, 0.25)' }}>
              <span>File modified on disk by agent</span>
              <button
                type="button"
                className="fe-mini-btn"
                onClick={() => void openFile(currentTab.path, { forceReload: true })}
              >
                Reload from disk
              </button>
            </div>
          )}

          {/* Optional Find-in-file bar */}
          {findOpen && currentTab.mode === 'code' && (
            <div className="fe-search-bar">
              <Search size={13} className="fe-search-ico" />
              <input
                ref={findInputRef}
                className="fe-search-input"
                value={findQuery}
                onChange={(e) => {
                  setFindQuery(e.target.value);
                  setFindMatchIdx(0);
                }}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && matchLines.length > 0) {
                    e.preventDefault();
                    setFindMatchIdx((i) => (e.shiftKey ? (i - 1 + matchLines.length) % matchLines.length : (i + 1) % matchLines.length));
                  }
                  if (e.key === 'Escape') {
                    setFindOpen(false);
                    setFindQuery('');
                  }
                }}
                placeholder="Find in file…"
              />
              {findQuery && (
                <span className="fe-find-count">
                  {matchLines.length > 0 ? `${(findMatchIdx % matchLines.length) + 1}/${matchLines.length}` : '0/0'}
                </span>
              )}
              <button
                type="button"
                className="fe-clear-btn"
                onClick={() => {
                  setFindOpen(false);
                  setFindQuery('');
                }}
              >
                <X size={12} />
              </button>
            </div>
          )}

          {/* Main document content stage */}
          <div className="fe-doc-stage">
            {currentTab.loading ? (
              <div className="fe-empty-state">Loading {currentTab.name}…</div>
            ) : currentTab.error ? (
              <div className="fe-empty-state error">{currentTab.error}</div>
            ) : currentTab.isImage && currentTab.mode === 'preview' ? (
              <div className="fe-image-stage">
                {currentTab.dataBase64 ? (
                  <>
                    <img
                      className={imgFit ? 'fit' : 'actual'}
                      src={`data:${currentTab.mimeType};base64,${currentTab.dataBase64}`}
                      alt={currentTab.name}
                      onClick={() => setImgFit((v) => !v)}
                      title="Click to toggle Fit / Actual size"
                    />
                    <div className="fe-image-meta">
                      <span>{currentTab.mimeType}</span>
                      <span>·</span>
                      <span>{formatBytes(currentTab.size)}</span>
                      <button type="button" className="fe-mini-btn" onClick={() => setImgFit((v) => !v)}>
                        {imgFit ? 'Actual size' : 'Fit panel'}
                      </button>
                    </div>
                  </>
                ) : (
                  <div className="fe-empty-state">Image is too large to preview ({formatBytes(currentTab.size)})</div>
                )}
              </div>
            ) : currentTab.isBinary ? (
              <div className="fe-empty-state">
                <File size={28} style={{ opacity: 0.45, marginBottom: 8 }} />
                <div>Binary file cannot be previewed</div>
                <div style={{ fontSize: 11.5, color: 'var(--text-dim)', marginTop: 4 }}>
                  {currentTab.mimeType} · {formatBytes(currentTab.size)}
                </div>
              </div>
            ) : currentTab.mode === 'preview' && isMarkdownFile(currentTab.path) ? (
              <MarkdownDocument
                content={currentTab.draftContent}
                currentPath={currentTab.path}
                onOpenRelativeFile={(rel) => void openFile(rel)}
              />
            ) : currentTab.mode === 'preview' && isHtmlFile(currentTab.path) ? (
              <iframe
                title={`Preview ${currentTab.name}`}
                className="fe-html-preview"
                sandbox="allow-scripts allow-forms allow-modals"
                srcDoc={currentTab.draftContent}
              />
            ) : currentTab.mode === 'edit' ? (
              <LiveCodeEditor
                value={currentTab.draftContent}
                path={currentTab.path}
                wrap={wordWrap}
                onChange={(next) =>
                  setOpenTabs((prev) =>
                    prev.map((t) => (t.path === currentTab.path ? { ...t, draftContent: next } : t)),
                  )
                }
                onSave={() => void saveTab(currentTab.path)}
              />
            ) : currentTab.mode === 'split' ? (
              <div className="fe-split-wrap">
                <div className="fe-split-pane">
                  <LiveCodeEditor
                    value={currentTab.draftContent}
                    path={currentTab.path}
                    wrap={wordWrap}
                    onChange={(next) =>
                      setOpenTabs((prev) =>
                        prev.map((t) => (t.path === currentTab.path ? { ...t, draftContent: next } : t)),
                      )
                    }
                    onSave={() => void saveTab(currentTab.path)}
                  />
                </div>
                <div className="fe-split-divider" />
                <div className="fe-split-pane preview">
                  {isHtmlFile(currentTab.path) ? (
                    <iframe
                      title={`Live preview ${currentTab.name}`}
                      className="fe-html-preview"
                      sandbox="allow-scripts allow-forms allow-modals"
                      srcDoc={currentTab.draftContent}
                    />
                  ) : (
                    <MarkdownDocument
                      content={currentTab.draftContent}
                      currentPath={currentTab.path}
                      onOpenRelativeFile={(rel) => void openFile(rel)}
                    />
                  )}
                </div>
              </div>
            ) : (
              <CodeViewer
                content={currentTab.draftContent}
                path={currentTab.path}
                wrap={wordWrap}
                findQuery={findQuery}
                activeMatchLine={activeMatchLine}
              />
            )}
          </div>

          {/* Document status footer */}
          <div className="browser-panel-foot fe-foot">
            <span className="fe-foot-meta">
              <span>{langLabel}</span>
              <span>·</span>
              <span>{currentTab.draftContent ? currentTab.draftContent.split('\n').length : 0} lines</span>
              <span>·</span>
              <span>{formatBytes(currentTab.size)}</span>
              {isDirty && (
                <>
                  <span>·</span>
                  <span style={{ color: 'var(--amber)' }}>unsaved</span>
                </>
              )}
            </span>
            <span className="fe-foot-hint">
              {currentTab.mode === 'edit' || currentTab.mode === 'split'
                ? 'Ctrl+S to save'
                : canEdit
                  ? 'Click Edit to modify'
                  : 'Read-only'}
            </span>
          </div>
        </div>
      )}
    </aside>
  );
}

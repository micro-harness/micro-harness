// Copyright (c) 2026 TrixSec - MIT License
// File: web-app/src/components/Sidebar.tsx - Quick-nav sidebar with Pinned/Recents/Archived session management and live Subagents.

import { useEffect, useRef, useState } from 'react';
import type { HarnessApi } from '../api';
import type { SessionInfo, TodoItem } from '../types';
import type { ModalView } from './SettingsModal';

const INITIAL_SESSIONS_VISIBLE = 8;

interface MenuState {
  session: SessionInfo;
  anchorEl: HTMLElement;
  x: number;
  y: number;
  alignBottom: boolean;
}

export function Sidebar({
  visible,
  api,
  sessions,
  activeId,
  todos,
  onSelectSession,
  onNewSession,
  onOpenProviders,
  onOpenModal,
  onPickWorkspace,
  onOpenInNewTab,
  onSessionsChanged,
  onSessionDeleted,
  onSessionRenamed,
  onToast,
}: {
  visible: boolean;
  api: HarnessApi;
  sessions: SessionInfo[];
  activeId: string;
  todos: TodoItem[];
  injections?: string[];
  contextTokens?: number;
  contextWindow?: number;
  ttftMs?: number;
  tokPerSec?: number;
  cachedTokens?: number;
  onSelectSession: (sid: string) => void;
  onNewSession: () => void;
  onOpenProviders: () => void;
  onOpenModal: (view: ModalView) => void;
  onPickWorkspace: () => void;
  onOpenInNewTab: (sid: string, title: string) => void;
  onSessionsChanged: () => Promise<void>;
  onSessionDeleted: (sid: string) => void;
  onSessionRenamed: (sid: string, title: string) => void;
  onToast: (msg: string, kind?: 'ok' | 'err' | 'info') => void;
}) {
  const [query, setQuery] = useState('');
  const [showAllSessions, setShowAllSessions] = useState(false);
  const [openPinned, setOpenPinned] = useState(true);
  const [openRecents, setOpenRecents] = useState(true);
  const [openArchived, setOpenArchived] = useState(false);
  const [openSubagents, setOpenSubagents] = useState(true);

  const [menu, setMenu] = useState<MenuState | null>(null);
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameDraft, setRenameDraft] = useState('');

  const [hits, setHits] = useState<Array<{ session_id: string; role: string; snippet: string }>>([]);
  const [subagents, setSubagents] = useState<Array<{
    task_id: string;
    role: string;
    label: string;
    status: string;
    elapsed_ms: number;
    session_id: string;
    output_preview?: string;
    error?: string;
  }>>([]);
  const [expandedSub, setExpandedSub] = useState<string | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);
  const sidebarRef = useRef<HTMLElement | null>(null);
  const scrollRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!visible) return;
    let cancelled = false;
    const poll = () => {
      api.subagents().then((r) => {
        if (!cancelled) setSubagents(r.subagents || []);
      }).catch(() => {});
    };
    poll();
    const id = setInterval(poll, 2000);
    return () => { cancelled = true; clearInterval(id); };
  }, [visible, api, activeId]);

  useEffect(() => {
    const q = query.trim();
    if (!q) { setHits([]); return; }
    const timer = setTimeout(() => {
      api.searchSessions(q).then((r) => setHits(r.hits || [])).catch(() => setHits([]));
    }, 180);
    return () => clearTimeout(timer);
  }, [query, api]);

  // Dismiss or follow anchor row on scroll / outside click / Escape
  useEffect(() => {
    if (!menu) return;
    const onDown = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setMenu(null);
      }
    };
    const onScrollOrResize = () => {
      const r = menu.anchorEl.getBoundingClientRect();
      const sb = sidebarRef.current?.getBoundingClientRect();
      if (!r.width || (sb && (r.bottom < sb.top || r.top > sb.bottom))) {
        setMenu(null);
        return;
      }
      const left = Math.min(window.innerWidth - 222, (sb ? sb.right : r.right) + 6);
      const fitsDown = r.top + 295 <= window.innerHeight - 8;
      setMenu((cur) => (cur ? { ...cur, x: left, y: fitsDown ? r.top : window.innerHeight - r.bottom, alignBottom: !fitsDown } : null));
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setMenu(null);
        return;
      }
      const k = e.key.toLowerCase();
      if (k === 'p') { e.preventDefault(); void handlePin(menu.session); }
      else if (k === 'r') { e.preventDefault(); beginRename(menu.session); }
      else if (k === 'w') { e.preventDefault(); handleNewTab(menu.session); }
      else if (k === 'a') { e.preventDefault(); void handleArchive(menu.session); }
    };
    const sbEl = scrollRef.current || sidebarRef.current;
    window.addEventListener('mousedown', onDown);
    window.addEventListener('keydown', onKey);
    window.addEventListener('resize', onScrollOrResize);
    sbEl?.addEventListener('scroll', onScrollOrResize, { passive: true });
    return () => {
      window.removeEventListener('mousedown', onDown);
      window.removeEventListener('keydown', onKey);
      window.removeEventListener('resize', onScrollOrResize);
      sbEl?.removeEventListener('scroll', onScrollOrResize);
    };
  });

  if (!visible) return null;

  const openMenuFor = (session: SessionInfo, anchorEl: HTMLElement) => {
    setMenu((cur) => {
      if (cur && cur.session.session_id === session.session_id) return null;
      const r = anchorEl.getBoundingClientRect();
      const sb = sidebarRef.current?.getBoundingClientRect();
      const left = Math.min(window.innerWidth - 222, (sb ? sb.right : r.right) + 6);
      const fitsDown = r.top + 295 <= window.innerHeight - 8;
      return {
        session,
        anchorEl,
        x: left,
        y: fitsDown ? Math.max(8, r.top) : Math.max(8, window.innerHeight - r.bottom),
        alignBottom: !fitsDown,
      };
    });
  };

  const beginRename = (s: SessionInfo) => {
    setMenu(null);
    setRenamingId(s.session_id);
    setRenameDraft(s.summary || s.title || s.session_id);
  };

  const commitRename = async (sid: string) => {
    const next = renameDraft.trim();
    setRenamingId(null);
    if (!next) return;
    try {
      await api.renameSession(sid, next);
      onSessionRenamed(sid, next);
      await onSessionsChanged();
      onToast('Session renamed', 'ok');
    } catch (err) {
      onToast(String(err), 'err');
    }
  };

  const handlePin = async (s: SessionInfo) => {
    setMenu(null);
    const next = !s.pinned;
    try {
      await api.pinSession(s.session_id, next);
      await onSessionsChanged();
      onToast(next ? 'Pinned session' : 'Unpinned session', 'info');
    } catch (err) {
      onToast(String(err), 'err');
    }
  };

  const handleArchive = async (s: SessionInfo) => {
    setMenu(null);
    const next = !s.archived;
    try {
      await api.archiveSession(s.session_id, next);
      await onSessionsChanged();
      onToast(next ? 'Archived session' : 'Restored session', 'info');
    } catch (err) {
      onToast(String(err), 'err');
    }
  };

  const handleFork = async (s: SessionInfo) => {
    setMenu(null);
    try {
      const res = await api.forkSession(s.session_id);
      await onSessionsChanged();
      onOpenInNewTab(res.session_id, res.title || 'Forked session');
      onToast('Forked session', 'ok');
    } catch (err) {
      onToast(String(err), 'err');
    }
  };

  const handleCopyTranscript = async (s: SessionInfo) => {
    setMenu(null);
    try {
      const res = await api.exportSession(s.session_id);
      await navigator.clipboard?.writeText(res.markdown || '');
      onToast('Copied transcript Markdown', 'ok');
    } catch (err) {
      onToast(String(err), 'err');
    }
  };

  const handleCopyId = async (s: SessionInfo) => {
    setMenu(null);
    try {
      await navigator.clipboard?.writeText(s.session_id);
      onToast(`Copied ${s.session_id}`, 'ok');
    } catch {
      onToast('Copy failed', 'err');
    }
  };

  const handleNewTab = (s: SessionInfo) => {
    setMenu(null);
    onOpenInNewTab(s.session_id, s.summary || s.title || s.session_id);
  };

  const handleDelete = async (s: SessionInfo) => {
    setMenu(null);
    try {
      await api.deleteSession(s.session_id);
      onSessionDeleted(s.session_id);
      await onSessionsChanged();
      onToast('Deleted session', 'info');
    } catch (err) {
      onToast(String(err), 'err');
    }
  };

  const pinnedSessions = sessions.filter((s) => s.pinned && !s.archived);
  const recentSessions = sessions.filter((s) => !s.pinned && !s.archived);
  const archivedSessions = sessions.filter((s) => s.archived);

  const visibleRecents = showAllSessions ? recentSessions : recentSessions.slice(0, INITIAL_SESSIONS_VISIBLE);
  const hiddenSessionCount = Math.max(0, recentSessions.length - INITIAL_SESSIONS_VISIBLE);
  const activeSubCount = subagents.filter((s) => s.status === 'running').length;

  const renderSessionRow = (s: SessionInfo) => {
    const label = s.summary || s.title || s.session_id;
    const isRenaming = renamingId === s.session_id;
    const isMenuOpen = menu?.session.session_id === s.session_id;
    if (isRenaming) {
      return (
        <div key={s.session_id} className="session-rename-wrap">
          <input
            autoFocus
            className="field-input session-rename-input"
            value={renameDraft}
            onChange={(e) => setRenameDraft(e.target.value)}
            onBlur={() => void commitRename(s.session_id)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') void commitRename(s.session_id);
              if (e.key === 'Escape') setRenamingId(null);
            }}
          />
        </div>
      );
    }
    return (
      <div
        key={s.session_id}
        className={`session-row-wrap${s.session_id === activeId ? ' active' : ''}${isMenuOpen ? ' menu-open' : ''}`}
        onContextMenu={(e) => {
          e.preventDefault();
          openMenuFor(s, e.currentTarget as HTMLElement);
        }}
      >
        <button
          className="session-row-btn"
          title={label}
          onClick={() => onSelectSession(s.session_id)}
        >
          {s.pinned && (
            <svg className="session-pin-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M12 17v5" />
              <path d="M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16h14v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z" />
            </svg>
          )}
          <span className="session-row-label">{label}</span>
        </button>
        <button
          className="session-more-trigger"
          aria-label="Session options"
          title="Session options"
          onClick={(e) => {
            e.stopPropagation();
            const row = (e.currentTarget as HTMLElement).closest('.session-row-wrap') as HTMLElement | null;
            openMenuFor(s, row || (e.currentTarget as HTMLElement));
          }}
        >
          ⋯
        </button>
      </div>
    );
  };

  return (
    <aside ref={sidebarRef} className="sidebar">
      <div ref={scrollRef} className="sidebar-scroll">
      <nav className="side-nav" aria-label="Quick navigation">
        <button className="side-nav-item" onClick={onNewSession}>
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
            <path d="M12 20h9" />
            <path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z" />
          </svg>
          <span>New session</span>
        </button>
        <button className="side-nav-item" onClick={onOpenProviders}>
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
            <rect x="2" y="3" width="20" height="7" rx="2" />
            <rect x="2" y="14" width="20" height="7" rx="2" />
            <circle cx="6.5" cy="6.5" r="1" fill="currentColor" />
            <circle cx="6.5" cy="17.5" r="1" fill="currentColor" />
          </svg>
          <span>Providers</span>
        </button>
        <button className="side-nav-item" onClick={() => onOpenModal('automations')}>
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
            <circle cx="12" cy="12" r="9" />
            <polyline points="12 7 12 12 15.5 14" />
          </svg>
          <span>Automations</span>
        </button>
        <button className="side-nav-item" onClick={() => onOpenModal('extensions')}>
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
            <rect x="3" y="3" width="7" height="7" rx="1.5" />
            <rect x="14" y="3" width="7" height="7" rx="1.5" />
            <rect x="3" y="14" width="7" height="7" rx="1.5" />
            <rect x="14" y="14" width="7" height="7" rx="1.5" />
          </svg>
          <span>Plugins &amp; MCPs</span>
        </button>
        <button className="side-nav-item" onClick={onPickWorkspace}>
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
            <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z" />
          </svg>
          <span>Workspace</span>
        </button>
      </nav>

      <div className="side-search-wrap">
        <input
          className="field-input side-search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search sessions..."
        />
      </div>

      {query.trim() ? (
        <div className="side-section">
          <h3>Matches</h3>
          {hits.length === 0 ? (
            <div className="side-empty">No matches</div>
          ) : (
            hits.map((h, i) => (
              <button key={`${h.session_id}-${i}`} className="session-item" onClick={() => onSelectSession(h.session_id)}>
                <div className="hit-id">{h.session_id}</div>
                <div className="hit-snip">{h.snippet}</div>
              </button>
            ))
          )}
        </div>
      ) : (
        <>
          {pinnedSessions.length > 0 && (
            <div className="side-section">
              <button className="side-collapse-btn" onClick={() => setOpenPinned((v) => !v)}>
                <span>Pinned</span>
                <span className={`side-chev${openPinned ? ' open' : ''}`}>›</span>
              </button>
              {openPinned && pinnedSessions.map(renderSessionRow)}
            </div>
          )}

          <div className="side-section">
            <button className="side-collapse-btn" onClick={() => setOpenRecents((v) => !v)}>
              <span>Recents</span>
              <span className={`side-chev${openRecents ? ' open' : ''}`}>›</span>
            </button>
            {openRecents && (
              recentSessions.length === 0 ? (
                <div className="side-empty">(none yet)</div>
              ) : (
                <>
                  {visibleRecents.map(renderSessionRow)}
                  {hiddenSessionCount > 0 && (
                    <button
                      className="sessions-more-btn"
                      onClick={() => setShowAllSessions((v) => !v)}
                    >
                      {showAllSessions ? 'Show fewer sessions' : `${hiddenSessionCount} more session${hiddenSessionCount === 1 ? '' : 's'}`}
                    </button>
                  )}
                </>
              )
            )}
          </div>

          {archivedSessions.length > 0 && (
            <div className="side-section">
              <button className="side-collapse-btn" onClick={() => setOpenArchived((v) => !v)}>
                <span>Archived ({archivedSessions.length})</span>
                <span className={`side-chev${openArchived ? ' open' : ''}`}>›</span>
              </button>
              {openArchived && archivedSessions.map(renderSessionRow)}
            </div>
          )}
        </>
      )}

      <div className="side-section">
        <button className="side-collapse-btn" onClick={() => setOpenSubagents((v) => !v)}>
          <span>
            Subagents{subagents.length > 0 ? ` (${activeSubCount > 0 ? `${activeSubCount} active` : subagents.length})` : ''}
          </span>
          <span className={`side-chev${openSubagents ? ' open' : ''}`}>›</span>
        </button>
        {openSubagents && (
          subagents.length === 0 ? (
            <div className="side-empty">No subagents running</div>
          ) : (
            subagents.slice(0, 12).map((sub) => {
              const isOpen = expandedSub === sub.task_id;
              const dotCls = sub.status === 'running' ? 'running' : sub.status === 'failed' ? 'err' : 'ok';
              const sec = (sub.elapsed_ms / 1000).toFixed(1);
              return (
                <div key={sub.task_id} style={{ marginBottom: 4 }}>
                  <button
                    className="session-item"
                    style={{ display: 'flex', alignItems: 'center', gap: 6, justifyContent: 'space-between' }}
                    onClick={() => setExpandedSub(isOpen ? null : sub.task_id)}
                    title={`${sub.role} · ${sub.task_id}`}
                  >
                    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, minWidth: 0, overflow: 'hidden' }}>
                      <span className={`tool-dot ${dotCls}`} />
                      <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                        {sub.label || sub.role}
                      </span>
                    </span>
                    <span style={{ fontSize: 10.5, color: 'var(--text-dim)', flexShrink: 0 }}>{sec}s</span>
                  </button>
                  {isOpen && (
                    <div style={{ padding: '4px 8px 6px', fontSize: 11, color: 'var(--text-muted)' }}>
                      <div style={{ color: 'var(--text-dim)', marginBottom: 3 }}>
                        {sub.role} · {sub.status}
                      </div>
                      {(sub.error || sub.output_preview) && (
                        <div style={{ whiteSpace: 'pre-wrap', wordBreak: 'break-word', maxHeight: 90, overflowY: 'auto', marginBottom: 4 }}>
                          {sub.error || sub.output_preview}
                        </div>
                      )}
                      <button
                        className="pill-btn"
                        style={{ fontSize: 10.5, padding: '2px 8px' }}
                        onClick={() => onSelectSession(sub.session_id)}
                      >
                        Inspect transcript
                      </button>
                    </div>
                  )}
                </div>
              );
            })
          )
        )}
      </div>

      {todos.length > 0 && (
        <div className="side-section">
          <h3>Todo</h3>
          {todos.map((t, i) => (
            <div key={i} className="side-row-text">
              {t.status === 'completed' ? '[x]' : t.status === 'in_progress' ? '[~]' : '[ ]'} {t.content}
            </div>
          ))}
        </div>
      )}
      </div>

      {menu && (
        <div
          ref={menuRef}
          className="session-context-menu"
          style={
            menu.alignBottom
              ? { left: menu.x, bottom: menu.y, top: 'auto' }
              : { left: menu.x, top: menu.y, bottom: 'auto' }
          }
          role="menu"
        >
          <button className="session-menu-item" onClick={() => void handlePin(menu.session)}>
            <span className="session-menu-left">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                <path d="M12 17v5" />
                <path d="M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16h14v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z" />
              </svg>
              <span>{menu.session.pinned ? 'Unpin' : 'Pin'}</span>
            </span>
            <span className="session-menu-kbd">P</span>
          </button>

          <button className="session-menu-item" onClick={() => beginRename(menu.session)}>
            <span className="session-menu-left">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                <path d="M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z" />
              </svg>
              <span>Rename</span>
            </span>
            <span className="session-menu-kbd">R</span>
          </button>

          <button className="session-menu-item" onClick={() => void handleCopyTranscript(menu.session)}>
            <span className="session-menu-left">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                <rect x="9" y="9" width="13" height="13" rx="2" />
                <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
              </svg>
              <span>Copy transcript</span>
            </span>
          </button>

          <button className="session-menu-item" onClick={() => void handleCopyId(menu.session)}>
            <span className="session-menu-left">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                <path d="M4 9h16" />
                <path d="M4 15h16" />
                <path d="M10 3 8 21" />
                <path d="M16 3l-2 18" />
              </svg>
              <span>Copy ID</span>
            </span>
          </button>

          <div className="session-menu-sep" />

          <button className="session-menu-item" onClick={() => void handleFork(menu.session)}>
            <span className="session-menu-left">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                <circle cx="12" cy="18" r="3" />
                <circle cx="6" cy="6" r="3" />
                <circle cx="18" cy="6" r="3" />
                <path d="M18 9v2c0 .6-.4 1-1 1H7c-.6 0-1-.4-1-1V9" />
                <path d="M12 12v3" />
              </svg>
              <span>Fork</span>
            </span>
          </button>

          <button className="session-menu-item" onClick={() => handleNewTab(menu.session)}>
            <span className="session-menu-left">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                <rect x="3" y="4" width="18" height="16" rx="2" />
                <path d="M12 9v6" />
                <path d="M9 12h6" />
              </svg>
              <span>Open in new tab</span>
            </span>
            <span className="session-menu-kbd">W</span>
          </button>

          <div className="session-menu-sep" />

          <button className="session-menu-item" onClick={() => void handleArchive(menu.session)}>
            <span className="session-menu-left">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                <rect x="2" y="4" width="20" height="5" rx="1" />
                <path d="M4 9v9a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9" />
                <path d="M10 13h4" />
              </svg>
              <span>{menu.session.archived ? 'Unarchive' : 'Archive'}</span>
            </span>
            <span className="session-menu-kbd">A</span>
          </button>

          <button className="session-menu-item danger" onClick={() => void handleDelete(menu.session)}>
            <span className="session-menu-left">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                <path d="M3 6h18" />
                <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6" />
                <path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" />
              </svg>
              <span>Delete</span>
            </span>
          </button>
        </div>
      )}
    </aside>
  );
}

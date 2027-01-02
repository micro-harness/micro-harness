// Copyright (c) 2026 TrixSec - MIT License
// File: web-app/src/components/HeaderBar.tsx - Multi-tab header bar with close buttons and SVG icons.

export interface TabItem {
  id: string;
  title: string;
}

export interface UpdateBannerInfo {
  current_version: string;
  latest_version: string | null;
  update_available: boolean;
  release_url?: string;
}

export function HeaderBar({
  tabs,
  activeId,
  status,
  updateInfo,
  updatePhase = 'idle',
  onApplyUpdate,
  onSelectTab,
  onCloseTab,
  onNewSession,
  onToggleSidebar,
  onToggleFiles,
  filesOpen,
  onToggleBrowser,
  browserOpen,
  onOpenSettings,
}: {
  tabs: TabItem[];
  activeId: string;
  status: 'online' | 'streaming' | 'offline';
  updateInfo?: UpdateBannerInfo | null;
  updatePhase?: 'idle' | 'updating' | 'restarting';
  onApplyUpdate?: () => void;
  onSelectTab: (id: string) => void;
  onCloseTab: (id: string) => void;
  onNewSession: () => void;
  onToggleSidebar: () => void;
  onToggleFiles: () => void;
  filesOpen: boolean;
  onToggleBrowser: () => void;
  browserOpen: boolean;
  onOpenSettings: () => void;
}) {
  const isDesktop = typeof window !== 'undefined' && Boolean((window as unknown as { __ZH_DESKTOP__?: boolean }).__ZH_DESKTOP__);
  const sendWin = (action: 'drag' | 'minimize' | 'maximize' | 'close') => {
    (window as unknown as { ipc?: { postMessage: (m: string) => void } }).ipc?.postMessage(action);
  };

  return (
    <header
      className="header-bar"
      onMouseDown={(e) => {
        if (!isDesktop || e.buttons !== 1) return;
        const target = e.target as HTMLElement | null;
        if (target?.closest('button, a, input, select, textarea, .tab-pill')) return;
        if (e.detail >= 2) {
          sendWin('maximize');
          return;
        }
        const sx = e.clientX;
        const sy = e.clientY;
        const onMove = (mv: MouseEvent) => {
          if (Math.hypot(mv.clientX - sx, mv.clientY - sy) > 4) {
            cleanup();
            sendWin('drag');
          }
        };
        const cleanup = () => {
          window.removeEventListener('mousemove', onMove);
          window.removeEventListener('mouseup', cleanup);
        };
        window.addEventListener('mousemove', onMove);
        window.addEventListener('mouseup', cleanup, { once: true });
      }}
    >
      <div className="header-left">
        <button className="icon-btn" title="Toggle sidebar" aria-label="Toggle sidebar" onClick={onToggleSidebar}>
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
            <rect x="3" y="3" width="18" height="18" rx="3" />
            <line x1="9" y1="3" x2="9" y2="21" />
          </svg>
        </button>
        <div className="brand">
          <svg className="brand-logo" viewBox="0 0 512 512" fill="none" aria-hidden="true">
            <rect x="16" y="16" width="480" height="480" rx="108" fill="#F8FAFC" stroke="#CBD5E1" strokeWidth="14" />
            <path d="M166 172H346L166 340H346" stroke="#080A0D" strokeWidth="44" strokeLinecap="round" strokeLinejoin="round" />
            <circle cx="346" cy="172" r="18" fill="#080A0D" />
            <circle cx="166" cy="340" r="18" fill="#10B981" />
          </svg>
          <span>zero<span className="brand-dim">harness</span></span>
        </div>
      </div>
      <div className="header-right">
        {(updateInfo?.update_available || updatePhase !== 'idle') && (
          <button
            type="button"
            className={`update-pill${updatePhase !== 'idle' ? ' busy' : ''}`}
            disabled={updatePhase !== 'idle'}
            title={
              updateInfo?.latest_version
                ? `ZeroHarness v${updateInfo.latest_version} available (current v${updateInfo.current_version}) — click to update & restart`
                : 'Update ZeroHarness'
            }
            onClick={onApplyUpdate}
          >
            <span className="update-pill-dot" />
            <span>
              {updatePhase === 'updating'
                ? 'Updating…'
                : updatePhase === 'restarting'
                  ? 'Restarting…'
                  : `v${updateInfo?.latest_version} · Update`}
            </span>
          </button>
        )}
        <span className={`status-dot${status === 'offline' ? ' offline' : status === 'streaming' ? ' streaming' : ''}`} title={status} />
        <button
          className="icon-btn"
          title="Toggle File Explorer"
          aria-label="Toggle File Explorer"
          style={filesOpen ? { color: 'var(--text)', background: 'var(--bg-elevated)', borderColor: 'var(--border)' } : undefined}
          onClick={onToggleFiles}
        >
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
            <path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z" />
          </svg>
        </button>
        <button
          className="icon-btn"
          title="Toggle Live Browser"
          aria-label="Toggle Live Browser"
          style={browserOpen ? { color: 'var(--text)', background: 'var(--bg-elevated)', borderColor: 'var(--border)' } : undefined}
          onClick={onToggleBrowser}
        >
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
            <circle cx="12" cy="12" r="9.5" />
            <path d="M2.5 12h19" />
            <path d="M12 2.5a14.5 14.5 0 0 1 3.8 9.5 14.5 14.5 0 0 1-3.8 9.5 14.5 14.5 0 0 1-3.8-9.5A14.5 14.5 0 0 1 12 2.5Z" />
          </svg>
        </button>
        <button className="icon-btn" title="Settings" aria-label="Settings" onClick={onOpenSettings}>
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
            <circle cx="12" cy="12" r="3" />
            <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
          </svg>
        </button>
        {isDesktop && (
          <div className="win-controls">
            <button type="button" className="win-btn" title="Minimize" aria-label="Minimize" onClick={() => sendWin('minimize')}>
              <svg width="11" height="11" viewBox="0 0 12 12"><line x1="2" y1="6" x2="10" y2="6" stroke="currentColor" strokeWidth="1.2" /></svg>
            </button>
            <button type="button" className="win-btn" title="Maximize" aria-label="Maximize" onClick={() => sendWin('maximize')}>
              <svg width="11" height="11" viewBox="0 0 12 12"><rect x="2.2" y="2.2" width="7.6" height="7.6" fill="none" stroke="currentColor" strokeWidth="1.2" /></svg>
            </button>
            <button type="button" className="win-btn win-close" title="Close" aria-label="Close" onClick={() => sendWin('close')}>
              <svg width="11" height="11" viewBox="0 0 12 12"><line x1="2.5" y1="2.5" x2="9.5" y2="9.5" stroke="currentColor" strokeWidth="1.2" /><line x1="9.5" y1="2.5" x2="2.5" y2="9.5" stroke="currentColor" strokeWidth="1.2" /></svg>
            </button>
          </div>
        )}
      </div>
    </header>
  );
}

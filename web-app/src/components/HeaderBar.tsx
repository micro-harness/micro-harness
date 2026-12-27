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
  return (
    <header className="header-bar">
      <div className="header-left">
        <button className="icon-btn" title="Toggle sidebar" aria-label="Toggle sidebar" onClick={onToggleSidebar}>
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
            <rect x="3" y="3" width="18" height="18" rx="3" />
            <line x1="9" y1="3" x2="9" y2="21" />
          </svg>
        </button>
        <div className="brand">
          <svg className="brand-logo" viewBox="0 0 512 512" fill="none" aria-hidden="true">
            <defs>
              <linearGradient id="mhLogoGrad" x1="96" y1="96" x2="416" y2="416" gradientUnits="userSpaceOnUse">
                <stop offset="0%" stopColor="#38BDF8" />
                <stop offset="50%" stopColor="#10B981" />
                <stop offset="100%" stopColor="#22C55E" />
              </linearGradient>
            </defs>
            <rect x="16" y="16" width="480" height="480" rx="108" fill="#11141A" stroke="#2D3748" strokeWidth="14" />
            <path d="M166 172H346L166 340H346" stroke="url(#mhLogoGrad)" strokeWidth="42" strokeLinecap="round" strokeLinejoin="round" />
            <circle cx="346" cy="172" r="18" fill="#F8FAFC" />
            <circle cx="166" cy="340" r="18" fill="#22C55E" />
          </svg>
          <span>zero<span className="brand-dim">harness</span></span>
        </div>
        {tabs.map((t) => (
          <div key={t.id} className={`tab-pill${t.id === activeId ? ' active' : ''}`}>
            <button className="tab-label" onClick={() => onSelectTab(t.id)}>{t.title || 'New session'}</button>
            {tabs.length > 1 && (
              <button className="tab-close" aria-label="Close tab" onClick={() => onCloseTab(t.id)}>×</button>
            )}
          </div>
        ))}
        <button className="icon-btn" title="New session" aria-label="New session" onClick={onNewSession}>
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round">
            <line x1="12" y1="5" x2="12" y2="19" />
            <line x1="5" y1="12" x2="19" y2="12" />
          </svg>
        </button>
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
      </div>
    </header>
  );
}

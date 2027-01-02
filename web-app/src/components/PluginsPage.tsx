// Copyright (c) 2026 TrixSec - MIT License
// File: web-app/src/components/PluginsPage.tsx - Centered Plugins & Connectors (Beta) modal with Gmail detail, Tools modal, and Permissions.

import {
  ArrowLeft,
  BadgeCheck,
  Ban,
  Check,
  ChevronDown,
  ChevronRight,
  Code2,
  Copy,
  Eye,
  FileText,
  Globe,
  Hand,
  Link2,
  MoreHorizontal,
  PenTool,
  Plus,
  Search,
  SlidersHorizontal,
  Upload,
  UserPlus,
  X,
} from 'lucide-react';
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import type { HarnessApi } from '../api';

type TabKind = 'all' | 'connectors' | 'skills';
type AddDialog = null | 'upload' | 'connector' | 'account' | 'create' | 'marketplace' | 'google_oauth';
type InspectData = Awaited<ReturnType<HarnessApi['inspectExtension']>>;
type ConnectorDetailData = Awaited<ReturnType<HarnessApi['connectorDetail']>>;
type PermChoice = 'allow' | 'ask' | 'deny';

function renderSimpleMarkdown(md: string) {
  const clean = md.replace(/^---\r?\n[\s\S]*?\r?\n---\r?\n?/, '');
  const lines = clean.split(/\r?\n/);
  const nodes: Array<{ key: string; el: ReactNode }> = [];
  let inCode = false;
  let codeBuf: string[] = [];
  lines.forEach((line, idx) => {
    if (line.trim().startsWith('```')) {
      if (inCode) {
        nodes.push({ key: `c-${idx}`, el: <pre className="pg-md-pre">{codeBuf.join('\n')}</pre> });
        codeBuf = [];
        inCode = false;
      } else {
        inCode = true;
      }
      return;
    }
    if (inCode) {
      codeBuf.push(line);
      return;
    }
    const h = line.match(/^(#{1,3})\s+(.*)$/);
    if (h) {
      const level = h[1].length;
      nodes.push({
        key: `h-${idx}`,
        el: level === 1 ? <h1 className="pg-md-h1">{h[2]}</h1> : level === 2 ? <h2 className="pg-md-h2">{h[2]}</h2> : <h3 className="pg-md-h3">{h[2]}</h3>,
      });
    } else if (line.trim().startsWith('- ') || line.trim().startsWith('* ')) {
      nodes.push({ key: `li-${idx}`, el: <div className="pg-md-li">• {line.trim().slice(2)}</div> });
    } else if (line.trim()) {
      nodes.push({ key: `p-${idx}`, el: <p className="pg-md-p">{line}</p> });
    }
  });
  return nodes.map((n) => <div key={n.key}>{n.el}</div>);
}

function extractHostname(url: string): string {
  try {
    return new URL(url).hostname;
  } catch {
    return '';
  }
}

function LogoBadge({
  name,
  url,
  logoUrl,
  githubSource,
}: {
  name: string;
  url?: string;
  logoUrl?: string;
  githubSource?: string;
}) {
  const [imgFailed, setImgFailed] = useState(false);

  const resolvedLogo = useMemo(() => {
    if (logoUrl) return logoUrl;
    if (url) {
      const host = extractHostname(url);
      if (host) return `https://www.google.com/s2/favicons?domain=${encodeURIComponent(host)}&sz=64`;
    }
    if (githubSource) {
      const m = githubSource.match(/github\.com\/([^/]+)\//i) || githubSource.match(/^([^/]+)\/[^/]+$/);
      if (m?.[1]) return `https://github.com/${encodeURIComponent(m[1])}.png?size=64`;
    }
    return '';
  }, [logoUrl, url, githubSource]);

  const initial = (name.replace(/^\/+/, '').trim()[0] || '?').toUpperCase();
  const isGmail = name.trim().toLowerCase() === 'gmail';

  return (
    <div className="pg-brand-icon" aria-hidden="true">
      {isGmail ? (
        <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
          <path fill="#4285F4" d="M2 6.5V18a1.5 1.5 0 0 0 1.5 1.5H6V10.6L2 7.6V6.5z" />
          <path fill="#34A853" d="M22 6.5V18a1.5 1.5 0 0 1-1.5 1.5H18V10.6l4-3V6.5z" />
          <path fill="#FBBC05" d="M18 10.6V6.5l4-1.5a1.5 1.5 0 0 1 0 2.6l-4 3z" />
          <path fill="#EA4335" d="M6 10.6l6 4.5 6-4.5V6.5L12 11 6 6.5v4.1z" />
          <path fill="#C5221F" d="M2 6.5a1.5 1.5 0 0 1 2.4-1.2L6 6.5v4.1L2 7.6V6.5z" />
        </svg>
      ) : resolvedLogo && !imgFailed ? (
        <img
          src={resolvedLogo}
          alt=""
          className="pg-brand-img"
          onError={() => setImgFailed(true)}
        />
      ) : (
        <span className="pg-brand-mono">{initial}</span>
      )}
    </div>
  );
}

export function PluginsPage({
  api,
  onClose,
  onToast,
  onChanged,
  onTryPrompt,
}: {
  api: HarnessApi;
  onClose: () => void;
  onToast: (msg: string, kind?: 'info' | 'ok' | 'err') => void;
  onChanged?: () => void;
  onTryPrompt?: (prompt: string) => void;
}) {
  const [tab, setTab] = useState<TabKind>('all');
  const [query, setQuery] = useState('');
  const [activeOnly, setActiveOnly] = useState(false);
  const [addOpen, setAddOpen] = useState(false);
  const [activeMenuId, setActiveMenuId] = useState<string | null>(null);
  const [dialog, setDialog] = useState<AddDialog>(null);

  // Skill / Plugin detail view
  const [inspect, setInspect] = useState<InspectData | null>(null);
  const [inspectTab, setInspectTab] = useState<'overview' | 'files'>('overview');
  const [inspectViewMode, setInspectViewMode] = useState<'preview' | 'code'>('preview');
  const [inspectLoading, setInspectLoading] = useState(false);

  // Connector detail view (e.g. Gmail)
  const [connDetail, setConnDetail] = useState<ConnectorDetailData | null>(null);
  const [connTab, setConnTab] = useState<'overview' | 'permissions'>('overview');
  const [showConnDetails, setShowConnDetails] = useState(true);
  const [toolsModalOpen, setToolsModalOpen] = useState(false);
  const [toolsQuery, setToolsQuery] = useState('');

  const [data, setData] = useState<Awaited<ReturnType<HarnessApi['connectors']>> | null>(null);

  const [connId, setConnId] = useState('');
  const [connName, setConnName] = useState('');
  const [connVendor, setConnVendor] = useState('');
  const [connUrl, setConnUrl] = useState('');
  const [connToken, setConnToken] = useState('');
  const [connAccount, setConnAccount] = useState('');

  const [pluginSrc, setPluginSrc] = useState('');
  const [newPluginName, setNewPluginName] = useState('');
  const [newPluginDesc, setNewPluginDesc] = useState('');
  const [newPluginBody, setNewPluginBody] = useState('');
  const [mpSource, setMpSource] = useState('');
  const [googleClientId, setGoogleClientId] = useState('');
  const [googleClientSecret, setGoogleClientSecret] = useState('');
  const [oauthTargetId, setOauthTargetId] = useState('gmail');
  const [oauthBusy, setOauthBusy] = useState(false);

  const addMenuRef = useRef<HTMLDivElement>(null);

  const load = useCallback(async () => {
    try {
      const res = await api.connectors();
      setData(res);
    } catch (e) {
      onToast(String(e), 'err');
    }
  }, [api, onToast]);

  const openInspect = useCallback(async (kind: 'skill' | 'plugin', name: string, file?: string, targetTab?: 'overview' | 'files') => {
    setInspectLoading(true);
    if (targetTab) setInspectTab(targetTab);
    else if (!file) setInspectTab('overview');
    try {
      const res = await api.inspectExtension(kind, name, file);
      setInspect(res);
    } catch (e) {
      onToast(String(e), 'err');
    } finally {
      setInspectLoading(false);
    }
  }, [api, onToast]);

  const openConnectorDetail = useCallback(async (id: string, tabTarget: 'overview' | 'permissions' = 'overview') => {
    try {
      const res = await api.connectorDetail(id);
      setConnDetail(res);
      setConnTab(tabTarget);
    } catch (e) {
      onToast(String(e), 'err');
    }
  }, [api, onToast]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (toolsModalOpen) setToolsModalOpen(false);
        else if (dialog) setDialog(null);
        else if (addOpen || activeMenuId) {
          setAddOpen(false);
          setActiveMenuId(null);
        } else {
          onClose();
        }
      }
    };
    const onDoc = (e: MouseEvent) => {
      if (addMenuRef.current && !addMenuRef.current.contains(e.target as Node)) setAddOpen(false);
      setActiveMenuId(null);
    };
    document.addEventListener('mousedown', onDoc);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDoc);
      document.removeEventListener('keydown', onKey);
    };
  }, [addOpen, activeMenuId, dialog, toolsModalOpen, onClose]);

  const q = query.trim().toLowerCase();

  const connectorRows = useMemo(() => {
    if (!data || tab === 'skills') return [];
    const byId = new Map<string, {
      id: string;
      name: string;
      vendor: string;
      tagline?: string;
      url: string;
      logo_url?: string;
      account_label: string;
      status: 'connected' | 'expired' | 'disconnected';
      added: boolean;
      verified?: boolean;
      beta?: boolean;
    }>();
    for (const b of data.builtin_connectors || []) {
      byId.set(b.id, {
        id: b.id,
        name: b.name,
        vendor: b.vendor,
        tagline: b.tagline,
        url: b.url,
        logo_url: b.logo_url,
        account_label: b.account_label,
        status: b.status,
        added: b.added,
        verified: b.verified,
        beta: true,
      });
    }
    for (const c of data.connectors) {
      const prev = byId.get(c.id);
      byId.set(c.id, {
        id: c.id,
        name: c.name,
        vendor: c.vendor,
        tagline: prev?.tagline,
        url: c.url,
        logo_url: c.logo_url || prev?.logo_url,
        account_label: c.account_label,
        status: c.status,
        added: true,
        verified: prev?.verified,
        beta: true,
      });
    }
    return Array.from(byId.values()).filter((c) => {
      if (activeOnly && c.status !== 'connected') return false;
      if (!q) return true;
      return (
        c.name.toLowerCase().includes(q) ||
        c.vendor.toLowerCase().includes(q) ||
        c.url.toLowerCase().includes(q) ||
        c.account_label.toLowerCase().includes(q)
      );
    });
  }, [data, tab, q, activeOnly]);

  const standaloneMcpRows = useMemo(() => {
    if (!data || tab === 'skills') return [];
    const connIds = new Set([
      ...data.connectors.map((c) => c.id.toLowerCase()),
      ...(data.builtin_connectors || []).map((b) => b.id.toLowerCase()),
    ]);
    return data.mcps.filter((m) => {
      if (m.plugin || connIds.has(m.name.toLowerCase())) return false;
      if (activeOnly && !m.enabled) return false;
      if (!q) return true;
      return m.name.toLowerCase().includes(q) || m.transport.toLowerCase().includes(q);
    });
  }, [data, tab, q, activeOnly]);

  const pluginRows = useMemo(() => {
    if (!data || tab === 'connectors') return [];
    return data.plugins.filter((p) => {
      if (activeOnly && !p.enabled) return false;
      if (!q) return true;
      return p.name.toLowerCase().includes(q) || p.skills.some((s) => s.toLowerCase().includes(q));
    });
  }, [data, tab, q, activeOnly]);

  const skillRows = useMemo(() => {
    if (!data || tab === 'connectors') return [];
    return data.skills.filter((s) => {
      if (!q) return true;
      return (
        s.name.toLowerCase().includes(q) ||
        s.slash_name.toLowerCase().includes(q) ||
        s.description.toLowerCase().includes(q) ||
        s.plugin.toLowerCase().includes(q)
      );
    });
  }, [data, tab, q]);

  const openConnectorDialog = (opts: {
    id?: string;
    name?: string;
    vendor?: string;
    url?: string;
    account?: string;
  }) => {
    setConnId(opts.id || '');
    setConnName(opts.name || '');
    setConnVendor(opts.vendor || 'Custom connector');
    setConnUrl(opts.url || '');
    setConnToken('');
    setConnAccount(opts.account || '');
    setDialog('connector');
  };

  const setToolPermission = async (toolName: string, perm: PermChoice) => {
    if (!connDetail) return;
    try {
      const updated = await api.updateConnectorPermissions(connDetail.id, { [toolName]: perm });
      setConnDetail(updated);
    } catch (e) {
      onToast(String(e), 'err');
    }
  };

  const setGroupPermissions = async (tools: Array<{ name: string }>, perm: PermChoice) => {
    if (!connDetail || !tools.length) return;
    const patch: Record<string, PermChoice> = {};
    for (const t of tools) patch[t.name] = perm;
    try {
      const updated = await api.updateConnectorPermissions(connDetail.id, patch);
      setConnDetail(updated);
    } catch (e) {
      onToast(String(e), 'err');
    }
  };

  const totalConnTools = connDetail ? connDetail.read_only_tools.length + connDetail.write_delete_tools.length : 0;

  const startGoogleConnect = async (targetId: string, clientId?: string, clientSecret?: string) => {
    setOauthTargetId(targetId);
    setOauthBusy(true);
    try {
      const res = await api.startConnectorOAuth({
        id: targetId,
        client_id: clientId,
        client_secret: clientSecret,
      });
      if (res.needs_client_id) {
        setOauthBusy(false);
        setDialog('google_oauth');
        return;
      }
      if (!res.ok || !res.flow_id) {
        setOauthBusy(false);
        onToast(res.message || 'Could not start Google sign-in', 'err');
        return;
      }
      setDialog(null);
      if (res.auth_url) window.open(res.auth_url, '_blank', 'noopener');
      onToast('Opened Google Sign-In in browser...', 'info');
      const flowId = res.flow_id;
      for (let i = 0; i < 90; i++) {
        await new Promise((r) => setTimeout(r, 1200));
        const st = await api.connectorOAuthStatus(flowId);
        if (st.status === 'completed') {
          setOauthBusy(false);
          await load();
          if (connDetail) await openConnectorDetail(connDetail.id, connTab);
          onChanged?.();
          onToast(`Connected Gmail${st.account_label ? ` (${st.account_label})` : ''}`, 'ok');
          return;
        }
        if (st.status === 'error') {
          setOauthBusy(false);
          onToast(st.error || 'Google sign-in failed', 'err');
          return;
        }
      }
      setOauthBusy(false);
      onToast('Google sign-in timed out', 'err');
    } catch (e) {
      setOauthBusy(false);
      onToast(String(e), 'err');
    }
  };

  return (
    <div className="zh-page-shell" role="region" aria-label="Plugins and Connectors">
      <div className="pg-shell zh-page-card">
        {/* Connector Detail View (e.g. Gmail) */}
        {connDetail ? (
          <>
            <div className="pg-detail-topbar">
              <button type="button" className="pg-back-btn" onClick={() => setConnDetail(null)}>
                <ArrowLeft size={15} />
                <span>Plugins</span>
              </button>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                {connDetail.status === 'connected' ? (
                  <span className="pg-added-status">
                    <Check size={14} /> Added
                  </span>
                ) : (
                  <button
                    type="button"
                    className="pill-btn accent"
                    disabled={oauthBusy}
                    onClick={() => {
                      if (connDetail.id === 'gmail' || connDetail.id.startsWith('gmail-')) {
                        void startGoogleConnect(connDetail.id);
                      } else {
                        openConnectorDialog({
                          id: connDetail.id,
                          name: connDetail.name,
                          vendor: connDetail.vendor,
                          url: connDetail.url,
                          account: connDetail.account_label,
                        });
                      }
                    }}
                  >
                    {oauthBusy ? 'Waiting...' : 'Connect'}
                  </button>
                )}
                <button type="button" className="pg-icon-btn" title="Close" onClick={onClose} aria-label="Close">
                  <X size={16} />
                </button>
              </div>
            </div>

            <div className="pg-detail-hero">
              <LogoBadge name={connDetail.name} url={connDetail.url} logoUrl={connDetail.logo_url} />
              <div className="pg-item-meta">
                <div className="pg-item-title-row">
                  <h1 className="pg-detail-title">{connDetail.name}</h1>
                  {connDetail.verified && <BadgeCheck size={15} className="pg-verified" />}
                  <span className="pg-beta-pill">Beta</span>
                </div>
                <div className="pg-item-sub">
                  {connDetail.vendor}{connDetail.tagline ? ` · ${connDetail.tagline}` : ''}
                </div>
              </div>
            </div>

            <div className="pg-detail-tabs">
              <button
                type="button"
                className={`pg-detail-tab${connTab === 'overview' ? ' active' : ''}`}
                onClick={() => setConnTab('overview')}
              >
                Overview
              </button>
              <button
                type="button"
                className={`pg-detail-tab${connTab === 'permissions' ? ' active' : ''}`}
                onClick={() => setConnTab('permissions')}
              >
                Permissions
              </button>
            </div>

            <div className="pg-scroll">
              {connTab === 'overview' ? (
                <div className="pg-detail-overview">
                  <p className="pg-detail-desc">{connDetail.description}</p>

                  {connDetail.try_prompts.length > 0 && (
                    <div>
                      <div className="pg-conn-sublabel">Try it</div>
                      <div className="pg-try-chips">
                        {connDetail.try_prompts.map((pr) => (
                          <button
                            key={pr}
                            type="button"
                            className="pg-try-chip"
                            onClick={() => {
                              if (onTryPrompt) onTryPrompt(pr);
                              else {
                                navigator.clipboard?.writeText(pr).catch(() => {});
                                onToast('Copied prompt', 'info');
                              }
                            }}
                          >
                            &ldquo;{pr}&rdquo;
                          </button>
                        ))}
                      </div>
                    </div>
                  )}

                  <div>
                    <div className="pg-conn-sublabel">Connectors</div>
                    <div className="pg-conn-box">
                      <div className="pg-conn-box-head">
                        <LogoBadge name={connDetail.name} url={connDetail.url} logoUrl={connDetail.logo_url} />
                        <span className="pg-item-name">{connDetail.name}</span>
                      </div>

                      <div className="pg-conn-account-card">
                        <div className="pg-item-meta">
                          <span className="pg-item-name">{connDetail.name}</span>
                          {connDetail.account_label && (
                            <span className="pg-item-sub" style={{ marginLeft: 8 }}>{connDetail.account_label}</span>
                          )}
                        </div>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                          {connDetail.status === 'connected' ? (
                            <>
                              <span className="pg-conn-state-ok">
                                <Check size={13} /> Connected
                              </span>
                              <button
                                type="button"
                                className="pg-reconnect-btn"
                                onClick={async () => {
                                  await api.disconnectConnector(connDetail.id, false);
                                  await load();
                                  await openConnectorDetail(connDetail.id, 'overview');
                                  onChanged?.();
                                  onToast(`Disconnected ${connDetail.name}`, 'info');
                                }}
                              >
                                Disconnect
                              </button>
                            </>
                          ) : (
                            <button
                              type="button"
                              className="pill-btn accent"
                              disabled={oauthBusy}
                              onClick={() => {
                                if (connDetail.id === 'gmail' || connDetail.id.startsWith('gmail-')) {
                                  void startGoogleConnect(connDetail.id);
                                } else {
                                  openConnectorDialog({
                                    id: connDetail.id,
                                    name: connDetail.name,
                                    vendor: connDetail.vendor,
                                    url: connDetail.url,
                                    account: connDetail.account_label,
                                  });
                                }
                              }}
                            >
                              {oauthBusy ? 'Waiting...' : 'Connect'}
                            </button>
                          )}
                        </div>
                      </div>

                      <div>
                        <button
                          type="button"
                          className="pg-reconnect-btn"
                          onClick={() => {
                            if (onTryPrompt) {
                              onTryPrompt(`/${connDetail.id} add-account `);
                              return;
                            }
                            const nextId = `${connDetail.id}-${Date.now().toString().slice(-4)}`;
                            if (connDetail.id === 'gmail' || connDetail.id.startsWith('gmail-')) {
                              void startGoogleConnect(nextId);
                            } else {
                              openConnectorDialog({
                                id: nextId,
                                name: connDetail.name,
                                vendor: connDetail.vendor,
                                url: connDetail.url,
                              });
                            }
                          }}
                        >
                          Add another account
                        </button>
                      </div>

                      <button
                        type="button"
                        className="pg-details-toggle"
                        onClick={() => setShowConnDetails((v) => !v)}
                      >
                        <span>{showConnDetails ? 'Hide details' : 'Show details'}</span>
                        <ChevronDown size={13} style={{ transform: showConnDetails ? 'rotate(180deg)' : 'none' }} />
                      </button>

                      {showConnDetails && (
                        <div className="pg-conn-meta-grid">
                          <div className="pg-conn-meta-k">Connector URL</div>
                          <div className="pg-conn-meta-v" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                            <span style={{ wordBreak: 'break-all' }}>{connDetail.url}</span>
                            <button
                              type="button"
                              className="pg-icon-btn"
                              title="Copy URL"
                              onClick={() => {
                                navigator.clipboard?.writeText(connDetail.url).catch(() => {});
                                onToast('Copied Connector URL', 'ok');
                              }}
                            >
                              <Copy size={13} />
                            </button>
                          </div>

                          {connDetail.read_only_tools.length > 0 && (
                            <>
                              <div className="pg-conn-meta-k">Read-only tools</div>
                              <div className="pg-conn-meta-v">
                                {connDetail.read_only_tools.map((t) => t.name).join(', ')}
                              </div>
                            </>
                          )}

                          {connDetail.write_delete_tools.length > 0 && (
                            <>
                              <div className="pg-conn-meta-k">Write/delete tools</div>
                              <div className="pg-conn-meta-v">
                                <div>
                                  {connDetail.write_delete_tools.slice(0, 16).map((t) => t.name).join(', ')}
                                  {connDetail.write_delete_tools.length > 16 ? ', ...' : ''}
                                </div>
                                <button
                                  type="button"
                                  className="pg-show-all-tools-btn"
                                  onClick={() => { setToolsQuery(''); setToolsModalOpen(true); }}
                                >
                                  Show all {totalConnTools}
                                </button>
                              </div>
                            </>
                          )}

                          <div className="pg-conn-meta-k">Sign-in</div>
                          <div className="pg-conn-meta-v">{connDetail.sign_in_required ? 'Required' : 'Optional'}</div>
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              ) : (
                <div className="pg-detail-overview">
                  <div className="pg-item-sub" style={{ marginBottom: 4 }}>
                    Choose when ZeroHarness is allowed to use these tools.
                  </div>

                  {connDetail.read_only_tools.length > 0 && (
                    <div className="pg-perm-group">
                      <div className="pg-perm-group-head">
                        <span>Read-only tools</span>
                        <select
                          className="pg-perm-select"
                          value={
                            connDetail.read_only_tools.every((t) => (connDetail.permissions[t.name] || 'allow') === 'allow')
                              ? 'allow'
                              : connDetail.read_only_tools.every((t) => connDetail.permissions[t.name] === 'deny')
                                ? 'deny'
                                : 'ask'
                          }
                          onChange={(e) => void setGroupPermissions(connDetail.read_only_tools, e.target.value as PermChoice)}
                        >
                          <option value="allow">Always allow</option>
                          <option value="ask">Needs approval</option>
                          <option value="deny">Blocked</option>
                        </select>
                      </div>
                      <div className="pg-perm-card">
                        {connDetail.read_only_tools.map((t) => {
                          const cur = connDetail.permissions[t.name] || 'allow';
                          return (
                            <div key={t.name} className="pg-perm-row">
                              <div className="pg-perm-label">{t.label}</div>
                              <div className="pg-perm-desc" title={t.desc}>{t.desc}</div>
                              <div className="pg-perm-seg">
                                <button
                                  type="button"
                                  className={`pg-perm-btn${cur === 'allow' ? ' active allow' : ''}`}
                                  title="Always allow"
                                  onClick={() => void setToolPermission(t.name, 'allow')}
                                >
                                  <Check size={13} />
                                </button>
                                <button
                                  type="button"
                                  className={`pg-perm-btn${cur === 'ask' ? ' active ask' : ''}`}
                                  title="Needs approval"
                                  onClick={() => void setToolPermission(t.name, 'ask')}
                                >
                                  <Hand size={13} />
                                </button>
                                <button
                                  type="button"
                                  className={`pg-perm-btn${cur === 'deny' ? ' active deny' : ''}`}
                                  title="Blocked"
                                  onClick={() => void setToolPermission(t.name, 'deny')}
                                >
                                  <Ban size={13} />
                                </button>
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  )}

                  {connDetail.write_delete_tools.length > 0 && (
                    <div className="pg-perm-group">
                      <div className="pg-perm-group-head">
                        <span>Write/delete tools</span>
                        <select
                          className="pg-perm-select"
                          value={
                            connDetail.write_delete_tools.every((t) => connDetail.permissions[t.name] === 'allow')
                              ? 'allow'
                              : connDetail.write_delete_tools.every((t) => connDetail.permissions[t.name] === 'deny')
                                ? 'deny'
                                : 'ask'
                          }
                          onChange={(e) => void setGroupPermissions(connDetail.write_delete_tools, e.target.value as PermChoice)}
                        >
                          <option value="ask">Needs approval</option>
                          <option value="allow">Always allow</option>
                          <option value="deny">Blocked</option>
                        </select>
                      </div>
                      <div className="pg-perm-card">
                        {connDetail.write_delete_tools.map((t) => {
                          const cur = connDetail.permissions[t.name] || 'ask';
                          return (
                            <div key={t.name} className="pg-perm-row">
                              <div className="pg-perm-label">{t.label}</div>
                              <div className="pg-perm-desc" title={t.desc}>{t.desc}</div>
                              <div className="pg-perm-seg">
                                <button
                                  type="button"
                                  className={`pg-perm-btn${cur === 'allow' ? ' active allow' : ''}`}
                                  title="Always allow"
                                  onClick={() => void setToolPermission(t.name, 'allow')}
                                >
                                  <Check size={13} />
                                </button>
                                <button
                                  type="button"
                                  className={`pg-perm-btn${cur === 'ask' ? ' active ask' : ''}`}
                                  title="Needs approval"
                                  onClick={() => void setToolPermission(t.name, 'ask')}
                                >
                                  <Hand size={13} />
                                </button>
                                <button
                                  type="button"
                                  className={`pg-perm-btn${cur === 'deny' ? ' active deny' : ''}`}
                                  title="Blocked"
                                  onClick={() => void setToolPermission(t.name, 'deny')}
                                >
                                  <Ban size={13} />
                                </button>
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>
          </>
        ) : inspect ? (
          <>
            <div className="pg-detail-topbar">
              <button type="button" className="pg-back-btn" onClick={() => setInspect(null)}>
                <ArrowLeft size={15} />
                <span>Plugins</span>
              </button>
              <button type="button" className="pg-icon-btn" title="Close" onClick={onClose} aria-label="Close">
                <X size={16} />
              </button>
            </div>

            <div className="pg-detail-hero">
              <LogoBadge name={inspect.name} githubSource={inspect.source} />
              <div className="pg-item-meta">
                <div className="pg-item-title-row">
                  <h1 className="pg-detail-title">{inspect.name}</h1>
                  {inspect.slash_name && <code className="pg-slash-badge">{inspect.slash_name}</code>}
                </div>
                <div className="pg-item-sub">
                  {inspect.source || (inspect.plugin ? `Plugin: ${inspect.plugin}` : inspect.root)}
                </div>
              </div>
            </div>

            <div className="pg-detail-tabs">
              <button
                type="button"
                className={`pg-detail-tab${inspectTab === 'overview' ? ' active' : ''}`}
                onClick={() => setInspectTab('overview')}
              >
                Overview
              </button>
              <button
                type="button"
                className={`pg-detail-tab${inspectTab === 'files' ? ' active' : ''}`}
                onClick={() => setInspectTab('files')}
              >
                Files · {inspect.files.length}
              </button>
            </div>

            <div className="pg-scroll">
              {inspectTab === 'overview' ? (
                <div className="pg-detail-overview">
                  {inspect.description && (
                    <p className="pg-detail-desc">{inspect.description}</p>
                  )}

                  <div className="pg-detail-card">
                    <div className="pg-detail-card-row">
                      <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                        <FileText size={15} style={{ color: 'var(--text-muted)' }} />
                        <span className="pg-item-name">{inspect.entry_file || inspect.active_file || 'SKILL.md'}</span>
                      </div>
                      {inspect.active_file && (
                        <button
                          type="button"
                          className="pg-file-link"
                          onClick={() => setInspectTab('files')}
                        >
                          {inspect.active_file}
                        </button>
                      )}
                    </div>
                    {inspect.skills && inspect.skills.length > 0 && (
                      <div className="pg-detail-skills-list">
                        {inspect.skills.map((sn) => (
                          <button
                            key={sn}
                            type="button"
                            className="pg-detail-skill-row"
                            onClick={() => void openInspect('skill', sn, undefined, 'overview')}
                          >
                            <span>{sn}</span>
                            <ChevronRight size={14} />
                          </button>
                        ))}
                      </div>
                    )}
                  </div>

                  {inspect.content && (
                    <div className="pg-detail-md">
                      {renderSimpleMarkdown(inspect.content)}
                    </div>
                  )}
                </div>
              ) : (
                <div className="pg-files-split">
                  <div className="pg-files-tree">
                    {inspect.files.map((f) => (
                      <button
                        key={f}
                        type="button"
                        className={`pg-file-item${inspect.active_file === f ? ' active' : ''}`}
                        onClick={() => void openInspect(inspect.kind, inspect.name, f, 'files')}
                      >
                        <FileText size={13} />
                        <span>{f}</span>
                      </button>
                    ))}
                  </div>
                  <div className="pg-files-viewer">
                    <div className="pg-files-viewer-head">
                      <code>/{inspect.active_file}</code>
                      <div className="pg-tabs">
                        <button
                          type="button"
                          className={`pg-tab${inspectViewMode === 'preview' ? ' active' : ''}`}
                          onClick={() => setInspectViewMode('preview')}
                          title="Rendered view"
                        >
                          <Eye size={13} />
                        </button>
                        <button
                          type="button"
                          className={`pg-tab${inspectViewMode === 'code' ? ' active' : ''}`}
                          onClick={() => setInspectViewMode('code')}
                          title="Raw source"
                        >
                          <Code2 size={13} />
                        </button>
                      </div>
                    </div>
                    <div className="pg-files-viewer-body">
                      {inspectLoading ? (
                        <div className="pg-empty-hint">Loading...</div>
                      ) : inspectViewMode === 'preview' && /\.(md|markdown)$/i.test(inspect.active_file) ? (
                        renderSimpleMarkdown(inspect.content)
                      ) : (
                        <pre className="pg-md-pre">{inspect.content}</pre>
                      )}
                    </div>
                  </div>
                </div>
              )}
            </div>
          </>
        ) : (
        <>
        <header className="pg-header">
          <h1 className="pg-title">Plugins</h1>
          <button type="button" className="pg-icon-btn" title="Close" onClick={onClose} aria-label="Close">
            <X size={16} />
          </button>
        </header>

        <div className="pg-toolbar">
          <div className="pg-search-wrap">
            <Search size={14} className="pg-search-ico" />
            <input
              className="pg-search-input"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search connectors, plugins, skills..."
            />
          </div>

          <div className="pg-tabs" role="tablist">
            {(['all', 'connectors', 'skills'] as TabKind[]).map((k) => (
              <button
                key={k}
                type="button"
                role="tab"
                aria-selected={tab === k}
                className={`pg-tab${tab === k ? ' active' : ''}`}
                onClick={() => setTab(k)}
              >
                {k === 'all' ? 'All' : k === 'connectors' ? (
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                    Connectors <span className="pg-beta-pill">Beta</span>
                  </span>
                ) : 'Skills'}
              </button>
            ))}
          </div>

          <button
            type="button"
            className={`pg-filter-btn${activeOnly ? ' active' : ''}`}
            title={activeOnly ? 'Showing active only' : 'Filter active only'}
            onClick={() => setActiveOnly((v) => !v)}
          >
            <SlidersHorizontal size={14} />
          </button>

          <div className="pg-add-anchor" ref={addMenuRef}>
            <button
              type="button"
              className="pg-add-btn"
              onClick={() => setAddOpen((v) => !v)}
              aria-expanded={addOpen}
            >
              <span>Add</span>
              <ChevronDown size={13} />
            </button>
            {addOpen && (
              <div className="pg-add-menu" role="menu">
                <button
                  type="button"
                  role="menuitem"
                  className="pg-add-item"
                  onClick={() => { setAddOpen(false); setPluginSrc(''); setDialog('upload'); }}
                >
                  <Upload size={14} />
                  <span>Upload plugin</span>
                </button>
                <button
                  type="button"
                  role="menuitem"
                  className="pg-add-item"
                  onClick={() => { setAddOpen(false); openConnectorDialog({}); }}
                >
                  <Link2 size={14} />
                  <span>Add custom connector</span>
                </button>
                <button
                  type="button"
                  role="menuitem"
                  className="pg-add-item"
                  onClick={() => { setAddOpen(false); setDialog('account'); }}
                >
                  <UserPlus size={14} />
                  <span>Add another account</span>
                </button>
                <div className="pg-add-sep" />
                <button
                  type="button"
                  role="menuitem"
                  className="pg-add-item"
                  onClick={() => {
                    setAddOpen(false);
                    setNewPluginName('');
                    setNewPluginDesc('');
                    setNewPluginBody('');
                    setDialog('create');
                  }}
                >
                  <PenTool size={14} />
                  <span>Create a plugin</span>
                </button>
                <div className="pg-add-sep" />
                <button
                  type="button"
                  role="menuitem"
                  className="pg-add-item"
                  onClick={() => { setAddOpen(false); setMpSource(''); setDialog('marketplace'); }}
                >
                  <Globe size={14} />
                  <span>Add marketplace</span>
                </button>
              </div>
            )}
          </div>
        </div>

        <div className="pg-scroll">
          {/* Connectors & MCPs (Beta) */}
          {(tab === 'all' || tab === 'connectors') && (
            <section className="pg-section">
              <div className="pg-section-head">
                <h2 style={{ display: 'inline-flex', alignItems: 'center', gap: 7 }}>
                  <span>Connectors &amp; MCPs</span>
                  <span className="pg-beta-pill">Beta</span>
                </h2>
                <button type="button" className="pg-show-all" onClick={() => openConnectorDialog({})}>
                  + Add connector
                </button>
              </div>

              <div className="pg-your-list">
                {connectorRows.length === 0 && standaloneMcpRows.length === 0 && (
                  <div className="pg-empty-hint">
                    No connectors or MCP servers added yet. Use + Add connector or /connector in chat.
                  </div>
                )}
                {connectorRows.map((c) => {
                  const rowId = `conn:${c.id}`;
                  return (
                    <div
                      key={rowId}
                      className="pg-your-row pg-row-clickable"
                      onClick={() => void openConnectorDetail(c.id)}
                    >
                      <div className="pg-your-left">
                        <LogoBadge name={c.name} url={c.url} logoUrl={c.logo_url} />
                        <div className="pg-item-meta">
                          <div className="pg-item-title-row">
                            <span className="pg-item-name">{c.name}</span>
                            {c.verified && <BadgeCheck size={14} className="pg-verified" />}
                            {c.status === 'expired' && <span className="pg-expired-pill">Sign-in expired</span>}
                            {c.status === 'connected' && <span className="pg-installed-pill">Connected</span>}
                          </div>
                          <div className="pg-item-sub">
                            {c.vendor}
                            {c.tagline ? ` · ${c.tagline}` : c.account_label ? ` · ${c.account_label}` : ''}
                          </div>
                        </div>
                      </div>

                      <div className="pg-your-actions" onClick={(e) => e.stopPropagation()} onMouseDown={(e) => e.stopPropagation()}>
                        {c.status === 'connected' ? (
                          <span className="pg-added-status" style={{ fontSize: 12 }}>
                            <Check size={13} /> Added
                          </span>
                        ) : (
                          <button
                            type="button"
                            className="pg-reconnect-btn"
                            onClick={() => {
                              if (c.id === 'gmail' || c.id.startsWith('gmail-')) {
                                void startGoogleConnect(c.id);
                              } else {
                                openConnectorDialog({
                                  id: c.id,
                                  name: c.name,
                                  vendor: c.vendor,
                                  url: c.url,
                                  account: c.account_label,
                                });
                              }
                            }}
                          >
                            {c.status === 'expired' ? 'Reconnect' : 'Connect'}
                          </button>
                        )}
                        <ChevronRight size={15} style={{ color: 'var(--text-dim)' }} />
                      </div>
                    </div>
                  );
                })}

                {standaloneMcpRows.map((m) => (
                  <div key={`mcp:${m.name}`} className="pg-your-row">
                    <div className="pg-your-left">
                      <LogoBadge name={m.name} />
                      <div className="pg-item-meta">
                        <div className="pg-item-title-row">
                          <span className="pg-item-name">{m.name}</span>
                          <span className="pg-muted-pill">MCP · {m.transport}</span>
                        </div>
                        <div className="pg-item-sub">Configured MCP server</div>
                      </div>
                    </div>
                    <button
                      type="button"
                      className={`pill-btn${m.enabled ? ' green' : ''}`}
                      onClick={async () => {
                        await api.toggleMcp(m.name, !m.enabled);
                        await load();
                        onChanged?.();
                        onToast(`${m.name}: ${!m.enabled ? 'ON' : 'OFF'}`, 'ok');
                      }}
                    >
                      {m.enabled ? 'ON' : 'OFF'}
                    </button>
                  </div>
                ))}
              </div>
            </section>
          )}

          {/* Installed Plugins */}
          {(tab === 'all' || tab === 'skills') && (
            <section className="pg-section">
              <div className="pg-section-head">
                <h2>Installed plugins</h2>
                <button type="button" className="pg-show-all" onClick={() => { setPluginSrc(''); setDialog('upload'); }}>
                  + Install plugin
                </button>
              </div>

              {pluginRows.length === 0 ? (
                <div className="pg-empty-hint">
                  No external plugins installed yet. Use Add → Upload plugin or Create a plugin.
                </div>
              ) : (
                <div className="pg-your-list">
                  {pluginRows.map((p) => {
                    const rowId = `plug:${p.name}`;
                    return (
                      <div key={rowId} className="pg-your-row pg-row-clickable" onClick={() => void openInspect('plugin', p.name)}>
                        <div className="pg-your-left">
                          <LogoBadge name={p.name} githubSource={p.source} />
                          <div className="pg-item-meta">
                            <div className="pg-item-title-row">
                              <span className="pg-item-name">{p.name}</span>
                              <span className={p.enabled ? 'pg-installed-pill' : 'pg-muted-pill'}>
                                {p.enabled ? 'Enabled' : 'Disabled'}
                              </span>
                            </div>
                            <div className="pg-item-sub">
                              {p.format} · {p.skills.length} skill{p.skills.length === 1 ? '' : 's'} · {p.mcp_servers.length} MCP
                            </div>
                          </div>
                        </div>
                        <div className="pg-your-actions" onClick={(e) => e.stopPropagation()} onMouseDown={(e) => e.stopPropagation()}>
                          <button
                            type="button"
                            className={`pill-btn${p.enabled ? ' green' : ''}`}
                            onClick={async () => {
                              await api.togglePlugin(p.name, !p.enabled);
                              await load();
                              onChanged?.();
                              onToast(`${p.name}: ${!p.enabled ? 'ON' : 'OFF'}`, 'ok');
                            }}
                          >
                            {p.enabled ? 'ON' : 'OFF'}
                          </button>
                          <div style={{ position: 'relative' }}>
                            <button
                              type="button"
                              className="pg-icon-btn"
                              aria-label={`Actions for ${p.name}`}
                              onClick={() => setActiveMenuId((cur) => (cur === rowId ? null : rowId))}
                            >
                              <MoreHorizontal size={15} />
                            </button>
                            {activeMenuId === rowId && (
                              <div className="pg-row-menu" role="menu">
                                <button
                                  type="button"
                                  className="pg-add-item danger"
                                  onClick={async () => {
                                    setActiveMenuId(null);
                                    await api.removePlugin(p.name);
                                    await load();
                                    onChanged?.();
                                    onToast(`Removed ${p.name}`, 'info');
                                  }}
                                >
                                  Remove
                                </button>
                              </div>
                            )}
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </section>
          )}

          {/* Real Skills */}
          {(tab === 'all' || tab === 'skills') && (
            <section className="pg-section">
              <div className="pg-section-head">
                <h2>Skills ({skillRows.length})</h2>
              </div>

              {skillRows.length === 0 ? (
                <div className="pg-empty-hint">No skills matched your filter.</div>
              ) : (
                <div className="pg-your-list">
                  {skillRows.map((sk) => (
                    <div
                      key={sk.path || sk.slash_name}
                      className="pg-your-row pg-row-clickable"
                      title={sk.path}
                      onClick={() => void openInspect('skill', sk.name)}
                    >
                      <div className="pg-your-left">
                        <LogoBadge name={sk.name} />
                        <div className="pg-item-meta">
                          <div className="pg-item-title-row">
                            <span className="pg-item-name">{sk.name}</span>
                            <code className="pg-slash-badge">{sk.slash_name}</code>
                            <span className="pg-muted-pill">
                              {sk.source === 'builtin' ? 'Built-in' : sk.source === 'plugin' ? `Plugin: ${sk.plugin}` : 'Local'}
                            </span>
                          </div>
                          <div className="pg-item-desc">
                            {sk.description || sk.path}
                          </div>
                        </div>
                      </div>
                      <ChevronRight size={15} style={{ color: 'var(--text-dim)', flexShrink: 0 }} />
                    </div>
                  ))}
                </div>
              )}
            </section>
          )}

          {/* Marketplaces (only if added) */}
          {data && data.marketplaces.length > 0 && (
            <section className="pg-section">
              <div className="pg-section-head">
                <h2>Marketplaces ({data.marketplaces.length})</h2>
              </div>
              <div className="pg-your-list">
                {data.marketplaces.map((mp) => (
                  <div key={mp.name} className="pg-your-row">
                    <div className="pg-your-left">
                      <LogoBadge name={mp.name} githubSource={mp.source} />
                      <div className="pg-item-meta">
                        <div className="pg-item-name">{mp.name}</div>
                        <div className="pg-item-sub">{mp.source}</div>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </section>
          )}
        </div>
        </>
        )}

        {/* Tools for <Connector> Modal */}
        {toolsModalOpen && connDetail && (
          <div className="pg-submodal-backdrop" onClick={() => setToolsModalOpen(false)}>
            <div className="pg-submodal pg-tools-modal" onClick={(e) => e.stopPropagation()}>
              <div className="pg-submodal-head">
                <h3>Tools for {connDetail.name}</h3>
                <button type="button" className="pg-icon-btn" onClick={() => setToolsModalOpen(false)}>
                  <X size={15} />
                </button>
              </div>
              <div className="pg-search-wrap" style={{ marginBottom: 14, flex: 'none' }}>
                <Search size={14} className="pg-search-ico" />
                <input
                  className="pg-search-input"
                  value={toolsQuery}
                  onChange={(e) => setToolsQuery(e.target.value)}
                  placeholder="Search tools"
                />
              </div>
              <div className="pg-tools-scroll">
                {connDetail.read_only_tools.length > 0 && (
                  <div style={{ marginBottom: 16 }}>
                    <div className="pg-tools-group-title">Read-only tools</div>
                    <div className="pg-tools-2col">
                      {connDetail.read_only_tools
                        .filter((t) => !toolsQuery.trim() || t.name.toLowerCase().includes(toolsQuery.trim().toLowerCase()))
                        .map((t) => (
                          <div key={t.name} className="pg-tool-name" title={t.desc}>{t.name}</div>
                        ))}
                    </div>
                  </div>
                )}
                {connDetail.write_delete_tools.length > 0 && (
                  <div>
                    <div className="pg-tools-group-title">Write/delete tools</div>
                    <div className="pg-tools-2col">
                      {connDetail.write_delete_tools
                        .filter((t) => !toolsQuery.trim() || t.name.toLowerCase().includes(toolsQuery.trim().toLowerCase()))
                        .map((t) => (
                          <div key={t.name} className="pg-tool-name" title={t.desc}>{t.name}</div>
                        ))}
                    </div>
                  </div>
                )}
              </div>
              <div className="pg-submodal-actions" style={{ marginTop: 14 }}>
                <button
                  type="button"
                  className="pg-reconnect-btn"
                  onClick={() => {
                    setToolsModalOpen(false);
                    setConnTab('permissions');
                  }}
                >
                  Manage permissions
                </button>
                <button
                  type="button"
                  className="pg-add-btn"
                  onClick={() => setToolsModalOpen(false)}
                >
                  Done
                </button>
              </div>
            </div>
          </div>
        )}

        {/* Sub-dialogs for Add menu */}
        {dialog && (
          <div className="pg-submodal-backdrop" onClick={() => setDialog(null)}>
            <div className="pg-submodal" onClick={(e) => e.stopPropagation()}>
              <div className="pg-submodal-head">
                <h3>
                  {dialog === 'google_oauth'
                    ? 'Sign in with Google'
                    : dialog === 'connector'
                    ? (connName ? `Connect ${connName}` : 'Add custom connector')
                    : dialog === 'upload'
                      ? 'Upload plugin'
                      : dialog === 'account'
                        ? 'Add another account'
                        : dialog === 'create'
                          ? 'Create a plugin'
                          : 'Add marketplace'}
                </h3>
                <button type="button" className="pg-icon-btn" onClick={() => setDialog(null)}>
                  <X size={15} />
                </button>
              </div>

              {dialog === 'google_oauth' && (
                <div className="pg-submodal-body">
                  <div className="pg-item-sub" style={{ fontSize: 12.5, color: 'var(--text-muted)' }}>
                    Enter your Google Cloud Desktop OAuth Client ID once to redirect to Google Sign-In (`accounts.google.com`). It is saved locally in `~/.zeroharness/.env`.
                  </div>
                  <label className="pg-field">
                    <span>Google OAuth Client ID</span>
                    <input
                      className="field-input"
                      value={googleClientId}
                      onChange={(e) => setGoogleClientId(e.target.value)}
                      placeholder="1234567890-xxxx.apps.googleusercontent.com"
                    />
                  </label>
                  <label className="pg-field">
                    <span>Google OAuth Client Secret (optional for Desktop apps)</span>
                    <input
                      className="field-input"
                      type="password"
                      value={googleClientSecret}
                      onChange={(e) => setGoogleClientSecret(e.target.value)}
                      placeholder="GOCSPX-..."
                    />
                  </label>
                  <div className="pg-submodal-actions" style={{ justifyContent: 'space-between' }}>
                    <button
                      type="button"
                      className="pg-show-all"
                      onClick={() =>
                        openConnectorDialog({
                          id: oauthTargetId,
                          name: 'Gmail',
                          vendor: 'By Google',
                          url: 'https://gmailmcp.googleapis.com/mcp/v1',
                        })
                      }
                    >
                      Use manual token instead
                    </button>
                    <div style={{ display: 'flex', gap: 8 }}>
                      <button type="button" className="pill-btn" onClick={() => setDialog(null)}>Cancel</button>
                      <button
                        type="button"
                        className="pill-btn accent"
                        disabled={!googleClientId.trim() || oauthBusy}
                        onClick={() => void startGoogleConnect(oauthTargetId, googleClientId.trim(), googleClientSecret.trim())}
                      >
                        Continue with Google
                      </button>
                    </div>
                  </div>
                </div>
              )}

              {dialog === 'connector' && (
                <div className="pg-submodal-body">
                  <label className="pg-field">
                    <span>Name</span>
                    <input className="field-input" value={connName} onChange={(e) => setConnName(e.target.value)} placeholder="e.g. Gmail or Linear" />
                  </label>
                  <label className="pg-field">
                    <span>Remote MCP Server URL</span>
                    <input className="field-input" value={connUrl} onChange={(e) => setConnUrl(e.target.value)} placeholder="https://example.com/mcp" />
                  </label>
                  <label className="pg-field">
                    <span>Account / Email label (optional)</span>
                    <input className="field-input" value={connAccount} onChange={(e) => setConnAccount(e.target.value)} placeholder="you@gmail.com" />
                  </label>
                  <label className="pg-field">
                    <span>OAuth / Bearer Token (optional)</span>
                    <input className="field-input" type="password" value={connToken} onChange={(e) => setConnToken(e.target.value)} placeholder="Saved securely in ~/.zeroharness/.env" />
                  </label>
                  <div className="pg-submodal-actions">
                    <button type="button" className="pill-btn" onClick={() => setDialog(null)}>Cancel</button>
                    <button
                      type="button"
                      className="pill-btn accent"
                      onClick={async () => {
                        try {
                          const cid = connId || undefined;
                          await api.connectConnector({
                            id: cid,
                            name: connName.trim(),
                            url: connUrl.trim(),
                            vendor: connVendor.trim() || 'Custom connector',
                            token: connToken.trim(),
                            account_label: connAccount.trim(),
                          });
                          setDialog(null);
                          await load();
                          if (connDetail && (cid === connDetail.id || !cid)) {
                            await openConnectorDetail(connDetail.id, connTab);
                          }
                          onChanged?.();
                          onToast(`Connected ${connName || connId}`, 'ok');
                        } catch (e) {
                          onToast(String(e), 'err');
                        }
                      }}
                    >
                      Connect
                    </button>
                  </div>
                </div>
              )}

              {dialog === 'account' && (
                <div className="pg-submodal-body">
                  {connectorRows.length > 0 ? (
                    <>
                      <div className="pg-empty-hint" style={{ padding: 0 }}>
                        Choose a connector to add another account:
                      </div>
                      <div className="pg-account-pick-list">
                        {connectorRows.map((c) => (
                          <button
                            key={c.id}
                            type="button"
                            className="pg-popular-card"
                            onClick={() =>
                              openConnectorDialog({
                                id: `${c.id}-${Date.now().toString().slice(-4)}`,
                                name: c.name,
                                vendor: c.vendor,
                                url: c.url,
                              })
                            }
                          >
                            <LogoBadge name={c.name} url={c.url} logoUrl={c.logo_url} />
                            <div className="pg-item-meta">
                              <div className="pg-item-name">{c.name}</div>
                              <div className="pg-item-sub">{c.url}</div>
                            </div>
                          </button>
                        ))}
                      </div>
                    </>
                  ) : (
                    <div className="pg-submodal-body">
                      <div className="pg-empty-hint" style={{ padding: 0 }}>
                        No connectors configured yet. Add a custom connector first.
                      </div>
                      <div className="pg-submodal-actions">
                        <button type="button" className="pill-btn accent" onClick={() => openConnectorDialog({})}>
                          Add custom connector
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              )}

              {dialog === 'upload' && (
                <div className="pg-submodal-body">
                  <label className="pg-field">
                    <span>GitHub URL, owner/repo, or local plugin folder path</span>
                    <input
                      className="field-input"
                      value={pluginSrc}
                      onChange={(e) => setPluginSrc(e.target.value)}
                      placeholder="https://github.com/owner/plugin-repo or C:\path\to\plugin"
                    />
                  </label>
                  <div className="pg-submodal-actions">
                    <button type="button" className="pill-btn" onClick={() => setDialog(null)}>Cancel</button>
                    <button
                      type="button"
                      className="pill-btn accent"
                      onClick={async () => {
                        if (!pluginSrc.trim()) return;
                        try {
                          await api.installPlugin(pluginSrc.trim());
                          setDialog(null);
                          await load();
                          onChanged?.();
                          onToast('Plugin installed', 'ok');
                        } catch (e) {
                          onToast(String(e), 'err');
                        }
                      }}
                    >
                      Install
                    </button>
                  </div>
                </div>
              )}

              {dialog === 'create' && (
                <div className="pg-submodal-body">
                  <label className="pg-field">
                    <span>Plugin name</span>
                    <input className="field-input" value={newPluginName} onChange={(e) => setNewPluginName(e.target.value)} placeholder="e.g. deploy-helper" />
                  </label>
                  <label className="pg-field">
                    <span>Description</span>
                    <input className="field-input" value={newPluginDesc} onChange={(e) => setNewPluginDesc(e.target.value)} placeholder="What this plugin does..." />
                  </label>
                  <label className="pg-field">
                    <span>Skill instructions (SKILL.md)</span>
                    <textarea
                      className="field-input"
                      rows={4}
                      value={newPluginBody}
                      onChange={(e) => setNewPluginBody(e.target.value)}
                      placeholder="Steps, rules, and tools for this plugin..."
                    />
                  </label>
                  <div className="pg-submodal-actions">
                    <button type="button" className="pill-btn" onClick={() => setDialog(null)}>Cancel</button>
                    <button
                      type="button"
                      className="pill-btn accent"
                      onClick={async () => {
                        try {
                          await api.createPlugin({
                            name: newPluginName.trim(),
                            description: newPluginDesc.trim(),
                            instructions: newPluginBody.trim(),
                          });
                          setDialog(null);
                          await load();
                          onChanged?.();
                          onToast(`Created ${newPluginName.trim()}`, 'ok');
                        } catch (e) {
                          onToast(String(e), 'err');
                        }
                      }}
                    >
                      <Plus size={13} /> Create
                    </button>
                  </div>
                </div>
              )}

              {dialog === 'marketplace' && (
                <div className="pg-submodal-body">
                  <label className="pg-field">
                    <span>Marketplace GitHub URL or local path</span>
                    <input className="field-input" value={mpSource} onChange={(e) => setMpSource(e.target.value)} placeholder="https://github.com/owner/marketplace" />
                  </label>
                  <div className="pg-submodal-actions">
                    <button type="button" className="pill-btn" onClick={() => setDialog(null)}>Cancel</button>
                    <button
                      type="button"
                      className="pill-btn accent"
                      onClick={async () => {
                        if (!mpSource.trim()) return;
                        try {
                          await api.addMarketplace(mpSource.trim());
                          setDialog(null);
                          await load();
                          onToast('Marketplace added', 'ok');
                        } catch (e) {
                          onToast(String(e), 'err');
                        }
                      }}
                    >
                      Add Marketplace
                    </button>
                  </div>
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

// Copyright (c) 2026 TrixSec - MIT License
// File: web-app/src/components/SettingsModal.tsx - Two-pane tabbed Settings dialog with search and toast callbacks.

import { useEffect, useState } from 'react';
import type { HarnessApi, SettingsData } from '../api';

export type ModalView = null | 'settings' | 'workspace' | 'models' | 'providers' | 'provider_config' | 'extensions' | 'automations';

const NAV_TABS: Array<{ id: Exclude<ModalView, null | 'provider_config'>; label: string }> = [
  { id: 'settings', label: 'General' },
  { id: 'workspace', label: 'Workspace' },
  { id: 'models', label: 'Models' },
  { id: 'providers', label: 'Providers' },
  { id: 'extensions', label: 'Plugins & MCPs' },
  { id: 'automations', label: 'Automations' },
];

export function SettingsModal({
  view,
  api,
  sessionId,
  onNavigate,
  onOpenProvidersPage,
  onSettingsChanged,
  onToast,
}: {
  view: ModalView;
  api: HarnessApi;
  sessionId?: string;
  onNavigate: (v: ModalView) => void;
  onOpenProvidersPage?: () => void;
  onSettingsChanged: () => Promise<void>;
  onToast: (text: string, kind?: 'ok' | 'err' | 'info') => void;
}) {
  const [settings, setSettings] = useState<SettingsData | null>(null);
  const [models, setModels] = useState<Array<{ provider_name: string; model_id: string; model: string; context_window: number; active: boolean }>>([]);
  const [modelFilter, setModelFilter] = useState('');
  const [providers, setProviders] = useState<string[]>([]);
  const [totalProviders, setTotalProviders] = useState(0);
  const [configured, setConfigured] = useState<Set<string>>(new Set());
  const [provFilter, setProvFilter] = useState('');
  const [cfgProv, setCfgProv] = useState<{ id: string; name: string; base_url: string; env: string[]; transport: string; has_api_key: boolean; models: string[] } | null>(null);
  const [cfgModel, setCfgModel] = useState('');
  const [cfgModelFilter, setCfgModelFilter] = useState('');
  const [cfgKey, setCfgKey] = useState('');
  const [loadingModels, setLoadingModels] = useState(false);
  const [installingMirage, setInstallingMirage] = useState(false);
  const [installingTinyAsr, setInstallingTinyAsr] = useState(false);
  const [wsInput, setWsInput] = useState('');
  const [wsRecent, setWsRecent] = useState<string[]>([]);
  const [wsBrowse, setWsBrowse] = useState<{ current: string; parent: string; shortcuts: Array<{ name: string; path: string }>; dirs: Array<{ name: string; path: string }> } | null>(null);
  const [exts, setExts] = useState<{
    plugins: Array<{ name: string; format: string; enabled: boolean; skills: string[]; mcp_servers: string[] }>;
    mcps: Array<{ name: string; transport: string; enabled: boolean; plugin: string }>;
  }>({ plugins: [], mcps: [] });
  const [ghUrl, setGhUrl] = useState('');
  const [autos, setAutos] = useState<Array<{ id: string; name: string; trigger: Record<string, string>; action: Record<string, string>; status: string; run_count: number; last_outcome: string }>>([]);
  const [autoName, setAutoName] = useState('');
  const [autoEvery, setAutoEvery] = useState('1h');
  const [autoPrompt, setAutoPrompt] = useState('');

  useEffect(() => {
    if (!view) return;
    if (view === 'settings') api.settings().then(setSettings).catch((e) => onToast(String(e), 'err'));
    if (view === 'workspace') {
      api.workspace().then((w) => {
        setWsInput(w.workspace_root || '');
        setWsRecent(w.recent || []);
        return api.browseWorkspace(w.workspace_root || '');
      }).then(setWsBrowse).catch((e) => onToast(String(e), 'err'));
    }
    if (view === 'models') {
      setLoadingModels(true);
      api.models(modelFilter)
        .then((d) => setModels(d.models || []))
        .catch((e) => onToast(String(e), 'err'))
        .finally(() => setLoadingModels(false));
    }
    if (view === 'providers') {
      api.providers(provFilter).then((d) => {
        setProviders(d.providers || []);
        setTotalProviders(d.total || (d.providers || []).length);
        setConfigured(new Set(d.configured || []));
      }).catch((e) => onToast(String(e), 'err'));
    }
    if (view === 'extensions') api.extensions().then(setExts).catch((e) => onToast(String(e), 'err'));
    if (view === 'automations') api.automations().then((d) => setAutos(d.data || [])).catch((e) => onToast(String(e), 'err'));
  }, [view, modelFilter, provFilter, api, onToast]);

  if (!view) return null;

  const activeNav = view === 'provider_config' ? 'providers' : view;

  return (
    <div className="modal-backdrop" onClick={(e) => { if (e.target === e.currentTarget) onNavigate(null); }}>
      <div className="modal-card modal-split">
        <nav className="modal-nav">
          <div className="modal-nav-title">Settings</div>
          {NAV_TABS.map((t) => (
            <button key={t.id} className={`modal-nav-item${activeNav === t.id ? ' active' : ''}`} onClick={() => onNavigate(t.id)}>
              {t.label}
            </button>
          ))}
        </nav>

        <div className="modal-pane">
          <div className="modal-header">
            <h2>{view === 'provider_config' ? `Configure ${cfgProv?.name ?? ''}` : NAV_TABS.find((t) => t.id === activeNav)?.label}</h2>
            <button className="icon-btn" aria-label="Close" onClick={() => onNavigate(null)}>×</button>
          </div>

          {view === 'settings' && settings && (
            <>
              <div className="setting-row">
                <div><div className="label">Flow Graph UI</div><div className="desc">Enable present_flow_graph tool &amp; interactive SVG diagrams</div></div>
                <button className={`pill-btn${settings.genui_enabled ? ' green' : ''}`} onClick={async () => {
                  const s = await api.updateSettings({ genui_enabled: !settings.genui_enabled });
                  setSettings(s); await onSettingsChanged();
                  onToast(`Flow Graph UI ${s.genui_enabled ? 'enabled' : 'disabled'}`, 'ok');
                }}>{settings.genui_enabled ? 'ON' : 'OFF'}</button>
              </div>
              <div className="setting-row">
                <div>
                  <div className="label">Mirage Pipeline {settings.mirage_installed ? <span className="badge" style={{ marginLeft: 6, color: '#10b981' }}>Installed</span> : <span className="badge" style={{ marginLeft: 6, color: '#f59e0b' }}>Not installed</span>}</div>
                  <div className="desc">Force all images through Mirage perception cache (auto-fallback on vision errors)</div>
                </div>
                <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                  {(!settings.mirage_installed || !settings.fallback_status?.pillow) && (
                    <button
                      className="pill-btn accent"
                      disabled={installingMirage}
                      onClick={async () => {
                        setInstallingMirage(true);
                        try {
                          const r = await api.installMirage();
                          setSettings((prev) => prev ? { ...prev, mirage_installed: r.mirage_installed, fallback_status: r.fallback_status } : prev);
                          await onSettingsChanged();
                          onToast(r.ok ? 'Mirage installed' : 'Mirage install failed', r.ok ? 'ok' : 'err');
                        } catch (e) {
                          onToast(String(e), 'err');
                        } finally {
                          setInstallingMirage(false);
                        }
                      }}
                    >
                      {installingMirage ? 'Installing...' : 'Install Mirage'}
                    </button>
                  )}
                  <button className={`pill-btn${settings.mirage_enabled ? ' green' : ''}`} onClick={async () => {
                    const s = await api.updateSettings({ mirage_enabled: !settings.mirage_enabled });
                    setSettings(s); await onSettingsChanged();
                    onToast(`Mirage ${s.mirage_enabled ? 'ON' : 'AUTO'}`, 'ok');
                  }}>{settings.mirage_enabled ? 'ON' : 'OFF'}</button>
                </div>
              </div>
              <div className="setting-row">
                <div>
                  <div className="label">TinyASR (Offline STT) {settings.fallback_status?.tinyasr ? <span className="badge" style={{ marginLeft: 6, color: '#10b981' }}>Installed</span> : <span className="badge" style={{ marginLeft: 6, color: '#9ca3af' }}>Not installed</span>}</div>
                  <div className="desc">32 MiB local speech-to-text fallback for /watch when videos lack captions</div>
                </div>
                {(!settings.fallback_status?.tinyasr || settings.tinyasr_update_available) && (
                  <button
                    className="pill-btn accent"
                    disabled={installingTinyAsr}
                    onClick={async () => {
                      const isUpdate = Boolean(settings.fallback_status?.tinyasr);
                      setInstallingTinyAsr(true);
                      try {
                        const r = await api.installTinyAsr(isUpdate);
                        setSettings((prev) =>
                          prev
                            ? {
                                ...prev,
                                fallback_status: r.fallback_status,
                                tinyasr_update_available: r.tinyasr_update_available,
                                tinyasr_latest_tag: r.tinyasr_latest_tag,
                              }
                            : prev,
                        );
                        await onSettingsChanged();
                        onToast(
                          r.ok ? (isUpdate ? 'TinyASR updated' : 'TinyASR installed') : (r.error || 'TinyASR setup failed'),
                          r.ok ? 'ok' : 'err',
                        );
                      } catch (e) {
                        onToast(String(e), 'err');
                      } finally {
                        setInstallingTinyAsr(false);
                      }
                    }}
                  >
                    {installingTinyAsr
                      ? (settings.fallback_status?.tinyasr ? 'Updating...' : 'Installing...')
                      : (settings.fallback_status?.tinyasr ? `Update${settings.tinyasr_latest_tag ? ` (${settings.tinyasr_latest_tag})` : ''}` : 'Install TinyASR')}
                  </button>
                )}
              </div>
              <div className="setting-row">
                <div><div className="label">Time Context</div><div className="desc">Inject current time, timezone, and elapsed duration</div></div>
                <button className={`pill-btn${settings.time_context ? ' green' : ''}`} onClick={async () => {
                  const s = await api.updateSettings({ time_context: !settings.time_context });
                  setSettings(s); await onSettingsChanged();
                  onToast(`Time context ${s.time_context ? 'ON' : 'OFF'}`, 'ok');
                }}>{settings.time_context ? 'ON' : 'OFF'}</button>
              </div>
              <div className="setting-row">
                <div><div className="label">Session Recaps</div><div className="desc">Show a brief away recap (※ recap:) after stepping away for 5 minutes</div></div>
                <button className={`pill-btn${(settings.recaps_enabled ?? true) ? ' green' : ''}`} onClick={async () => {
                  const next = !(settings.recaps_enabled ?? true);
                  const s = await api.updateSettings({ recaps_enabled: next });
                  setSettings(s); await onSettingsChanged();
                  onToast(`Session recaps ${(s.recaps_enabled ?? next) ? 'ON' : 'OFF'}`, 'ok');
                }}>{(settings.recaps_enabled ?? true) ? 'ON' : 'OFF'}</button>
              </div>
              <div className="setting-row">
                <div><div className="label">Hot Reload</div><div className="desc">Reload SOUL.md, personality.yaml, modules &amp; hot plugins live</div></div>
                <button className="pill-btn accent" onClick={async () => {
                  try {
                    const r = await api.reload(true);
                    await onSettingsChanged();
                    onToast(r.ok ? `Reloaded ${r.reloaded.length} item(s)` : 'Reload completed with errors', r.ok ? 'ok' : 'err');
                  } catch (e) {
                    onToast(String(e), 'err');
                  }
                }}>Reload</button>
              </div>
            </>
          )}

          {view === 'workspace' && (
            <>
              <div className="setting-row" style={{ gap: 8 }}>
                <input className="field-input" value={wsInput} onChange={(e) => setWsInput(e.target.value)} placeholder="Workspace directory path..." />
                <button className="pill-btn accent" onClick={async () => {
                  try {
                    const r = await api.pickWorkspace({ initial_dir: wsInput.trim() || undefined, auto_apply: true });
                    if (r.cancelled) return;
                    setWsInput(r.workspace_root);
                    setWsRecent(r.recent || []);
                    setWsBrowse(await api.browseWorkspace(r.workspace_root));
                    await onSettingsChanged();
                    onToast(`Workspace: ${r.workspace_root}`, 'ok');
                  } catch (e) {
                    onToast(String(e), 'err');
                  }
                }}>Browse…</button>
                <button className="pill-btn green" onClick={async () => {
                  if (!wsInput.trim()) return;
                  try {
                    const r = await api.setWorkspace(wsInput.trim());
                    setWsInput(r.workspace_root);
                    setWsRecent(r.recent || []);
                    setWsBrowse(await api.browseWorkspace(r.workspace_root));
                    await onSettingsChanged();
                    onToast(`Workspace: ${r.workspace_root}`, 'ok');
                  } catch (e) {
                    onToast(String(e), 'err');
                  }
                }}>Use</button>
              </div>
              {wsBrowse && (
                <div style={{ marginTop: 10 }}>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginBottom: 8 }}>
                    {wsBrowse.shortcuts.map((s) => (
                      <button key={s.path} className="pill-btn" onClick={async () => {
                        const b = await api.browseWorkspace(s.path);
                        setWsBrowse(b);
                        setWsInput(b.current);
                      }}>{s.name}</button>
                    ))}
                    {wsBrowse.parent && (
                      <button className="pill-btn" onClick={async () => {
                        const b = await api.browseWorkspace(wsBrowse.parent);
                        setWsBrowse(b);
                        setWsInput(b.current);
                      }}>↑ Up</button>
                    )}
                  </div>
                  <div className="side-empty" style={{ padding: '2px 4px 6px' }}>{wsBrowse.current}</div>
                  <div style={{ maxHeight: 210, overflowY: 'auto' }}>
                    {wsBrowse.dirs.map((d) => (
                      <div key={d.path} className="setting-row">
                        <div className="label" style={{ fontSize: 12.5 }}>{d.name}</div>
                        <div style={{ display: 'flex', gap: 6 }}>
                          <button className="pill-btn" onClick={async () => {
                            const b = await api.browseWorkspace(d.path);
                            setWsBrowse(b);
                            setWsInput(b.current);
                          }}>Open</button>
                          <button className="pill-btn accent" onClick={async () => {
                            try {
                              const r = await api.setWorkspace(d.path);
                              setWsInput(r.workspace_root);
                              setWsRecent(r.recent || []);
                              await onSettingsChanged();
                              onToast(`Workspace: ${r.workspace_root}`, 'ok');
                            } catch (e) {
                              onToast(String(e), 'err');
                            }
                          }}>Select</button>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
              {wsRecent.length > 1 && (
                <div style={{ marginTop: 12 }}>
                  <div className="side-empty" style={{ padding: '0 4px 4px' }}>Recent</div>
                  {wsRecent.map((rp) => (
                    <div key={rp} className="setting-row">
                      <div className="desc" style={{ fontFamily: 'var(--font-mono)', fontSize: 11 }}>{rp}</div>
                      <button className="pill-btn" onClick={async () => {
                        const r = await api.setWorkspace(rp);
                        setWsInput(r.workspace_root);
                        setWsRecent(r.recent || []);
                        await onSettingsChanged();
                        onToast(`Workspace: ${r.workspace_root}`, 'ok');
                      }}>Use</button>
                    </div>
                  ))}
                </div>
              )}
            </>
          )}

          {view === 'models' && (
            <>
              <div style={{ display: 'flex', gap: 8, marginBottom: 8 }}>
                <input className="field-input" value={modelFilter} onChange={(e) => setModelFilter(e.target.value)} placeholder="Filter models..." />
                <button className="pill-btn" disabled={loadingModels} onClick={async () => {
                  setLoadingModels(true);
                  try {
                    const d = await api.models(modelFilter, true);
                    setModels(d.models || []);
                    onToast(`Loaded ${(d.models || []).length} models`, 'ok');
                  } catch (e) {
                    onToast(String(e), 'err');
                  } finally {
                    setLoadingModels(false);
                  }
                }}>{loadingModels ? '...' : 'Refresh'}</button>
              </div>
              <div className="side-empty" style={{ padding: '0 4px 6px' }}>
                {loadingModels ? 'Loading models...' : `${models.length} model${models.length === 1 ? '' : 's'} available`}
              </div>
              {!loadingModels && models.length === 0 && <div className="side-empty">No configured models matched.</div>}
              {models.map((m) => (
                <button
                  key={m.model}
                  className={`setting-row setting-row-btn${m.active ? ' active' : ''}`}
                  onClick={async () => {
                    await api.updateSettings({ model: m.model, session_id: sessionId });
                    await onSettingsChanged();
                    onToast(`Switched to ${m.model_id}`, 'ok');
                    onNavigate(null);
                  }}
                >
                  <div style={{ minWidth: 0, textAlign: 'left' }}>
                    <div className="label">{m.model_id}</div>
                    <div className="desc">{m.provider_name}{m.context_window > 0 ? ` · ${Math.round(m.context_window / 1000)}k` : ''}</div>
                  </div>
                  {m.active && <span className="pill-btn green" style={{ pointerEvents: 'none' }}>Active</span>}
                </button>
              ))}
            </>
          )}

          {view === 'providers' && (
            <>
              {onOpenProvidersPage && (
                <div className="setting-row" style={{ marginBottom: 8 }}>
                  <div>
                    <div className="label">OAuth, Cloud &amp; Custom Providers</div>
                    <div className="desc">Connect GitHub Copilot / ChatGPT OAuth, custom URLs, and stage .env keys</div>
                  </div>
                  <button className="pill-btn accent" onClick={onOpenProvidersPage}>Open view →</button>
                </div>
              )}
              <input className="field-input" value={provFilter} onChange={(e) => setProvFilter(e.target.value)} placeholder={`Filter ${totalProviders || 225} providers...`} style={{ marginBottom: 8 }} />
              <div className="side-empty" style={{ padding: '0 4px 6px' }}>
                Showing {providers.length} of {totalProviders || providers.length} providers ({configured.size} configured)
              </div>
              {providers.map((pid) => (
                <div key={pid} className="setting-row">
                  <div><div className="label">{pid}</div><div className="desc">{configured.has(pid) ? 'configured' : 'unconfigured'}</div></div>
                  <button className={`pill-btn${configured.has(pid) ? ' green' : ''}`} onClick={async () => {
                    const p = await api.provider(pid);
                    setCfgProv(p); setCfgModel(p.models?.[0] || ''); setCfgModelFilter(''); setCfgKey(''); onNavigate('provider_config');
                  }}>{configured.has(pid) ? 'Edit' : 'Configure'}</button>
                </div>
              ))}
            </>
          )}

          {view === 'provider_config' && cfgProv && (
            <>
              <div className="setting-row"><div><div className="label">Endpoint</div><div className="desc">{cfgProv.base_url || '(custom)'} [{cfgProv.transport}]</div></div></div>
              <div className="setting-row">
                <div><div className="label">Model ID</div><div className="desc">Default model to activate</div></div>
                <input className="field-input" style={{ width: '55%' }} value={cfgModel} onChange={(e) => setCfgModel(e.target.value)} />
              </div>
              <div className="setting-row">
                <div><div className="label">API Key</div><div className="desc">{cfgProv.env.join(', ') || 'optional'}</div></div>
                <input className="field-input" style={{ width: '55%' }} type="password" value={cfgKey} placeholder={cfgProv.has_api_key ? 'Leave blank to keep existing key' : 'Enter API key'} onChange={(e) => setCfgKey(e.target.value)} />
              </div>
              <div className="setting-row">
                <button onClick={() => onNavigate('providers')}>Back</button>
                <button className="pill-btn green" onClick={async () => {
                  try {
                    await api.updateSettings({
                      provider: cfgProv.id,
                      model: `${cfgProv.id}:${cfgModel.trim()}`,
                      ...(cfgKey.trim() ? { api_key: cfgKey.trim() } : {}),
                    });
                    await onSettingsChanged();
                    onToast(`Activated ${cfgProv.id}:${cfgModel.trim()}`, 'ok');
                    onNavigate(null);
                  } catch (e) {
                    onToast(String(e), 'err');
                  }
                }}>Save &amp; Activate</button>
              </div>
              {cfgProv.models.length > 0 && (
                <div style={{ marginTop: 12 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                    <div className="side-empty" style={{ padding: 0 }}>Available models ({cfgProv.models.length})</div>
                    {cfgProv.has_api_key && (
                      <button className="pill-btn" onClick={async () => {
                        const p = await api.provider(cfgProv.id, true);
                        setCfgProv(p);
                        onToast(`Fetched ${p.models.length} models`, 'ok');
                      }}>Refresh</button>
                    )}
                  </div>
                  <input className="field-input" value={cfgModelFilter} onChange={(e) => setCfgModelFilter(e.target.value)} placeholder="Filter provider models..." style={{ marginBottom: 6 }} />
                  <div style={{ maxHeight: 200, overflowY: 'auto' }}>
                    {cfgProv.models
                      .filter((m) => !cfgModelFilter.trim() || m.toLowerCase().includes(cfgModelFilter.toLowerCase()))
                      .map((m) => (
                        <div key={m} className="setting-row">
                          <div className="label" style={{ fontSize: 12 }}>{m}</div>
                          <button className={`pill-btn${cfgModel === m ? ' green' : ''}`} onClick={() => setCfgModel(m)}>
                            {cfgModel === m ? 'Selected' : 'Select'}
                          </button>
                        </div>
                      ))}
                  </div>
                </div>
              )}
            </>
          )}

          {view === 'extensions' && (
            <>
              <div className="setting-row" style={{ gap: 8 }}>
                <input className="field-input" value={ghUrl} onChange={(e) => setGhUrl(e.target.value)} placeholder="https://github.com/owner/plugin-repo" />
                <button className="pill-btn accent" onClick={async () => {
                  if (!ghUrl.trim()) return;
                  try {
                    await api.installPlugin(ghUrl.trim());
                    setGhUrl('');
                    const next = await api.extensions();
                    setExts(next);
                    onToast('Plugin installed', 'ok');
                  } catch (e) {
                    onToast(String(e), 'err');
                  }
                }}>Install</button>
              </div>
              {exts.plugins.length === 0 && exts.mcps.length === 0 && <div className="side-empty" style={{ padding: '12px 6px' }}>No plugins or MCP servers installed yet.</div>}
              {exts.plugins.map((pl) => (
                <div key={pl.name} className="setting-row">
                  <div><div className="label">Plugin: {pl.name}</div><div className="desc">{pl.format} · {pl.skills.length} skills · {pl.mcp_servers.length} mcps</div></div>
                  <button className={`pill-btn${pl.enabled ? ' green' : ''}`} onClick={async () => {
                    await api.togglePlugin(pl.name, !pl.enabled);
                    setExts(await api.extensions());
                    onToast(`${pl.name}: ${!pl.enabled ? 'ON' : 'OFF'}`, 'ok');
                  }}>{pl.enabled ? 'ON' : 'OFF'}</button>
                </div>
              ))}
              {exts.mcps.map((mc) => (
                <div key={mc.name} className="setting-row">
                  <div><div className="label">MCP: {mc.name}</div><div className="desc">{mc.transport}{mc.plugin ? ` · from ${mc.plugin}` : ''}</div></div>
                  <button className={`pill-btn${mc.enabled ? ' green' : ''}`} onClick={async () => {
                    await api.toggleMcp(mc.name, !mc.enabled);
                    setExts(await api.extensions());
                    onToast(`${mc.name}: ${!mc.enabled ? 'ON' : 'OFF'}`, 'ok');
                  }}>{mc.enabled ? 'ON' : 'OFF'}</button>
                </div>
              ))}
            </>
          )}

          {view === 'automations' && (
            <>
              <div className="setting-row" style={{ flexDirection: 'column', alignItems: 'stretch', gap: 8 }}>
                <div style={{ display: 'flex', gap: 8 }}>
                  <input className="field-input" value={autoName} onChange={(e) => setAutoName(e.target.value)} placeholder="Name (e.g. Daily summary)" />
                  <input className="field-input" style={{ width: 110 }} value={autoEvery} onChange={(e) => setAutoEvery(e.target.value)} placeholder="1h / 30m" />
                </div>
                <div style={{ display: 'flex', gap: 8 }}>
                  <input className="field-input" value={autoPrompt} onChange={(e) => setAutoPrompt(e.target.value)} placeholder="Prompt to run on schedule..." />
                  <button className="pill-btn accent" onClick={async () => {
                    if (!autoPrompt.trim()) return;
                    try {
                      await api.createAutomation({
                        name: autoName.trim() || 'Automation',
                        trigger: { type: 'every', every: autoEvery.trim() || '1h' },
                        action: { type: 'prompt', prompt: autoPrompt.trim() },
                      });
                      setAutoName(''); setAutoPrompt('');
                      setAutos((await api.automations()).data || []);
                      onToast('Automation created', 'ok');
                    } catch (e) {
                      onToast(String(e), 'err');
                    }
                  }}>Create</button>
                </div>
              </div>
              {autos.length === 0 && <div className="side-empty" style={{ padding: '12px 6px' }}>No automations scheduled yet.</div>}
              {autos.map((a) => (
                <div key={a.id} className="setting-row">
                  <div>
                    <div className="label">{a.name}</div>
                    <div className="desc">{a.status} · runs: {a.run_count} · {JSON.stringify(a.trigger)}</div>
                  </div>
                  <div style={{ display: 'flex', gap: 6 }}>
                    <button className="pill-btn accent" onClick={async () => {
                      await api.runAutomation(a.id);
                      setAutos((await api.automations()).data || []);
                      onToast(`Ran ${a.name}`, 'ok');
                    }}>Run</button>
                    <button className={`pill-btn${a.status === 'active' ? ' green' : ''}`} onClick={async () => {
                      if (a.status === 'active') await api.pauseAutomation(a.id);
                      else await api.resumeAutomation(a.id);
                      setAutos((await api.automations()).data || []);
                    }}>{a.status === 'active' ? 'Pause' : 'Resume'}</button>
                    <button className="pill-btn red" onClick={async () => {
                      await api.deleteAutomation(a.id);
                      setAutos((await api.automations()).data || []);
                      onToast(`Deleted ${a.name}`, 'info');
                    }}>Del</button>
                  </div>
                </div>
              ))}
            </>
          )}
        </div>
      </div>
    </div>
  );
}

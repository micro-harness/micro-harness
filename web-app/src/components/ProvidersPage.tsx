// Copyright (c) 2026 TrixSec - MIT License
// File: web-app/src/components/ProvidersPage.tsx - Native ZeroHarness Providers workspace (OAuth, Cloud, Custom, .env).

import { useCallback, useEffect, useMemo, useState } from 'react';
import type { HarnessApi } from '../api';

type OAuthItem = Awaited<ReturnType<HarnessApi['providersDashboard']>>['oauth'][number];
type CloudItem = Awaited<ReturnType<HarnessApi['providersDashboard']>>['cloud'][number];
type CustomItem = Awaited<ReturnType<HarnessApi['providersDashboard']>>['custom'][number];

type SectionKey = 'all' | 'oauth' | 'cloud' | 'custom' | 'models';

function ProviderGlyph({ id, name }: { id: string; name: string }) {
  if (id === 'github_copilot') {
    return (
      <span className="mh-prov-glyph" aria-hidden="true">
        <svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor">
          <path d="M12 2C6.48 2 2 6.58 2 12.22c0 4.51 2.87 8.33 6.84 9.68.5.09.68-.22.68-.49 0-.24-.01-.88-.01-1.73-2.78.62-3.37-1.37-3.37-1.37-.45-1.18-1.11-1.5-1.11-1.5-.91-.64.07-.63.07-.63 1 .07 1.53 1.06 1.53 1.06.9 1.57 2.35 1.12 2.92.85.09-.67.35-1.12.64-1.38-2.22-.26-4.56-1.14-4.56-5.08 0-1.12.39-2.03 1.03-2.75-.1-.26-.45-1.3.1-2.71 0 0 .84-.28 2.75 1.05A9.38 9.38 0 0 1 12 6.84c.85 0 1.71.12 2.51.35 1.91-1.33 2.75-1.05 2.75-1.05.55 1.41.2 2.45.1 2.71.64.72 1.03 1.63 1.03 2.75 0 3.95-2.34 4.82-4.57 5.07.36.32.68.94.68 1.9 0 1.37-.01 2.48-.01 2.82 0 .27.18.59.69.49A10.22 10.22 0 0 0 22 12.22C22 6.58 17.52 2 12 2Z" />
        </svg>
      </span>
    );
  }
  if (id === 'openai_chatgpt' || id === 'openai') {
    return (
      <span className="mh-prov-glyph" aria-hidden="true">
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7">
          <path d="M12 3a4.5 4.5 0 0 1 4.1 2.6A4.5 4.5 0 0 1 19.5 10a4.5 4.5 0 0 1-1.4 3.3 4.5 4.5 0 0 1-2.1 5.6 4.5 4.5 0 0 1-4 .3 4.5 4.5 0 0 1-6.1-1.8 4.5 4.5 0 0 1-.4-3.7A4.5 4.5 0 0 1 6.9 8a4.5 4.5 0 0 1 1-4.1A4.5 4.5 0 0 1 12 3Z" />
          <circle cx="12" cy="12" r="2.5" />
        </svg>
      </span>
    );
  }
  const letters = (name || id).replace(/[^a-zA-Z0-9]/g, '').slice(0, 2).toUpperCase() || 'AI';
  return (
    <span className="mh-prov-glyph" aria-hidden="true">
      {letters}
    </span>
  );
}

export function ProvidersPage({
  api,
  activeModel,
  onSelectModel,
  onClose,
  onToast,
}: {
  api: HarnessApi;
  activeModel: string;
  onSelectModel: (modelSpec: string) => Promise<void>;
  onClose: () => void;
  onToast: (msg: string, kind?: 'ok' | 'err' | 'info') => void;
}) {
  const [section, setSection] = useState<SectionKey>('all');
  const [query, setQuery] = useState('');
  const [showAllCloud, setShowAllCloud] = useState(false);
  const [loading, setLoading] = useState(true);
  const [envPath, setEnvPath] = useState('.env');
  const [totalCatalog, setTotalCatalog] = useState(0);
  const [oauthList, setOauthList] = useState<OAuthItem[]>([]);
  const [cloudList, setCloudList] = useState<CloudItem[]>([]);
  const [customList, setCustomList] = useState<CustomItem[]>([]);

  // Staged .env edits (key -> new value; "" removes key)
  const [stagedEnv, setStagedEnv] = useState<Record<string, string>>({});
  const [editingCloudId, setEditingCloudId] = useState<string | null>(null);
  const [draftKeyInput, setDraftKeyInput] = useState('');
  const [applying, setApplying] = useState(false);

  // Models tab state
  const [modelsQuery, setModelsQuery] = useState('');
  const [modelsList, setModelsList] = useState<
    Array<{ provider: string; provider_name: string; model_id: string; model: string; context_window: number; active: boolean }>
  >([]);
  const [modelsLoading, setModelsLoading] = useState(false);

  // Custom Provider form state
  const [customName, setCustomName] = useState('');
  const [customUrl, setCustomUrl] = useState('http://127.0.0.1:11434/v1');
  const [customKey, setCustomKey] = useState('');
  const [customModels, setCustomModels] = useState('');
  const [refreshingOAuth, setRefreshingOAuth] = useState(false);

  const loadDashboard = useCallback(async () => {
    try {
      const data = await api.providersDashboard();
      setEnvPath(data.env_path || '.env');
      setTotalCatalog(data.total_catalog || 0);
      setOauthList(data.oauth || []);
      setCloudList(data.cloud || []);
      setCustomList(data.custom || []);
    } catch (err) {
      onToast(String(err), 'err');
    } finally {
      setLoading(false);
    }
  }, [api, onToast]);

  const loadModels = useCallback(
    async (refresh = false) => {
      setModelsLoading(true);
      try {
        const res = await api.models('', refresh);
        setModelsList(res.models || []);
      } catch (err) {
        onToast(String(err), 'err');
      } finally {
        setModelsLoading(false);
      }
    },
    [api, onToast],
  );

  useEffect(() => {
    void loadDashboard();
  }, [loadDashboard]);

  useEffect(() => {
    if (section === 'models') void loadModels(false);
  }, [section, loadModels]);

  // Escape closes Providers view when not editing a field
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !editingCloudId) {
        const tag = (e.target as HTMLElement | null)?.tagName;
        if (tag !== 'INPUT' && tag !== 'TEXTAREA') onClose();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [editingCloudId, onClose]);

  // Poll pending OAuth flows every 2.5s (only browser/device flows that wait externally)
  const hasPendingOAuth = useMemo(
    () => oauthList.some((p) => p.status === 'pending' && p.mode !== 'token'),
    [oauthList],
  );
  useEffect(() => {
    if (!hasPendingOAuth) return;
    const id = window.setInterval(async () => {
      try {
        const data = await api.providersDashboard();
        setOauthList(data.oauth || []);
        const justConnected = (data.oauth || []).find(
          (p) => p.status === 'connected' && oauthList.some((old) => old.id === p.id && old.status === 'pending'),
        );
        if (justConnected) {
          onToast(`Connected ${justConnected.name} (${justConnected.account_label})`, 'ok');
        }
      } catch {
        // ignore transient poll error
      }
    }, 2500);
    return () => window.clearInterval(id);
  }, [api, hasPendingOAuth, oauthList, onToast]);

  const startOAuth = async (pid: string, mode?: 'browser' | 'device') => {
    try {
      const res = await api.oauthConnect(pid, mode ? { mode } : undefined);
      const prov = res.provider as unknown as OAuthItem;
      setOauthList((prev) => prev.map((p) => (p.id === pid ? { ...p, ...prov } : p)));
      if (prov.mode === 'browser' && prov.auth_url) {
        window.open(prov.auth_url, '_blank', 'noopener,noreferrer');
        onToast(`Opened sign-in tab for ${prov.name}`, 'info');
      } else if (prov.user_code) {
        onToast(`Enter code ${prov.user_code} at ${prov.verification_url}`, 'info');
      } else if (prov.error) {
        onToast(prov.error, 'err');
      }
    } catch (err) {
      onToast(String(err), 'err');
    }
  };

  const refreshOAuth = async (pid: string) => {
    setRefreshingOAuth(true);
    try {
      const res = await api.oauthRefresh(pid);
      const prov = res.provider as unknown as OAuthItem;
      setOauthList((prev) => prev.map((p) => (p.id === pid ? { ...p, ...prov } : p)));
      if (prov.error) onToast(prov.error, 'err');
      else onToast(`Refreshed ${prov.name}`, 'ok');
    } catch (err) {
      onToast(String(err), 'err');
    } finally {
      setRefreshingOAuth(false);
    }
  };

  const disconnectOAuth = async (pid: string) => {
    try {
      const res = await api.oauthDisconnect(pid);
      const prov = res.provider as unknown as OAuthItem;
      setOauthList((prev) => prev.map((p) => (p.id === pid ? { ...p, ...prov } : p)));
      onToast('Disconnected OAuth account', 'info');
    } catch (err) {
      onToast(String(err), 'err');
    }
  };

  const stageKey = (envVar: string, val: string) => {
    setStagedEnv((prev) => ({ ...prev, [envVar]: val }));
    setEditingCloudId(null);
    setDraftKeyInput('');
  };

  const applyChanges = async () => {
    const keys = Object.keys(stagedEnv);
    if (!keys.length) return;
    setApplying(true);
    try {
      const res = await api.applyProviderEnv(stagedEnv);
      setStagedEnv({});
      await loadDashboard();
      onToast(`Saved ${res.applied_keys.length} key(s). Now select a model to start.`, 'ok');
      setSection('models');
    } catch (err) {
      onToast(String(err), 'err');
    } finally {
      setApplying(false);
    }
  };

  const handleAddCustom = async () => {
    if (!customName.trim() || !customUrl.trim()) {
      onToast('Provider name and Base URL are required', 'err');
      return;
    }
    try {
      await api.saveCustomProvider({
        name: customName.trim(),
        base_url: customUrl.trim(),
        api_key: customKey.trim(),
        models: customModels
          .split(',')
          .map((s) => s.trim())
          .filter(Boolean),
      });
      setCustomName('');
      setCustomKey('');
      setCustomModels('');
      await loadDashboard();
      onToast('Custom provider saved. Now select a model to start.', 'ok');
      setSection('models');
    } catch (err) {
      onToast(String(err), 'err');
    }
  };

  const handleDeleteCustom = async (id: string) => {
    try {
      await api.deleteCustomProvider(id);
      await loadDashboard();
      onToast(`Removed custom provider ${id}`, 'info');
    } catch (err) {
      onToast(String(err), 'err');
    }
  };

  const qLower = query.trim().toLowerCase();
  const filteredCloud = useMemo(() => {
    return cloudList.filter((c) => {
      if (!qLower) return true;
      return (
        c.name.toLowerCase().includes(qLower) ||
        c.id.toLowerCase().includes(qLower) ||
        c.env.some((e) => e.toLowerCase().includes(qLower))
      );
    });
  }, [cloudList, qLower]);

  const configuredCloud = useMemo(() => {
    return filteredCloud.filter((c) => {
      const envVar = c.env[0] || '';
      if (envVar && envVar in stagedEnv) return stagedEnv[envVar].length > 0;
      return c.configured;
    });
  }, [filteredCloud, stagedEnv]);

  const availableCloud = useMemo(() => {
    const cfgIds = new Set(configuredCloud.map((c) => c.id));
    const rest = filteredCloud.filter((c) => !cfgIds.has(c.id));
    if (qLower || showAllCloud || section === 'cloud') return rest;
    return rest.filter((c) => c.featured);
  }, [filteredCloud, configuredCloud, qLower, showAllCloud, section]);

  const connectedOAuthCount = oauthList.filter((p) => p.status === 'connected').length;
  const totalConfiguredCloud = cloudList.filter((c) => c.configured).length;
  const stagedCount = Object.keys(stagedEnv).length;

  const filteredModels = useMemo(() => {
    const mq = modelsQuery.trim().toLowerCase();
    if (!mq) return modelsList;
    return modelsList.filter((m) => m.model.toLowerCase().includes(mq) || m.provider_name.toLowerCase().includes(mq));
  }, [modelsList, modelsQuery]);

  const renderOAuthCard = (p: OAuthItem) => {
    const isConnected = p.status === 'connected';
    const isPending = p.status === 'pending';
    return (
      <div key={p.id} className={`mh-prov-card${isConnected ? ' configured' : ''}`}>
        <div className="mh-prov-card-top">
          <div className="mh-prov-card-id">
            <ProviderGlyph id={p.id} name={p.name} />
            <div>
              <div className="mh-prov-card-name">{p.name}</div>
              <div className="mh-prov-card-sub">
                <span className={`mh-dot${isConnected ? ' ok' : isPending ? ' pending' : ''}`} />
                {isConnected ? p.account_label || 'connected' : isPending ? 'awaiting authorization' : 'not connected'}
              </div>
            </div>
          </div>
          {isConnected && p.models.length > 0 && <span className="mh-prov-count">{p.models.length} models</span>}
        </div>

        <p className="mh-prov-card-desc">
          {isConnected
            ? `OAuth session active. Models are available in the model picker.`
            : p.description}
        </p>

        {isPending && (
          <div className="mh-oauth-box">
            {p.user_code ? (
              <>
                <span className="mh-oauth-code">{p.user_code}</span>
                <button
                  className="pill-btn"
                  onClick={() => {
                    void navigator.clipboard?.writeText(p.user_code);
                    onToast('Copied device code', 'ok');
                  }}
                >
                  Copy
                </button>
                <a className="pill-btn accent mh-link-pill" href={p.verification_url} target="_blank" rel="noreferrer">
                  Open sign-in ↗
                </a>
              </>
            ) : (
              <>
                <span className="mh-muted">Complete sign-in in your browser…</span>
                {p.auth_url && (
                  <a className="pill-btn accent mh-link-pill" href={p.auth_url} target="_blank" rel="noreferrer">
                    Re-open ↗
                  </a>
                )}
              </>
            )}
          </div>
        )}

        {p.status === 'error' && p.error && <div className="mh-prov-err">{p.error}</div>}

        <div className="mh-prov-actions">
          {isConnected ? (
            <>
              <button
                className="pill-btn"
                onClick={() => {
                  setModelsQuery(`${p.id}:`);
                  setSection('models');
                }}
              >
                Models
              </button>
              {p.id === 'openai_chatgpt' && (
                <button className="pill-btn" disabled={refreshingOAuth} onClick={() => void refreshOAuth(p.id)}>
                  {refreshingOAuth ? 'Refreshing…' : 'Refresh'}
                </button>
              )}
              <button className="pill-btn red" onClick={() => void disconnectOAuth(p.id)}>
                Disconnect
              </button>
            </>
          ) : (
            <>
              <button
                className="mh-btn-primary"
                disabled={isPending}
                onClick={() => void startOAuth(p.id, p.id === 'github_copilot' ? 'device' : 'browser')}
              >
                {isPending ? 'Waiting…' : 'Connect'}
              </button>
              {p.id === 'openai_chatgpt' && !isPending && (
                <button className="pill-btn" onClick={() => void startOAuth(p.id, 'device')}>
                  Device code
                </button>
              )}
              {isPending && (
                <button className="pill-btn" onClick={() => void disconnectOAuth(p.id)}>
                  Cancel
                </button>
              )}
            </>
          )}
        </div>
      </div>
    );
  };

  const renderCloudCard = (c: CloudItem, isConfigured: boolean) => {
    const envVar = c.env[0] || `${c.id.toUpperCase().replace(/[^A-Z0-9]+/g, '_')}_API_KEY`;
    const isEditing = editingCloudId === c.id;
    const isStaged = envVar in stagedEnv;
    return (
      <div key={c.id} className={`mh-prov-card${isConfigured ? ' configured' : ''}${isStaged ? ' staged' : ''}`}>
        <div className="mh-prov-card-top">
          <div className="mh-prov-card-id">
            <ProviderGlyph id={c.id} name={c.name} />
            <div style={{ minWidth: 0 }}>
              <div className="mh-prov-card-name">{c.name}</div>
              <div className="mh-prov-card-env">{envVar}</div>
            </div>
          </div>
          <span className={`mh-dot${isStaged ? ' pending' : isConfigured ? ' ok' : ''}`} title={isStaged ? 'staged' : isConfigured ? 'configured' : 'not set'} />
        </div>

        <div className="mh-prov-meta-line">
          <span>{c.model_count || 'live'} models</span>
          {isConfigured && !isEditing && (
            <span className={`mh-key-tag${isStaged ? ' staged' : ''}`}>
              {isStaged ? 'staged' : c.masked_key || 'key set'}
            </span>
          )}
        </div>

        {isEditing ? (
          <div className="mh-inline-edit">
            <input
              type="password"
              autoFocus
              className="field-input"
              placeholder={`Paste ${envVar}...`}
              value={draftKeyInput}
              onChange={(e) => setDraftKeyInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && draftKeyInput.trim()) stageKey(envVar, draftKeyInput.trim());
                if (e.key === 'Escape') setEditingCloudId(null);
              }}
            />
            <div className="mh-prov-actions">
              <button
                className="mh-btn-primary"
                disabled={!draftKeyInput.trim()}
                onClick={() => stageKey(envVar, draftKeyInput.trim())}
              >
                Stage key
              </button>
              <button className="pill-btn" onClick={() => setEditingCloudId(null)}>
                Cancel
              </button>
            </div>
          </div>
        ) : (
          <div className="mh-prov-actions">
            <button
              className={isConfigured ? 'pill-btn' : 'mh-btn-secondary'}
              onClick={() => {
                setEditingCloudId(c.id);
                setDraftKeyInput(stagedEnv[envVar] || '');
              }}
            >
              {isConfigured ? 'Edit key' : 'Add key'}
            </button>
            {isConfigured && (
              <button className="pill-btn" onClick={() => stageKey(envVar, '')}>
                Remove
              </button>
            )}
          </div>
        )}
      </div>
    );
  };

  return (
    <div
      className="modal-backdrop"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="modal-card mh-prov-modal" role="dialog" aria-label="Providers">
        <aside className="sidebar mh-prov-rail">
          <div className="side-section">
            <h3>Providers</h3>
            <button className={`session-item${section === 'all' ? ' active' : ''}`} onClick={() => setSection('all')}>
              Overview
            </button>
            <button className={`session-item${section === 'oauth' ? ' active' : ''}`} onClick={() => setSection('oauth')}>
              OAuth accounts
              {connectedOAuthCount > 0 && <span className="mh-rail-count">{connectedOAuthCount}</span>}
            </button>
            <button className={`session-item${section === 'cloud' ? ' active' : ''}`} onClick={() => setSection('cloud')}>
              Cloud API keys
              {totalConfiguredCloud > 0 && <span className="mh-rail-count">{totalConfiguredCloud}</span>}
            </button>
            <button className={`session-item${section === 'custom' ? ' active' : ''}`} onClick={() => setSection('custom')}>
              Custom endpoints
              {customList.length > 0 && <span className="mh-rail-count">{customList.length}</span>}
            </button>
            <button className={`session-item${section === 'models' ? ' active' : ''}`} onClick={() => setSection('models')}>
              Active models
            </button>
          </div>

          <div className="side-section">
            <h3>Summary</h3>
            <div className="side-kv"><span>catalog</span><span>{totalCatalog || 225}</span></div>
            <div className="side-kv"><span>cloud keys</span><span>{totalConfiguredCloud}</span></div>
            <div className="side-kv"><span>oauth</span><span>{connectedOAuthCount}/{oauthList.length}</span></div>
            <div className="side-kv"><span>custom</span><span>{customList.length}</span></div>
          </div>
        </aside>

        <div className="mh-prov-main">
          <div className="mh-prov-modal-bar">
            <span className="mh-prov-modal-title">
              {section === 'oauth'
                ? 'OAuth accounts'
                : section === 'cloud'
                  ? 'Cloud API keys'
                  : section === 'custom'
                    ? 'Custom endpoints'
                    : section === 'models'
                      ? 'Active models'
                      : 'Providers'}
            </span>
            <button className="icon-btn" aria-label="Close" title="Close (Esc)" onClick={onClose}>×</button>
          </div>
          <div className="mh-prov-scroll">
          <div className="mh-prov-container">
            {(section === 'all' || section === 'oauth' || section === 'cloud') && (
              <div className="mh-prov-header">
                <div>
                  <h1>
                    {section === 'oauth' ? 'OAuth accounts' : section === 'cloud' ? 'Cloud API keys' : 'Providers'}
                  </h1>
                  <p>Connect OAuth accounts or manage API keys written directly to your workspace .env</p>
                </div>
                {section !== 'oauth' && (
                  <input
                    className="field-input mh-prov-search"
                    placeholder={`Filter ${totalCatalog || 225}+ providers…`}
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                  />
                )}
              </div>
            )}

            {loading ? (
              <div className="mh-muted">Loading providers…</div>
            ) : (
              <>
                {(section === 'all' || section === 'oauth') && (
                  <section className="mh-prov-block">
                    <div className="mh-prov-block-head">
                      <h2>OAuth accounts</h2>
                      <span className="mh-block-meta">{connectedOAuthCount} connected</span>
                    </div>
                    <div className="mh-grid-2">{oauthList.map(renderOAuthCard)}</div>
                  </section>
                )}

                {(section === 'all' || section === 'cloud') && (
                  <section className="mh-prov-block">
                    <div className="mh-prov-block-head">
                      <h2>Cloud providers</h2>
                      <span className="mh-block-meta">{configuredCloud.length} configured</span>
                    </div>

                    {configuredCloud.length > 0 && (
                      <>
                        <div className="mh-group-label">Configured</div>
                        <div className="mh-grid-3">{configuredCloud.map((c) => renderCloudCard(c, true))}</div>
                      </>
                    )}

                    <div className="mh-group-row">
                      <span className="mh-group-label">
                        {qLower
                          ? `Matching (${availableCloud.length})`
                          : showAllCloud || section === 'cloud'
                            ? `All catalog (${availableCloud.length})`
                            : 'Popular'}
                      </span>
                      {!qLower && section === 'all' && (
                        <button className="pill-btn" onClick={() => setShowAllCloud((v) => !v)}>
                          {showAllCloud ? 'Show popular' : `Show all ${totalCatalog}+`}
                        </button>
                      )}
                    </div>
                    <div className="mh-grid-3">{availableCloud.map((c) => renderCloudCard(c, false))}</div>
                  </section>
                )}

                {section === 'custom' && (
                  <>
                    <div className="mh-prov-header">
                      <div>
                        <h1>Custom endpoints</h1>
                        <p>Add Ollama, LM Studio, vLLM, LiteLLM, or any OpenAI-compatible base URL</p>
                      </div>
                    </div>

                    <section className="mh-prov-block">
                      <div className="mh-prov-block-head">
                        <h2>Add OpenAI-compatible provider</h2>
                      </div>
                      <div className="mh-custom-grid">
                        <input
                          className="field-input"
                          placeholder="Name (e.g. Ollama Local)"
                          value={customName}
                          onChange={(e) => setCustomName(e.target.value)}
                        />
                        <input
                          className="field-input"
                          placeholder="Base URL (e.g. http://127.0.0.1:11434/v1)"
                          value={customUrl}
                          onChange={(e) => setCustomUrl(e.target.value)}
                        />
                        <input
                          className="field-input"
                          type="password"
                          placeholder="API key (optional for local)"
                          value={customKey}
                          onChange={(e) => setCustomKey(e.target.value)}
                        />
                        <input
                          className="field-input"
                          placeholder="Models, comma-separated (optional)"
                          value={customModels}
                          onChange={(e) => setCustomModels(e.target.value)}
                        />
                      </div>
                      <div className="mh-prov-actions" style={{ marginTop: 12 }}>
                        <button className="mh-btn-primary" onClick={() => void handleAddCustom()}>
                          Save endpoint
                        </button>
                      </div>
                    </section>

                    {customList.length > 0 && (
                      <section className="mh-prov-block">
                        <div className="mh-prov-block-head">
                          <h2>Saved endpoints</h2>
                          <span className="mh-block-meta">{customList.length}</span>
                        </div>
                        <div className="mh-grid-3">
                          {customList.map((cp) => (
                            <div key={cp.id} className="mh-prov-card configured">
                              <div className="mh-prov-card-top">
                                <div className="mh-prov-card-id">
                                  <ProviderGlyph id={cp.id} name={cp.name} />
                                  <div style={{ minWidth: 0 }}>
                                    <div className="mh-prov-card-name">{cp.name}</div>
                                    <div className="mh-prov-card-env">{cp.base_url}</div>
                                  </div>
                                </div>
                                <span className="mh-dot ok" />
                              </div>
                              <div className="mh-prov-actions">
                                <button className="pill-btn red" onClick={() => void handleDeleteCustom(cp.id)}>
                                  Delete
                                </button>
                              </div>
                            </div>
                          ))}
                        </div>
                      </section>
                    )}
                  </>
                )}

                {section === 'models' && (
                  <>
                    <div className="mh-prov-header">
                      <div>
                        <h1>Active models</h1>
                        <p>
                          Current: <code className="mh-inline-code">{activeModel || '(none)'}</code>
                        </p>
                      </div>
                      <div style={{ display: 'flex', gap: 8 }}>
                        <input
                          className="field-input mh-prov-search"
                          placeholder="Filter models…"
                          value={modelsQuery}
                          onChange={(e) => setModelsQuery(e.target.value)}
                        />
                        <button className="pill-btn" onClick={() => void loadModels(true)}>
                          Refresh
                        </button>
                      </div>
                    </div>

                    <section className="mh-prov-block">
                      {modelsLoading ? (
                        <div className="mh-muted">Discovering models from configured providers…</div>
                      ) : filteredModels.length === 0 ? (
                        <div className="mh-muted">No models matched. Configure a cloud key or OAuth account first.</div>
                      ) : (
                        <div className="mh-model-list">
                          {filteredModels.slice(0, 120).map((m) => {
                            const isActive = m.model === activeModel;
                            return (
                              <button
                                key={m.model}
                                className={`setting-row setting-row-btn${isActive ? ' active' : ''}`}
                                onClick={async () => {
                                  await onSelectModel(m.model);
                                  onToast(`Switched to ${m.model_id}`, 'ok');
                                }}
                              >
                                <div style={{ minWidth: 0, textAlign: 'left' }}>
                                  <div className="label">{m.model_id}</div>
                                  <div className="desc">
                                    {m.provider_name}
                                    {m.context_window > 0 ? ` · ${Math.round(m.context_window / 1000)}k ctx` : ''}
                                  </div>
                                </div>
                                {isActive && <span className="pill-btn green" style={{ pointerEvents: 'none' }}>Active</span>}
                              </button>
                            );
                          })}
                        </div>
                      )}
                    </section>
                  </>
                )}
              </>
            )}
          </div>
        </div>

        <footer className="mh-env-bar">
          <div className="mh-env-bar-inner">
            <div className="mh-env-info">
              <span className={`mh-dot${stagedCount > 0 ? ' pending' : ' ok'}`} />
              <span className="mh-env-status">
                {stagedCount === 0
                  ? 'Synced'
                  : `${stagedCount} pending change${stagedCount === 1 ? '' : 's'}`}
              </span>
              <span className="mh-env-sep">·</span>
              <span className="mh-env-path" title={envPath}>{envPath}</span>
            </div>
            <div className="mh-env-actions">
              {stagedCount > 0 && (
                <button className="pill-btn" onClick={() => setStagedEnv({})}>
                  Discard
                </button>
              )}
              <button
                className={stagedCount > 0 ? 'mh-btn-primary' : 'pill-btn'}
                disabled={stagedCount === 0 || applying}
                onClick={() => void applyChanges()}
              >
                {applying ? 'Applying…' : 'Apply to .env'}
              </button>
            </div>
          </div>
          </footer>
        </div>
      </div>
    </div>
  );
}

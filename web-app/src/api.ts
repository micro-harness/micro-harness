// Copyright (c) 2026 TrixSec - MIT License
// File: web-app/src/api.ts - Typed REST & SSE client for ZeroHarness backend.

import type { ImagePayload, SessionInfo, StreamEvent } from './types';

export interface SettingsData {
  model: string;
  provider: string;
  model_id: string;
  context_window: number;
  supported_efforts?: string[];
  default_effort?: string;
  mirage_enabled: boolean;
  mirage_installed?: boolean;
  fallback_status?: Record<string, boolean>;
  tinyasr_update_available?: boolean;
  tinyasr_latest_tag?: string;
  time_context: boolean;
  genui_enabled?: boolean;
  recaps_enabled?: boolean;
  permission_mode?: string;
  workspace_root?: string;
}

export class HarnessApi {
  readonly baseUrl: string;

  constructor(baseUrl?: string) {
    this.baseUrl = (baseUrl || window.location.origin).replace(/\/+$/, '');
  }

  private headers(extra: Record<string, string> = {}): Record<string, string> {
    const token = localStorage.getItem('zeroharness_token') || localStorage.getItem('microharness_token') || '';
    return token ? { ...extra, Authorization: `Bearer ${token}` } : extra;
  }

  private async get<T>(path: string): Promise<T> {
    const res = await fetch(`${this.baseUrl}${path}`, { headers: this.headers() });
    if (!res.ok) {
      const errBody = await res.json().catch(() => null) as { error?: string } | null;
      throw new Error(errBody?.error || `GET ${path} failed (${res.status})`);
    }
    return res.json() as Promise<T>;
  }

  private async post<T>(path: string, body: unknown = {}): Promise<T> {
    const res = await fetch(`${this.baseUrl}${path}`, {
      method: 'POST',
      headers: this.headers({ 'Content-Type': 'application/json' }),
      body: JSON.stringify(body),
    });
    if (!res.ok) {
      const errBody = await res.json().catch(() => null) as { error?: string } | null;
      throw new Error(errBody?.error || `POST ${path} failed (${res.status})`);
    }
    return res.json() as Promise<T>;
  }

  health() { return this.get<{ ok: boolean; version?: string } & Partial<SettingsData>>('/health'); }
  updateStatus(force = false) {
    return this.get<{
      current_version: string;
      latest_version: string | null;
      update_available: boolean;
      release_url: string;
      install_mode: string;
      updating: boolean;
      error?: string;
    }>(`/update/status${force ? '?force=1' : ''}`);
  }
  applyUpdate() {
    return this.post<{
      ok: boolean;
      restarting?: boolean;
      from_version?: string;
      to_version?: string;
      error?: string;
    }>('/update/apply', {});
  }
  settings() { return this.get<SettingsData>('/settings'); }
  updateSettings(patch: Record<string, unknown>) { return this.post<SettingsData>('/settings', patch); }
  sessions() { return this.get<{ sessions: SessionInfo[] }>('/sessions'); }
  searchSessions(q: string) {
    return this.get<{ query: string; hits: Array<{ session_id: string; role: string; snippet: string }> }>(
      `/sessions/search?q=${encodeURIComponent(q)}`,
    );
  }
  renameSession(sid: string, title: string) {
    return this.post<{ ok: boolean; session: SessionInfo }>(`/sessions/${encodeURIComponent(sid)}/rename`, { title });
  }
  pinSession(sid: string, pinned: boolean) {
    return this.post<{ ok: boolean; session: SessionInfo }>(`/sessions/${encodeURIComponent(sid)}/pin`, { pinned });
  }
  archiveSession(sid: string, archived: boolean) {
    return this.post<{ ok: boolean; session: SessionInfo }>(`/sessions/${encodeURIComponent(sid)}/archive`, { archived });
  }
  forkSession(sid: string) {
    return this.post<{ ok: boolean; session_id: string; title: string }>(`/sessions/${encodeURIComponent(sid)}/fork`, {});
  }
  exportSession(sid: string) {
    return this.get<{ ok: boolean; session_id: string; markdown: string }>(`/sessions/${encodeURIComponent(sid)}/export`);
  }
  deleteSession(sid: string) {
    return this.post<{ ok: boolean; session_id: string; deleted: boolean }>(`/sessions/${encodeURIComponent(sid)}/delete`, {});
  }
  history(sid: string) {
    return this.get<{
      model?: string;
      permission?: { mode: string };
      messages: Array<{ role: string; content: string }>;
      events?: StreamEvent[];
      active_run_id?: string | null;
      last_event_seq?: number;
    }>(`/sessions/${encodeURIComponent(sid)}/history`);
  }
  setPermission(sid: string, mode: string) { return this.post(`/sessions/${encodeURIComponent(sid)}/permission`, { mode }); }
  setThinking(sid: string, depth: string) { return this.post(`/sessions/${encodeURIComponent(sid)}/thinking`, { depth }); }
  workspace() { return this.get<{ workspace_root: string; recent: string[] }>('/workspace'); }
  setWorkspace(path: string) { return this.post<{ ok: boolean; workspace_root: string; recent: string[] }>('/workspace', { path }); }
  pickWorkspace(opts?: { initial_dir?: string; auto_apply?: boolean }) {
    return this.post<{ ok: boolean; cancelled: boolean; workspace_root: string; recent: string[] }>(
      '/workspace/pick',
      opts || { auto_apply: true },
    );
  }
  browseWorkspace(path = '') {
    return this.get<{
      current: string;
      parent: string;
      shortcuts: Array<{ name: string; path: string }>;
      dirs: Array<{ name: string; path: string }>;
    }>(`/workspace/browse${path ? `?path=${encodeURIComponent(path)}` : ''}`);
  }
  fileTree(path = '', q = '') {
    const params = new URLSearchParams();
    if (path) params.set('path', path);
    if (q) params.set('q', q);
    const qs = params.toString();
    return this.get<{
      workspace_root: string;
      workspace_name: string;
      path: string;
      query: string;
      entries: Array<{
        name: string;
        path: string;
        is_dir: boolean;
        size: number;
        ext: string;
        mtime: number;
        hidden: boolean;
        mime_type: string;
      }>;
      truncated: boolean;
    }>(`/files/tree${qs ? `?${qs}` : ''}`);
  }
  fileRead(path: string) {
    return this.get<{
      path: string;
      abs_path: string;
      name: string;
      ext: string;
      size: number;
      mtime: number;
      mime_type: string;
      is_binary: boolean;
      is_image: boolean;
      truncated: boolean;
      content: string;
      data_base64: string;
      line_count: number;
    }>(`/files/read?path=${encodeURIComponent(path)}`);
  }
  fileWrite(path: string, content: string) {
    return this.post<{
      ok: boolean;
      path: string;
      size: number;
      mtime: number;
      line_count: number;
    }>('/files/write', { path, content });
  }
  fileCreate(path: string, is_dir = false, content = '') {
    return this.post<{
      ok: boolean;
      path: string;
      is_dir: boolean;
    }>('/files/create', { path, is_dir, content });
  }
  revertSession(sid: string, userTurnIndex: number) {
    return this.post<{ session_id: string; user_turn_index: number; reverted_prompt: string; removed_count: number; kept_count: number }>(
      `/sessions/${encodeURIComponent(sid)}/revert`,
      { user_turn_index: userTurnIndex },
    );
  }
  injectSkill(sid: string, name: string, content: string) {
    return this.post<{ ok: boolean; session_id: string; skill: string }>(
      `/sessions/${encodeURIComponent(sid)}/inject-skill`,
      { name, content },
    );
  }
  steerSession(sid: string, message: string, force = false) {
    return this.post<{ ok: boolean; active?: boolean; session_id: string; queued: number; forced?: boolean; messages?: string[] }>(
      `/sessions/${encodeURIComponent(sid)}/steer`,
      { message, force },
    );
  }
  cancelSteer(sid: string) {
    return this.post<{ ok: boolean; session_id: string; cancelled: number }>(
      `/sessions/${encodeURIComponent(sid)}/steer/cancel`,
      {},
    );
  }
  async clearTodos(sid: string) {
    const res = await fetch(`${this.baseUrl}/sessions/${encodeURIComponent(sid)}/todos`, {
      method: 'DELETE',
      headers: this.headers(),
    });
    if (!res.ok) throw new Error(`DELETE /todos failed (${res.status})`);
    return res.json() as Promise<{ ok: boolean; session_id: string; todos: unknown[] }>;
  }
  subagents(sessionId = '') {
    const qs = sessionId ? `?session_id=${encodeURIComponent(sessionId)}` : '';
    return this.get<{
      subagents: Array<{
        task_id: string;
        agent_id: string;
        role: string;
        label: string;
        status: 'running' | 'completed' | 'failed';
        elapsed_ms: number;
        session_id: string;
        parent_session_id?: string;
        worktree?: string;
        team_name?: string;
        fork_context?: boolean;
        verdict?: string;
        task_preview?: string;
        output_preview?: string;
        error?: string;
      }>;
      running: number;
    }>(`/subagents${qs}`);
  }
  interruptSubagent(taskId: string) {
    return this.post<{ ok: boolean; subagent?: Record<string, unknown> }>(
      `/subagents/${encodeURIComponent(taskId)}/interrupt`,
      {},
    );
  }
  browserState(refresh = false, metaOnly = false) {
    const params = new URLSearchParams();
    if (refresh) params.set('refresh', '1');
    if (metaOnly) params.set('meta', '1');
    const qs = params.toString();
    return this.get<{
      active: boolean;
      url: string;
      title: string;
      frame_b64: string;
      updated_at: number;
      viewport_width?: number;
      viewport_height?: number;
      screencast?: boolean;
    }>(`/browser/state${qs ? `?${qs}` : ''}`);
  }
  browserAction(
    action: 'open' | 'back' | 'forward' | 'reload' | 'close' | 'resize' | 'click' | 'scroll' | 'type' | 'key',
    opts?: string | {
      url?: string;
      width?: number;
      height?: number;
      x?: number;
      y?: number;
      button?: 'left' | 'right' | 'middle';
      click_count?: number;
      delta_x?: number;
      delta_y?: number;
      text?: string;
      key?: string;
    },
  ) {
    const body = typeof opts === 'string' ? { action, url: opts } : { action, ...(opts || {}) };
    return this.post<{
      active: boolean;
      url: string;
      title: string;
      frame_b64: string;
      updated_at: number;
      viewport_width?: number;
      viewport_height?: number;
    }>('/browser/action', body);
  }
  providers(q = '') {
    return this.get<{ total: number; filtered?: number; providers: string[]; configured?: string[] }>(`/providers${q ? `?q=${encodeURIComponent(q)}` : ''}`);
  }
  providersDashboard(q = '') {
    return this.get<{
      env_path: string;
      total_catalog: number;
      oauth: Array<{
        id: string;
        name: string;
        description: string;
        default_mode: string;
        catalog_id: string;
        status: 'disconnected' | 'pending' | 'connected' | 'error';
        mode: string;
        auth_url: string;
        verification_url: string;
        user_code: string;
        account_label: string;
        base_url?: string;
        auth_portal_url?: string;
        default_base_url?: string;
        extractor_snippet?: string;
        error: string;
        expires_at: number;
        models: string[];
      }>;
      cloud: Array<{
        id: string;
        name: string;
        base_url: string;
        env: string[];
        transport: string;
        configured: boolean;
        masked_key: string;
        model_count: number;
        featured: boolean;
      }>;
      custom: Array<{
        id: string;
        name: string;
        base_url: string;
        env: string[];
        transport: string;
        has_api_key: boolean;
        models: string[];
      }>;
    }>(`/providers/dashboard${q ? `?q=${encodeURIComponent(q)}` : ''}`);
  }
  applyProviderEnv(env_updates: Record<string, string>) {
    return this.post<{ ok: boolean; applied_keys: string[]; env_path: string }>('/providers/apply', { env_updates });
  }
  oauthConnect(providerId: string, opts?: { mode?: 'browser' | 'device' | 'token'; token?: string; base_url?: string }) {
    return this.post<{ ok: boolean; provider: Record<string, unknown> }>(
      `/providers/oauth/${encodeURIComponent(providerId)}/connect`,
      opts || {},
    );
  }
  oauthRefresh(providerId: string) {
    return this.post<{ ok: boolean; provider: Record<string, unknown> }>(
      `/providers/oauth/${encodeURIComponent(providerId)}/refresh`,
      {},
    );
  }
  oauthStatus(providerId: string) {
    return this.get<{ ok: boolean; provider: Record<string, unknown> }>(
      `/providers/oauth/${encodeURIComponent(providerId)}/status`,
    );
  }
  oauthDisconnect(providerId: string) {
    return this.post<{ ok: boolean; provider: Record<string, unknown> }>(
      `/providers/oauth/${encodeURIComponent(providerId)}/disconnect`,
      {},
    );
  }
  saveCustomProvider(data: { id?: string; name: string; base_url: string; api_key?: string; models?: string[] }) {
    return this.post<{ ok: boolean; provider: Record<string, unknown> }>('/providers/custom', data);
  }
  deleteCustomProvider(id: string) {
    return this.post<{ ok: boolean; id: string }>('/providers/custom/delete', { id });
  }
  provider(id: string, refresh = false) {
    const qs = refresh ? '?refresh=1' : '';
    return this.get<{ id: string; name: string; base_url: string; env: string[]; transport: string; has_api_key: boolean; total_models?: number; models: string[] }>(
      `/providers/${encodeURIComponent(id)}${qs}`,
    );
  }
  models(q = '', refresh = false) {
    const params = new URLSearchParams();
    if (q) params.set('q', q);
    if (refresh) params.set('refresh', '1');
    const qs = params.toString();
    return this.get<{
      total?: number;
      active: string;
      models: Array<{ provider: string; provider_name: string; model_id: string; model: string; context_window: number; active: boolean }>;
    }>(`/models${qs ? `?${qs}` : ''}`);
  }
  extensions() {
    return this.get<{
      plugins: Array<{ name: string; format: string; enabled: boolean; skills: string[]; mcp_servers: string[] }>;
      mcps: Array<{ name: string; transport: string; enabled: boolean; plugin: string }>;
    }>('/extensions');
  }
  togglePlugin(name: string, enabled: boolean) { return this.post('/extensions/plugins/toggle', { name, enabled }); }
  removePlugin(name: string) { return this.post('/extensions/plugins/remove', { name }); }
  toggleMcp(name: string, enabled: boolean) { return this.post('/extensions/mcps/toggle', { name, enabled }); }
  installPlugin(github_url: string) { return this.post('/extensions/plugins/install', { github_url }); }
  addMarketplace(source: string, name?: string) { return this.post('/extensions/marketplaces/add', { github_url: source, name: name || '' }); }
  connectors() {
    return this.get<{
      connectors: Array<{
        id: string;
        name: string;
        vendor: string;
        url: string;
        logo_url?: string;
        env_key: string;
        account_label: string;
        has_token: boolean;
        status: 'connected' | 'expired' | 'disconnected';
        beta?: boolean;
      }>;
      builtin_connectors: Array<{
        id: string;
        name: string;
        vendor: string;
        tagline: string;
        url: string;
        logo_url?: string;
        verified: boolean;
        beta?: boolean;
        added: boolean;
        status: 'connected' | 'expired' | 'disconnected';
        account_label: string;
      }>;
      plugins: Array<{ name: string; format: string; enabled: boolean; skills: string[]; mcp_servers: string[]; source?: string }>;
      mcps: Array<{ name: string; transport: string; enabled: boolean; plugin: string }>;
      marketplaces: Array<{ name: string; source: string; plugins?: string[] }>;
      skills: Array<{
        name: string;
        slash_name: string;
        description: string;
        plugin: string;
        path: string;
        source: 'builtin' | 'local' | 'plugin';
      }>;
    }>('/connectors');
  }
  connectorDetail(id: string) {
    return this.get<{
      id: string;
      name: string;
      vendor: string;
      tagline: string;
      description: string;
      url: string;
      logo_url?: string;
      env_key: string;
      account_label: string;
      has_token: boolean;
      verified: boolean;
      beta?: boolean;
      added: boolean;
      status: 'connected' | 'expired' | 'disconnected';
      sign_in_required: boolean;
      try_prompts: string[];
      read_only_tools: Array<{ name: string; label: string; desc: string }>;
      write_delete_tools: Array<{ name: string; label: string; desc: string }>;
      permissions: Record<string, 'allow' | 'ask' | 'deny'>;
    }>(`/connectors/detail?id=${encodeURIComponent(id)}`);
  }
  updateConnectorPermissions(id: string, permissions: Record<string, 'allow' | 'ask' | 'deny'>) {
    return this.post<ReturnType<HarnessApi['connectorDetail']> extends Promise<infer T> ? T : never>(
      '/connectors/permissions',
      { id, permissions },
    );
  }
  connectConnector(payload: {
    id?: string;
    name: string;
    url: string;
    vendor?: string;
    token?: string;
    account_label?: string;
    env_key?: string;
  }) {
    return this.post<{ ok: boolean }>('/connectors/connect', payload);
  }
  disconnectConnector(id: string, remove = false) {
    return this.post<{ ok: boolean }>('/connectors/disconnect', { id, remove });
  }
  startConnectorOAuth(payload: { id: string; client_id?: string; client_secret?: string }) {
    return this.post<{
      ok: boolean;
      needs_client_id?: boolean;
      flow_id?: string;
      auth_url?: string;
      connector_id?: string;
      message?: string;
    }>('/connectors/oauth/start', payload);
  }
  connectorOAuthStatus(flowId: string) {
    return this.get<{
      flow_id: string;
      connector_id: string;
      status: 'pending' | 'completed' | 'error' | 'unknown';
      account_label?: string;
      error?: string;
    }>(`/connectors/oauth/status?flow_id=${encodeURIComponent(flowId)}`);
  }
  createPlugin(payload: { name: string; description?: string; instructions?: string }) {
    return this.post<{ ok: boolean }>('/plugins/create', payload);
  }
  inspectExtension(kind: 'skill' | 'plugin', name: string, file?: string) {
    const qs = new URLSearchParams({ kind, name });
    if (file) qs.set('file', file);
    return this.get<{
      name: string;
      kind: 'skill' | 'plugin';
      slash_name?: string;
      description?: string;
      plugin?: string;
      source?: string;
      enabled?: boolean;
      skills?: string[];
      mcp_servers?: string[];
      entry_file?: string;
      root: string;
      files: string[];
      active_file: string;
      content: string;
    }>(`/connectors/inspect?${qs.toString()}`);
  }
  automations() {
    return this.get<{
      data: Array<{
        id: string;
        name: string;
        trigger: Record<string, string>;
        action: Record<string, string>;
        status: string;
        run_count: number;
        last_outcome: string;
      }>;
    }>('/automations');
  }
  createAutomation(payload: { name: string; trigger: Record<string, string>; action: Record<string, string> }) {
    return this.post('/automations', payload);
  }
  pauseAutomation(id: string) { return this.post(`/automations/${encodeURIComponent(id)}/pause`, {}); }
  resumeAutomation(id: string) { return this.post(`/automations/${encodeURIComponent(id)}/resume`, {}); }
  runAutomation(id: string) { return this.post(`/automations/${encodeURIComponent(id)}/run`, {}); }
  async deleteAutomation(id: string) {
    const res = await fetch(`${this.baseUrl}/automations/${encodeURIComponent(id)}`, {
      method: 'DELETE',
      headers: this.headers(),
    });
    if (!res.ok) throw new Error(`DELETE /automations/${id} failed (${res.status})`);
    return res.json();
  }
  reload(force = true) { return this.post<{ ok: boolean; reloaded: string[] }>('/reload', { force }); }
  installMirage() {
    return this.post<{ ok: boolean; mirage_installed: boolean; fallback_status: Record<string, boolean>; log?: string }>('/mirage/install', {});
  }
  installTinyAsr(update = false) {
    return this.post<{
      ok: boolean;
      tinyasr_installed: boolean;
      fallback_status: Record<string, boolean>;
      tinyasr_update_available?: boolean;
      tinyasr_latest_tag?: string;
      error?: string;
      log?: string;
    }>('/tinyasr/install', { update });
  }
  async requestRecap(sessionId: string, opts?: { force?: boolean; signal?: AbortSignal }) {
    const res = await fetch(`${this.baseUrl}/sessions/${encodeURIComponent(sessionId)}/recap`, {
      method: 'POST',
      headers: this.headers({ 'Content-Type': 'application/json' }),
      body: JSON.stringify(opts?.force ? { force: true } : {}),
      signal: opts?.signal,
    });
    if (!res.ok) throw new Error(`POST /recap failed (${res.status})`);
    return res.json() as Promise<{ ok: boolean; recap: string | null; disabled?: boolean }>;
  }
  cancelRun(runId: string) { return this.post(`/runs/${encodeURIComponent(runId)}/cancel`, {}); }
  cancelSession(sessionId: string) { return this.post(`/sessions/${encodeURIComponent(sessionId)}/cancel`, {}); }
  answerQuestion(
    questionId: string,
    payload: {
      answers?: Record<string, string>;
      selected?: string[];
      custom?: string;
      skipped?: boolean;
      secret_value?: string;
      key_name?: string;
      file_path?: string;
      format?: string;
    },
  ) {
    return this.post<{ ok: boolean; question_id: string }>('/questions/answer', { question_id: questionId, ...payload });
  }

  resolveApproval(callId: string, approved: boolean) {
    return this.post<{ ok: boolean; call_id: string; approved: boolean }>('/approvals/resolve', {
      call_id: callId,
      approved,
    });
  }
  getCommands() {
    return this.get<{ commands: Array<{ cmd: string; desc: string; kind?: string; plugin?: string }> }>('/commands');
  }

  runSlashCommand(command: string, sessionId: string) {
    return this.post<{
      ok: boolean;
      command?: string;
      output?: string;
      title?: string;
      new_session_id?: string;
      run_prompt?: string;
      ephemeral?: boolean;
      error?: string;
    }>('/commands/run', { command, session_id: sessionId });
  }

  async *streamRun(prompt: string, opts: { sessionId: string; images?: ImagePayload[]; continueRun?: boolean; signal?: AbortSignal }): AsyncGenerator<StreamEvent> {
    const res = await fetch(`${this.baseUrl}/runs/stream`, {
      method: 'POST',
      headers: this.headers({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({
        prompt,
        session_id: opts.sessionId,
        images: opts.images || [],
        continue_run: Boolean(opts.continueRun),
      }),
      signal: opts.signal,
    });
    if (!res.ok || !res.body) throw new Error(`Stream failed (${res.status})`);
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    try {
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let idx: number;
        while ((idx = buffer.search(/\r?\n\r?\n/)) !== -1) {
          const m = buffer.slice(idx).match(/^\r?\n\r?\n/);
          const sepLen = m ? m[0].length : 2;
          const block = buffer.slice(0, idx);
          buffer = buffer.slice(idx + sepLen);
          const ev = parseSse(block);
          if (ev) yield ev;
        }
      }
      if (buffer.trim()) {
        const ev = parseSse(buffer);
        if (ev) yield ev;
      }
    } finally {
      reader.releaseLock();
    }
  }

  async *streamEvents(opts: { sessionId: string; runId?: string; since?: number; signal?: AbortSignal }): AsyncGenerator<StreamEvent> {
    const params = new URLSearchParams();
    params.set('session_id', opts.sessionId);
    if (opts.runId) params.set('run_id', opts.runId);
    if (typeof opts.since === 'number' && opts.since > 0) params.set('since', String(opts.since));
    const res = await fetch(`${this.baseUrl}/events?${params.toString()}`, {
      method: 'GET',
      headers: this.headers(),
      signal: opts.signal,
    });
    if (!res.ok || !res.body) throw new Error(`Event stream failed (${res.status})`);
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    try {
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let idx: number;
        while ((idx = buffer.search(/\r?\n\r?\n/)) !== -1) {
          const m = buffer.slice(idx).match(/^\r?\n\r?\n/);
          const sepLen = m ? m[0].length : 2;
          const block = buffer.slice(0, idx);
          buffer = buffer.slice(idx + sepLen);
          const ev = parseSse(block);
          if (ev) {
            yield ev;
            if (ev.type === 'run.end' || ev.type === 'error') return;
          }
        }
      }
      if (buffer.trim()) {
        const ev = parseSse(buffer);
        if (ev) yield ev;
      }
    } finally {
      reader.releaseLock();
    }
  }
}

function parseSse(block: string): StreamEvent | null {
  const dataLines: string[] = [];
  for (const line of block.split(/\r?\n/)) {
    if (line.startsWith('data:')) dataLines.push(line.slice(5).trimStart());
  }
  if (!dataLines.length) return null;
  try {
    return JSON.parse(dataLines.join('\n')) as StreamEvent;
  } catch {
    return null;
  }
}

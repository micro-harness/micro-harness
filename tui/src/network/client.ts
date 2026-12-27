/** Typed SSE + REST client for the `micro-harness` Python SSEServer. */

export interface HarnessStreamEvent {
  seq: number;
  type: string;
  run_id: string;
  agent_id: string;
  session_id: string;
  data: Record<string, unknown>;
  ts: number;
}

export interface PresetInfo {
  id: string;
  label: string;
  description: string;
  approval: string;
}

export interface SessionInfo {
  session_id: string;
  agent_id: string;
  namespace: string;
  summary: string;
  created_at: number;
  updated_at: number;
}

export interface PermissionState {
  mode: string;
  label: string;
  approval: string;
  workspace_root: string;
  additional_writable_roots: string[];
}

export interface SearchHit {
  session_id: string;
  role: string;
  snippet: string;
  rank: number;
}

export function parseSseBlock(block: string): { id: number | null; event: string; data: unknown } | null {
  let id: number | null = null;
  let event = 'message';
  const dataLines: string[] = [];

  for (const rawLine of block.split(/\r?\n/)) {
    if (!rawLine || rawLine.startsWith(':')) continue;
    if (rawLine.startsWith('id:')) {
      const n = Number(rawLine.slice(3).trim());
      if (Number.isInteger(n) && n >= 0) id = n;
    } else if (rawLine.startsWith('event:')) {
      event = rawLine.slice(6).trim();
    } else if (rawLine.startsWith('data:')) {
      dataLines.push(rawLine.slice(5).trimStart());
    }
  }

  if (dataLines.length === 0) return null;
  const raw = dataLines.join('\n');
  try {
    return { id, event, data: JSON.parse(raw) };
  } catch {
    return { id, event, data: raw };
  }
}

export async function* readSseStream(
  body: ReadableStream<Uint8Array>,
  onEventId?: (id: number) => void,
): AsyncGenerator<{ id: number | null; event: string; data: unknown }> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      let sepIdx: number;
      while ((sepIdx = buffer.search(/\r?\n\r?\n/)) !== -1) {
        const match = buffer.slice(sepIdx).match(/^\r?\n\r?\n/);
        const sepLen = match ? match[0].length : 2;
        const block = buffer.slice(0, sepIdx);
        buffer = buffer.slice(sepIdx + sepLen);
        const parsed = parseSseBlock(block);
        if (parsed) {
          if (parsed.id !== null && onEventId) onEventId(parsed.id);
          yield parsed;
        }
      }
    }
    if (buffer.trim()) {
      const parsed = parseSseBlock(buffer);
      if (parsed) {
        if (parsed.id !== null && onEventId) onEventId(parsed.id);
        yield parsed;
      }
    }
  } finally {
    reader.releaseLock();
  }
}

export class HarnessClient {
  readonly baseUrl: string;
  lastEventId = 0;

  constructor(baseUrl: string) {
    this.baseUrl = baseUrl.replace(/\/+$/, '');
  }

  private async getJson<T>(path: string): Promise<T> {
    const resp = await fetch(`${this.baseUrl}${path}`);
    if (!resp.ok) {
      throw new Error(`HTTP ${resp.status} for GET ${path}`);
    }
    return (await resp.json()) as T;
  }

  private async postJson<T>(path: string, body: Record<string, unknown> = {}): Promise<T> {
    const resp = await fetch(`${this.baseUrl}${path}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    const data = (await resp.json()) as T;
    if (!resp.ok) {
      const errMsg = (data as { error?: string })?.error ?? `HTTP ${resp.status}`;
      throw new Error(errMsg);
    }
    return data;
  }

  requestRecap(sessionId: string): Promise<{ ok: boolean; recap: string | null }> {
    return this.postJson(`/sessions/${encodeURIComponent(sessionId)}/recap`, {});
  }

  requestSuggestion(sessionId: string): Promise<{ ok: boolean; suggestion: string | null }> {
    return this.postJson(`/sessions/${encodeURIComponent(sessionId)}/suggest`, {});
  }

  async *subscribeEvents(sessionId: string, signal?: AbortSignal): AsyncGenerator<HarnessStreamEvent> {
    const res = await fetch(
      `${this.baseUrl}/events?session_id=${encodeURIComponent(sessionId)}&since=latest`,
      { headers: { Accept: 'text/event-stream' }, signal },
    );
    if (!res.ok || !res.body) return;
    for await (const frame of readSseStream(res.body, (id) => {
      this.lastEventId = id;
    })) {
      if (frame.data && typeof frame.data === 'object') {
        yield frame.data as HarnessStreamEvent;
      }
    }
  }

  health(): Promise<{
    ok: boolean;
    last_seq: number;
    model?: string;
    provider?: string;
    model_id?: string;
    context_window?: number;
    mirage_enabled?: boolean;
    time_context?: boolean;
    genui_enabled?: boolean;
  }> {
    return this.getJson('/health');
  }

  getSettings(): Promise<{
    model: string;
    provider: string;
    model_id: string;
    context_window: number;
    supported_efforts?: string[];
    default_effort?: string;
    mirage_enabled: boolean;
    time_context: boolean;
    genui_enabled?: boolean;
    permission_mode: string;
  }> {
    return this.getJson('/settings');
  }

  updateSettings(patch: {
    model?: string;
    provider?: string;
    api_key?: string;
    mirage_enabled?: boolean;
    time_context?: boolean;
    genui_enabled?: boolean;
  }): Promise<{
    ok: boolean;
    model: string;
    provider: string;
    model_id: string;
    context_window: number;
    supported_efforts?: string[];
    default_effort?: string;
    mirage_enabled: boolean;
    time_context: boolean;
    genui_enabled?: boolean;
  }> {
    return this.postJson('/settings', patch);
  }

  setThinkingDepth(
    sessionId: string,
    depth: 'off' | 'low' | 'medium' | 'high' | 'xhigh' | 'max',
  ): Promise<{
    session_id: string;
    thinking_depth: string;
    supported_efforts?: string[];
    default_effort?: string;
  }> {
    return this.postJson(`/sessions/${encodeURIComponent(sessionId)}/thinking`, { depth });
  }

  pinSession(sessionId: string, pinned = true): Promise<{ ok: boolean }> {
    return this.postJson(`/sessions/${encodeURIComponent(sessionId)}/pin`, { pinned });
  }

  archiveSession(sessionId: string, archived = true): Promise<{ ok: boolean }> {
    return this.postJson(`/sessions/${encodeURIComponent(sessionId)}/archive`, { archived });
  }

  presets(): Promise<{ presets: PresetInfo[] }> {
    return this.getJson('/presets');
  }

  extensions(): Promise<{
    plugins: Array<{ name: string; format: string; enabled: boolean; skills: string[]; mcp_servers: string[]; source: string }>;
    mcps: Array<{ name: string; transport: string; enabled: boolean; plugin: string; command: string; url: string }>;
  }> {
    return this.getJson('/extensions');
  }

  togglePlugin(name: string, enabled: boolean): Promise<{ ok: boolean; plugin: { name: string; enabled: boolean } }> {
    return this.postJson('/extensions/plugins/toggle', { name, enabled });
  }

  installPlugin(githubUrl: string): Promise<{ ok: boolean; plugin: { name: string; format: string; skills: string[]; mcp_servers: string[] } }> {
    return this.postJson('/extensions/plugins/install', { github_url: githubUrl });
  }

  toggleMcp(name: string, enabled: boolean): Promise<{ ok: boolean; mcp: { name: string; enabled: boolean } }> {
    return this.postJson('/extensions/mcps/toggle', { name, enabled });
  }

  providers(query = ''): Promise<{ total: number; providers: string[]; configured?: string[] }> {
    const q = query ? `?q=${encodeURIComponent(query)}` : '';
    return this.getJson(`/providers${q}`);
  }

  models(query = ''): Promise<{
    active: string;
    models: Array<{ provider: string; provider_name: string; model_id: string; model: string; context_window: number; active: boolean }>;
  }> {
    const q = query ? `?q=${encodeURIComponent(query)}` : '';
    return this.getJson(`/models${q}`);
  }

  getProvider(providerId: string): Promise<{
    id: string;
    name: string;
    base_url: string;
    env: string[];
    transport: string;
    has_api_key: boolean;
    models: string[];
  }> {
    return this.getJson(`/providers/${encodeURIComponent(providerId)}`);
  }

  sessions(): Promise<{ sessions: SessionInfo[] }> {
    return this.getJson('/sessions');
  }

  searchSessions(query: string): Promise<{ query: string; hits: SearchHit[] }> {
    return this.getJson(`/sessions/search?q=${encodeURIComponent(query)}`);
  }

  history(sessionId: string): Promise<{
    session_id: string;
    permission: PermissionState;
    messages: Array<{ role: string; content: string }>;
    events?: HarnessStreamEvent[];
  }> {
    return this.getJson(`/sessions/${encodeURIComponent(sessionId)}/history`);
  }

  revertSession(sessionId: string, userTurnIndex: number): Promise<{
    session_id: string;
    user_turn_index: number;
    reverted_prompt: string;
    removed_count: number;
    kept_count: number;
  }> {
    return this.postJson(`/sessions/${encodeURIComponent(sessionId)}/revert`, {
      user_turn_index: userTurnIndex,
    });
  }

  steerSession(sessionId: string, message: string): Promise<{
    ok: boolean;
    session_id: string;
    queued: number;
  }> {
    return this.postJson(`/sessions/${encodeURIComponent(sessionId)}/steer`, { message });
  }

  setPermission(sessionId: string, mode: string): Promise<{ session_id: string; permission: PermissionState }> {
    return this.postJson(`/sessions/${encodeURIComponent(sessionId)}/permission`, { mode });
  }

  cancelRun(runId: string): Promise<{ run_id: string; cancelled: boolean }> {
    return this.postJson(`/runs/${encodeURIComponent(runId)}/cancel`);
  }

  answerQuestion(
    questionId: string,
    payload: {
      answers?: Record<string, string>;
      selected?: string[];
      custom?: string;
      skipped?: boolean;
    },
  ): Promise<{ ok: boolean; question_id: string }> {
    return this.postJson('/questions/answer', { question_id: questionId, ...payload });
  }

  runSlashCommand(command: string, sessionId: string): Promise<{
    ok: boolean;
    command?: string;
    output?: string;
    title?: string;
    new_session_id?: string;
    run_prompt?: string;
    error?: string;
  }> {
    return this.postJson('/commands/run', { command, session_id: sessionId });
  }

  async *streamRun(
    prompt: string,
    opts: {
      sessionId: string;
      runId?: string;
      images?: Array<{ path?: string; data_base64?: string; mime_type?: string; filename?: string }>;
      signal?: AbortSignal;
    },
  ): AsyncGenerator<HarnessStreamEvent> {
    const resp = await fetch(`${this.baseUrl}/runs/stream`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'text/event-stream',
        ...(this.lastEventId > 0 ? { 'Last-Event-ID': String(this.lastEventId) } : {}),
      },
      body: JSON.stringify({
        prompt,
        session_id: opts.sessionId,
        ...(opts.runId ? { run_id: opts.runId } : {}),
        ...(opts.images && opts.images.length > 0 ? { images: opts.images } : {}),
      }),
      signal: opts.signal,
    });

    if (!resp.ok || !resp.body) {
      const text = await resp.text();
      throw new Error(`Stream failed (HTTP ${resp.status}): ${text}`);
    }

    for await (const frame of readSseStream(resp.body, (id) => {
      this.lastEventId = id;
    })) {
      if (frame.data && typeof frame.data === 'object') {
        yield frame.data as HarnessStreamEvent;
      }
    }
  }
}

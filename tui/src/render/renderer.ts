/** Live event renderer for the `micro-harness` TypeScript TUI. */

import type { HarnessStreamEvent } from '../network/client.ts';
import { theme } from './theme.ts';

export interface RenderState {
  sessionTitle: string;
  activeRunId: string;
  totalTokens: number;
  inThinking: boolean;
  inOutput: boolean;
  startedAt: number;
}

export function createRenderState(): RenderState {
  return {
    sessionTitle: 'New session',
    activeRunId: '',
    totalTokens: 0,
    inThinking: false,
    inOutput: false,
    startedAt: 0,
  };
}

function flushLine(state: RenderState, out: (s: string) => void): void {
  if (state.inThinking || state.inOutput) {
    out('\n');
    state.inThinking = false;
    state.inOutput = false;
  }
}

export function renderEvent(
  ev: HarnessStreamEvent,
  state: RenderState,
  out: (chunk: string) => void = (s) => process.stdout.write(s),
): void {
  const data = ev.data ?? {};

  switch (ev.type) {
    case 'run.start':
      state.activeRunId = ev.run_id;
      state.startedAt = performance.now();
      return;

    case 'session.title':
      if (typeof data.title === 'string' && data.title) {
        state.sessionTitle = data.title;
      }
      return;

    case 'context.injection': {
      flushLine(state, out);
      const source = String(data.source ?? 'context');
      let suffix = '';
      if (source === 'mirage') {
        const hit = data.cache_hit ? 'cached' : 'fresh';
        suffix = ` · ${String(data.image_id ?? '')} (${hit})`;
      } else if (source === 'agent-instructions' && Array.isArray(data.files) && data.files.length > 0) {
        suffix = ` · ${data.files.join(', ')}`;
      } else if (source === 'time-context' && data.time_zone) {
        suffix = ` · ${String(data.time_zone)}`;
      } else if (source === 'repeat-tool-reminder') {
        suffix = ` · ${String(data.tool ?? '')} x${String(data.consecutive_calls ?? '')}`;
      }
      out(theme.magenta(`  ▸ Context injection · ${source}${suffix}\n`));
      return;
    }

    case 'thinking.delta': {
      if (!state.inThinking) {
        out(theme.italicDim('  thinking: '));
        state.inThinking = true;
      }
      out(theme.italicDim(String(data.delta ?? '')));
      return;
    }

    case 'token.delta': {
      if (state.inThinking) {
        out('\n');
        state.inThinking = false;
      }
      if (!state.inOutput) {
        out(theme.green('  ● '));
        state.inOutput = true;
      }
      out(String(data.delta ?? ''));
      return;
    }

    case 'tool.call': {
      flushLine(state, out);
      const argsStr = JSON.stringify(data.args ?? {}).slice(0, 120);
      out(theme.cyan(`  ⚙ ${String(data.name ?? 'tool')} `) + theme.dim(`${argsStr}\n`));
      return;
    }

    case 'tool.result': {
      const ok = Boolean(data.ok);
      const tag = ok ? theme.green('ok') : theme.red('err');
      const spill = data.spill_ref ? theme.yellow(' [spilled]') : '';
      out(`    ↳ ${tag} ${String(data.name ?? 'tool')}${spill}\n`);
      return;
    }

    case 'todo.updated': {
      flushLine(state, out);
      const todos = Array.isArray(data.todos) ? data.todos : [];
      out(theme.bold(`  ☐ Todo (${todos.length}):\n`));
      for (const item of todos as Array<{ content?: string; status?: string }>) {
        const mark =
          item.status === 'completed'
            ? theme.green('x')
            : item.status === 'in_progress'
              ? theme.yellow('~')
              : ' ';
        out(`    [${mark}] ${String(item.content ?? '')}\n`);
      }
      return;
    }

    case 'permission.mode':
      flushLine(state, out);
      out(theme.yellow(`  ⛨ Permission -> ${String(data.label ?? data.mode ?? '')}\n`));
      return;

    case 'ui.question': {
      flushLine(state, out);
      const q = String(data.question ?? '').trim();
      const opts = Array.isArray(data.options) ? data.options.map((o) => String(o)) : [];
      if (q) {
        out(theme.yellow(`  ? ${q}\n`));
        if (opts.length > 0) {
          out(theme.dim(`    Options: ${opts.join(' | ')}\n`));
        }
      }
      return;
    }

    case 'error':
      flushLine(state, out);
      out(theme.red(`  ✗ error: ${String(data.error ?? 'unknown error')}\n`));
      return;

    case 'run.end': {
      flushLine(state, out);
      const usage = (data.usage ?? {}) as Record<string, number>;
      const total = Number(usage.total_tokens ?? 0);
      state.totalTokens += total;
      const elapsed = state.startedAt > 0 ? Math.round(performance.now() - state.startedAt) : 0;
      out(
        theme.dim(
          `  └─ ${String(data.status ?? 'done')} · ${elapsed}ms · in=${usage.input_tokens ?? 0} out=${usage.output_tokens ?? 0} total=${total}\n`,
        ),
      );
      state.activeRunId = '';
      return;
    }

    default:
      return;
  }
}

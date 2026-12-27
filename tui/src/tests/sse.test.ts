import assert from 'node:assert/strict';
import http from 'node:http';
import test from 'node:test';
import { HarnessClient, parseSseBlock } from '../network/client.ts';
import { parseInputChunk } from '../input/parser.ts';
import { renderMarkdownLines, wrapAnsiLine } from '../render/markdown.ts';
import { createRenderState, renderEvent } from '../render/renderer.ts';

test('parseSseBlock handles id, event, and JSON data', () => {
  const parsed = parseSseBlock('id: 7\nevent: token.delta\ndata: {"seq":7,"delta":"hi"}');
  assert.ok(parsed);
  assert.equal(parsed.id, 7);
  assert.equal(parsed.event, 'token.delta');
  assert.deepEqual(parsed.data, { seq: 7, delta: 'hi' });
});

test('renderEvent formats context.injection, tokens, tools, and todos', () => {
  const state = createRenderState();
  const chunks: string[] = [];
  const out = (s: string) => chunks.push(s);

  renderEvent(
    {
      seq: 1,
      type: 'context.injection',
      run_id: 'r1',
      agent_id: 'a1',
      session_id: 's1',
      data: { source: 'mirage', image_id: 'img_abc', cache_hit: true },
      ts: 1,
    },
    state,
    out,
  );
  renderEvent(
    {
      seq: 2,
      type: 'token.delta',
      run_id: 'r1',
      agent_id: 'a1',
      session_id: 's1',
      data: { delta: 'Hello TS TUI!' },
      ts: 2,
    },
    state,
    out,
  );
  renderEvent(
    {
      seq: 3,
      type: 'run.end',
      run_id: 'r1',
      agent_id: 'a1',
      session_id: 's1',
      data: { status: 'completed', usage: { input_tokens: 10, output_tokens: 5, total_tokens: 15 } },
      ts: 3,
    },
    state,
    out,
  );

  const joined = chunks.join('');
  assert.match(joined, /Context injection · mirage · img_abc \(cached\)/);
  assert.match(joined, /Hello TS TUI!/);
  assert.match(joined, /total=15/);
  assert.equal(state.totalTokens, 15);
});

test('HarnessClient streams SSE over HTTP and tracks Last-Event-ID', async () => {
  const server = http.createServer((req, res) => {
    if (req.url === '/health') {
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ ok: true, last_seq: 2 }));
      return;
    }
    if (req.url === '/runs/stream' && req.method === 'POST') {
      res.writeHead(200, { 'Content-Type': 'text/event-stream' });
      res.write(
        'id: 1\nevent: token.delta\ndata: {"seq":1,"type":"token.delta","run_id":"r1","agent_id":"a","session_id":"s","data":{"delta":"ok"},"ts":1}\n\n',
      );
      res.write(
        'id: 2\nevent: run.end\ndata: {"seq":2,"type":"run.end","run_id":"r1","agent_id":"a","session_id":"s","data":{"status":"completed","usage":{"total_tokens":3}},"ts":2}\n\n',
      );
      res.end();
      return;
    }
    res.writeHead(404);
    res.end();
  });

  await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve));
  const addr = server.address() as { port: number };
  const client = new HarnessClient(`http://127.0.0.1:${addr.port}`);
  try {
    const h = await client.health();
    assert.equal(h.ok, true);
    const seen: string[] = [];
    for await (const ev of client.streamRun('hi', { sessionId: 's' })) {
      seen.push(ev.type);
    }
    assert.deepEqual(seen, ['token.delta', 'run.end']);
    assert.equal(client.lastEventId, 2);
  } finally {
    await new Promise<void>((resolve) => server.close(() => resolve()));
  }
});

test('parseInputChunk decodes keyboard shortcuts and SGR mouse events', () => {
  const wheelUp = parseInputChunk('\x1b[<64;40;12M');
  assert.deepEqual(wheelUp, [{ kind: 'mouse', button: 'wheel_up', action: 'press', col: 40, row: 12 }]);

  const leftClick = parseInputChunk('\x1b[<0;85;1M');
  assert.deepEqual(leftClick, [{ kind: 'mouse', button: 'left', action: 'press', col: 85, row: 1 }]);

  const ctrlP = parseInputChunk('\x10');
  assert.equal(ctrlP[0].kind, 'key');
  if (ctrlP[0].kind === 'key') {
    assert.equal(ctrlP[0].ctrl, true);
    assert.equal(ctrlP[0].name, 'p');
  }

  const shiftEnter = parseInputChunk('\x1b[13;2u');
  assert.equal(shiftEnter[0].kind, 'key');
  if (shiftEnter[0].kind === 'key') {
    assert.equal(shiftEnter[0].name, 'enter');
    assert.equal(shiftEnter[0].shift, true);
  }
});

test('renderMarkdownLines wraps long paragraphs, bullets, and styled spans without truncation', () => {
  const strip = (s: string) => s.replace(/\x1b\[[0-9;]*m/g, '');
  const md = [
    '- It is a **tall, narrow screenshot** of a dark-themed file listing that wraps cleanly across lines.',
    '  - Nested bullet with `inline_code_token` and several extra words to force wrapping.',
    'So nothing unusual: it is your dev workspace containing open-source agent projects.',
  ].join('\n');

  const lines = renderMarkdownLines(md, 40);
  assert.ok(lines.length >= 7, `expected wrapped lines, got ${lines.length}`);
  for (const ln of lines) {
    const plain = strip(ln);
    assert.ok(plain.length <= 40, `line exceeded width 40: "${plain}" (${plain.length})`);
    assert.ok(!plain.includes('…'), `line was truncated: "${plain}"`);
  }
  assert.ok(lines.some((l) => l.includes('\x1b[1m')), 'expected bold ANSI code preserved');
  assert.ok(lines.some((l) => l.includes('\x1b[38;5;222m')), 'expected inline code ANSI preserved');

  // Continuation line of nested bullet should stay indented
  const nestedIdx = lines.findIndex((l) => strip(l).startsWith('  • '));
  assert.ok(nestedIdx >= 0);
  assert.ok(strip(lines[nestedIdx + 1]).startsWith('    '));

  // wrapAnsiLine preserves active SGR on wrapped continuation lines
  const styled = wrapAnsiLine('\x1b[1malpha beta gamma delta\x1b[0m', 12);
  assert.equal(styled.length, 2);
  assert.ok(styled[1].startsWith('\x1b[1m'));
});

test('vim mode, keybindings, suggestions, and terminal notifications work cleanly', async () => {
  const { createVimState, stepVimKey } = await import('../input/vim.ts');
  const { loadKeybindings } = await import('../input/keybindings.ts');
  const { getCommandSuggestions, searchPromptHistory } = await import('../input/suggestions.ts');
  const { sendTerminalNotification } = await import('../os/notify.ts');

  const st = createVimState('insert');
  let r = stepVimKey(st, 'hello world', 11, 'escape');
  assert.equal(r.state.mode, 'normal');
  r = stepVimKey(r.state, r.text, 0, 'd');
  r = stepVimKey(r.state, r.text, 0, 'w');
  assert.equal(r.text, 'world');
  r = stepVimKey(r.state, r.text, r.cursor, 'u');
  assert.equal(r.text, 'hello world');

  const kb = loadKeybindings('/nonexistent/keybindings.json');
  assert.equal(kb.merged.Global['ctrl+r'], 'history:search');

  const cmds = getCommandSuggestions([{ cmd: '/review', desc: 'Code review' }, { cmd: '/stats', desc: 'Stats' }], 'rev');
  assert.equal(cmds.length, 1);
  assert.equal(cmds[0]!.value, '/review');

  const hist = searchPromptHistory(['first prompt', 'fix auth bug', 'deploy app'], 'auth');
  assert.equal(hist[0]!.value, 'fix auth bug');

  let out = '';
  const method = sendTerminalNotification('Done', 'Micro Harness', 'iterm2', (s) => {
    out += s;
  });
  assert.equal(method, 'iterm2');
  assert.equal(out.includes('Micro Harness: Done'), true);
});

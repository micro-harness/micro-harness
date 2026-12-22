#!/usr/bin/env node
/** Production OpenCode-style TypeScript TUI for `micro-harness`. */

import { OpenCodeTUI } from './app.ts';
import { HarnessClient } from './client.ts';
import { theme } from './theme.ts';

function parseArgs(argv: string[]): { url: string; sessionId: string } {
  let url = 'http://127.0.0.1:8765';
  let sessionId = `sess_${Math.random().toString(16).slice(2, 14)}`;
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === '--url' && argv[i + 1]) url = argv[++i];
    else if (argv[i] === '--session' && argv[i + 1]) sessionId = argv[++i];
  }
  return { url, sessionId };
}

async function main(): Promise<void> {
  const opts = parseArgs(process.argv.slice(2));
  const client = new HarnessClient(opts.url);

  try {
    const h = await client.health();
    if (!h.ok) throw new Error('Server reported unhealthy');
  } catch (err) {
    console.error(theme.red(`Cannot connect to micro-harness server at ${opts.url}: ${String(err)}`));
    console.error(theme.dim('Start it first: python -m harness.server --model nvidia:qwen/qwen4-35b-a3b --coding-tools'));
    process.exit(1);
  }

  const app = new OpenCodeTUI(client, opts.url, opts.sessionId);
  await app.start();
}

main();

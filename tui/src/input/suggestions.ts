/** Workspace `@file` autocomplete, `/command` typeahead, and `Ctrl+R` history search (zero deps). */

import fs from 'node:fs';
import path from 'node:path';

export interface SuggestionItem {
  value: string;
  label: string;
  detail?: string;
  kind: 'file' | 'command' | 'history';
}

const SKIP_DIRS = new Set([
  '.git',
  'node_modules',
  '__pycache__',
  '.venv',
  'venv',
  'dist',
  'build',
  '.pytest_cache',
  '.micro_harness_data',
]);

let cachedRoot = '';
let cachedAt = 0;
let cachedFiles: string[] = [];

export function clearFileSuggestionCache(): void {
  cachedRoot = '';
  cachedAt = 0;
  cachedFiles = [];
}

function scanWorkspaceFiles(rootDir: string, maxFiles = 2000): string[] {
  const now = Date.now();
  if (cachedRoot === rootDir && now - cachedAt < 5000 && cachedFiles.length > 0) {
    return cachedFiles;
  }
  const results: string[] = [];
  const stack: string[] = [rootDir];
  while (stack.length > 0 && results.length < maxFiles) {
    const dir = stack.pop()!;
    let entries: fs.Dirent[];
    try {
      entries = fs.readdirSync(dir, { withFileTypes: true });
    } catch {
      continue;
    }
    for (const ent of entries) {
      if (results.length >= maxFiles) break;
      if (ent.isDirectory()) {
        if (!SKIP_DIRS.has(ent.name)) stack.push(path.join(dir, ent.name));
      } else if (ent.isFile()) {
        const rel = path.relative(rootDir, path.join(dir, ent.name)).replace(/\\/g, '/');
        results.push(rel);
      }
    }
  }
  results.sort();
  cachedRoot = rootDir;
  cachedAt = now;
  cachedFiles = results;
  return results;
}

function fuzzyScore(candidate: string, query: string): number {
  if (!query) return 1;
  const c = candidate.toLowerCase();
  const q = query.toLowerCase();
  if (c === q) return 1000;
  if (path.basename(c).startsWith(q)) return 800 - c.length * 0.1;
  if (c.includes(q)) return 500 - c.indexOf(q) - c.length * 0.05;
  let qi = 0;
  let score = 0;
  for (let i = 0; i < c.length && qi < q.length; i++) {
    if (c[i] === q[qi]) {
      qi++;
      score += 10;
    }
  }
  return qi === q.length ? score : -1;
}

export function getFileSuggestions(rootDir: string, query: string, limit = 8): SuggestionItem[] {
  const files = scanWorkspaceFiles(rootDir);
  const scored: Array<{ score: number; file: string }> = [];
  for (const f of files) {
    const sc = fuzzyScore(f, query);
    if (sc > 0) scored.push({ score: sc, file: f });
  }
  scored.sort((a, b) => b.score - a.score);
  return scored.slice(0, limit).map(({ file }) => ({
    value: `@${file}`,
    label: file,
    kind: 'file',
  }));
}

export function getCommandSuggestions(
  commands: ReadonlyArray<{ cmd: string; desc: string }>,
  prefix: string,
  limit = 8,
): SuggestionItem[] {
  const q = prefix.trim().toLowerCase();
  return commands
    .filter(c => c.cmd.toLowerCase().includes(q) || c.desc.toLowerCase().includes(q))
    .slice(0, limit)
    .map(c => ({ value: c.cmd, label: c.cmd, detail: c.desc, kind: 'command' }));
}

export function searchPromptHistory(history: ReadonlyArray<string>, query: string, limit = 8): SuggestionItem[] {
  const q = query.trim().toLowerCase();
  const out: SuggestionItem[] = [];
  const seen = new Set<string>();
  for (let i = history.length - 1; i >= 0 && out.length < limit; i--) {
    const item = history[i]!;
    if (seen.has(item)) continue;
    if (!q || item.toLowerCase().includes(q)) {
      seen.add(item);
      out.push({ value: item, label: item.slice(0, 72), kind: 'history' });
    }
  }
  return out;
}

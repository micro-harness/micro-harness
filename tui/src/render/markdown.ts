/** Zero-dependency ANSI markdown renderer for assistant responses. */

const c = {
  bold: (s: string) => `\x1b[1m${s}\x1b[0m`,
  italic: (s: string) => `\x1b[3m${s}\x1b[0m`,
  cyan: (s: string) => `\x1b[36m${s}\x1b[0m`,
  dim: (s: string) => `\x1b[2m${s}\x1b[0m`,
  code: (s: string) => `\x1b[38;5;222m${s}\x1b[0m`,
  codeBlock: (s: string) => `\x1b[38;5;151m${s}\x1b[0m`,
  green: (s: string) => `\x1b[32m${s}\x1b[0m`,
  red: (s: string) => `\x1b[31m${s}\x1b[0m`,
  heading: (s: string) => `\x1b[1;36m${s}\x1b[0m`,
};

function renderInline(text: string): string {
  // Inline code first so asterisks inside backticks stay literal
  const parts = text.split(/(`[^`]+`)/g);
  return parts
    .map((part) => {
      if (part.startsWith('`') && part.endsWith('`') && part.length >= 2) {
        return c.code(part.slice(1, -1));
      }
      let out = part.replace(/\*\*([^*]+)\*\*/g, (_, m: string) => c.bold(m));
      out = out.replace(/__([^_]+)__/g, (_, m: string) => c.bold(m));
      out = out.replace(/(^|[^\*])\*([^\*\n]+)\*/g, (_, pre: string, m: string) => `${pre}${c.italic(m)}`);
      return out;
    })
    .join('');
}

const ANSI_RE = /\x1b\[[0-9;]*m/g;

function stripAnsi(s: string): string {
  return s.replace(ANSI_RE, '');
}

function visibleLen(s: string): number {
  return stripAnsi(s).length;
}

/**
 * Word-wrap a single line that may contain ANSI SGR escape sequences.
 * Preserves active SGR formatting across line breaks and closes with reset
 * at the end of wrapped lines so styles never bleed into borders or sidebars.
 */
export function wrapAnsiLine(line: string, width: number, contIndent = ''): string[] {
  const maxW = Math.max(8, width);
  if (visibleLen(line) <= maxW) return [line];

  const contW = visibleLen(contIndent);
  const contLimit = Math.max(4, maxW - contW);

  // Split into alternating ANSI sequences and whitespace/word tokens
  const tokens: Array<{ kind: 'ansi' | 'space' | 'word'; value: string }> = [];
  let lastIdx = 0;
  ANSI_RE.lastIndex = 0;
  let m: RegExpExecArray | null;
  const pushText = (txt: string) => {
    const parts = txt.match(/\s+|\S+/g);
    if (!parts) return;
    for (const p of parts) {
      tokens.push({ kind: /^\s+$/.test(p) ? 'space' : 'word', value: p });
    }
  };
  while ((m = ANSI_RE.exec(line)) !== null) {
    if (m.index > lastIdx) pushText(line.slice(lastIdx, m.index));
    tokens.push({ kind: 'ansi', value: m[0] });
    lastIdx = m.index + m[0].length;
  }
  if (lastIdx < line.length) pushText(line.slice(lastIdx));

  const lines: string[] = [];
  let cur = '';
  let curLen = 0;
  let lineLimit = maxW;
  let activeSgr = '';
  let pendingSpace = '';

  const updateSgr = (seq: string) => {
    if (seq === '\x1b[0m' || seq === '\x1b[m') activeSgr = '';
    else activeSgr += seq;
  };

  const flushLine = () => {
    lines.push(activeSgr ? `${cur}\x1b[0m` : cur);
    lineLimit = contLimit;
    cur = contIndent + activeSgr;
    curLen = 0;
    pendingSpace = '';
  };

  for (const tok of tokens) {
    if (tok.kind === 'ansi') {
      updateSgr(tok.value);
      cur += tok.value;
      continue;
    }
    if (tok.kind === 'space') {
      if (curLen > 0) pendingSpace += tok.value;
      else if (lines.length === 0) {
        // Preserve leading indentation on the first line
        cur += tok.value;
        curLen += tok.value.length;
      }
      continue;
    }

    // tok.kind === 'word'
    let word = tok.value;
    if (pendingSpace) {
      if (curLen + pendingSpace.length + word.length <= lineLimit) {
        cur += pendingSpace;
        curLen += pendingSpace.length;
        pendingSpace = '';
      } else {
        flushLine();
      }
    }

    while (word.length > 0) {
      const avail = lineLimit - curLen;
      if (word.length <= avail) {
        cur += word;
        curLen += word.length;
        break;
      }
      if (curLen > 0) {
        flushLine();
        continue;
      }
      // Single word longer than lineLimit: hard-break
      cur += word.slice(0, lineLimit);
      curLen += lineLimit;
      word = word.slice(lineLimit);
      if (word.length > 0) flushLine();
    }
  }

  if (curLen > 0 || lines.length === 0) {
    lines.push(activeSgr && !cur.endsWith('\x1b[0m') ? `${cur}\x1b[0m` : cur);
  }
  return lines;
}

export function renderMarkdownLines(text: string, width: number): string[] {
  const maxW = Math.max(16, width);
  const out: string[] = [];
  let inFence = false;
  let fenceLang = '';
  const allLines = text.split('\n');

  for (let li = 0; li < allLines.length; li++) {
    const rawLine = allLines[li];
    const trimmed = rawLine.trimStart();
    const leadSpaces = rawLine.length - trimmed.length;
    const baseIndent = leadSpaces > 0 ? ' '.repeat(Math.min(leadSpaces, 8)) : '';

    if (trimmed.startsWith('```')) {
      inFence = !inFence;
      fenceLang = inFence ? trimmed.slice(3).trim().toLowerCase() : '';
      out.push(c.dim(inFence ? `┌─ ${fenceLang || 'code'}` : '└─'));
      continue;
    }
    if (inFence) {
      const prefix = c.dim('│ ');
      let body = c.codeBlock(rawLine);
      if (fenceLang === 'diff') {
        if (rawLine.startsWith('+') && !rawLine.startsWith('+++')) body = c.green(rawLine);
        else if (rawLine.startsWith('-') && !rawLine.startsWith('---')) body = c.red(rawLine);
        else if (rawLine.startsWith('@@')) body = c.cyan(rawLine);
      }
      out.push(...wrapAnsiLine(prefix + body, maxW, prefix));
      continue;
    }

    // Markdown table block detection
    if (trimmed.startsWith('|') && trimmed.endsWith('|') && li + 1 < allLines.length && /^\|[\s:|-]+\|$/.test(allLines[li + 1].trim())) {
      const parseRow = (r: string) => r.trim().slice(1, -1).split('|').map((cell) => cell.trim());
      const headers = parseRow(trimmed);
      const rows: string[][] = [];
      li += 2;
      while (li < allLines.length && allLines[li].trim().startsWith('|') && allLines[li].trim().endsWith('|')) {
        rows.push(parseRow(allLines[li]));
        li += 1;
      }
      li -= 1;
      const colWidths = headers.map((h, ci) => Math.min(28, Math.max(h.length, ...rows.map((r) => (r[ci] ?? '').length))));
      const fmtRow = (cells: string[], isHead: boolean) =>
        cells.map((cell, ci) => {
          const w = colWidths[ci] ?? 10;
          const clipped = cell.length > w ? cell.slice(0, Math.max(1, w - 1)) + '…' : cell.padEnd(w);
          return isHead ? c.bold(clipped) : renderInline(clipped);
        }).join(c.dim(' │ '));
      out.push(...wrapAnsiLine(fmtRow(headers, true), maxW, ''));
      out.push(c.dim(colWidths.map((w) => '─'.repeat(w)).join('─┼─')));
      for (const r of rows) {
        out.push(...wrapAnsiLine(fmtRow(r, false), maxW, ''));
      }
      continue;
    }

    const hMatch = /^(#{1,4})\s+(.*)$/.exec(trimmed);
    if (hMatch) {
      out.push(...wrapAnsiLine(c.heading(renderInline(hMatch[2])), maxW, ''));
      continue;
    }

    const bMatch = /^[-*]\s+(.*)$/.exec(trimmed);
    if (bMatch) {
      const rendered = `${baseIndent}• ${renderInline(bMatch[1])}`;
      out.push(...wrapAnsiLine(rendered, maxW, `${baseIndent}  `));
      continue;
    }

    const nMatch = /^(\d+)\.\s+(.*)$/.exec(trimmed);
    if (nMatch) {
      const marker = `${nMatch[1]}. `;
      const rendered = `${baseIndent}${c.cyan(nMatch[1] + '.')} ${renderInline(nMatch[2])}`;
      out.push(...wrapAnsiLine(rendered, maxW, `${baseIndent}${' '.repeat(marker.length)}`));
      continue;
    }

    out.push(...wrapAnsiLine(renderInline(rawLine), maxW, baseIndent));
  }

  return out;
}

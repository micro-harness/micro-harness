/** Minimal NO_COLOR-aware ANSI styling helpers (zero dependencies). */

const USE_COLOR = !process.env.NO_COLOR && process.stdout.isTTY !== false;

function wrap(code: string, text: string): string {
  return USE_COLOR ? `\x1b[${code}m${text}\x1b[0m` : text;
}

export const theme = {
  bold: (s: string) => wrap('1', s),
  dim: (s: string) => wrap('2', s),
  italicDim: (s: string) => wrap('2;3', s),
  cyan: (s: string) => wrap('36', s),
  green: (s: string) => wrap('32', s),
  yellow: (s: string) => wrap('33', s),
  red: (s: string) => wrap('31', s),
  magenta: (s: string) => wrap('35', s),
  rule: (width = 72) => wrap('36', '─'.repeat(Math.max(20, Math.min(width, 100)))),
};

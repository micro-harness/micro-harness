/** Zero-dependency 24-bit truecolor OpenCode-style theme palettes. */

export interface Palette {
  id: string;
  label: string;
  bgBase: string;
  bgPanel: string;
  bgTab: string;
  bgSel: string;
  accent: string;
  gold: string;
  text: string;
  muted: string;
  dim: string;
  border: string;
  green: string;
  red: string;
  cyan: string;
}

export const PALETTES: Record<string, Palette> = {
  opencode: {
    id: 'opencode',
    label: 'OpenCode Dark',
    bgBase: '#0d0f14',
    bgPanel: '#161922',
    bgTab: '#202430',
    bgSel: '#2c3244',
    accent: '#a78bfa',
    gold: '#e0a958',
    text: '#e6e9ef',
    muted: '#8f96a8',
    dim: '#5e6578',
    border: '#252a38',
    green: '#7ed6a5',
    red: '#f07c7c',
    cyan: '#7dcfff',
  },
  'tokyo-night': {
    id: 'tokyo-night',
    label: 'Tokyo Night',
    bgBase: '#1a1b26',
    bgPanel: '#222436',
    bgTab: '#292e42',
    bgSel: '#343b58',
    accent: '#bb9af7',
    gold: '#e0af68',
    text: '#c0caf5',
    muted: '#7a88cf',
    dim: '#565f89',
    border: '#2f3549',
    green: '#9ece6a',
    red: '#f7768e',
    cyan: '#7dcfff',
  },
  catppuccin: {
    id: 'catppuccin',
    label: 'Catppuccin Mocha',
    bgBase: '#11111b',
    bgPanel: '#1e1e2e',
    bgTab: '#2a2b3d',
    bgSel: '#313244',
    accent: '#cba6f7',
    gold: '#f9e2af',
    text: '#cdd6f4',
    muted: '#9399b2',
    dim: '#6c7086',
    border: '#313244',
    green: '#a6e3a1',
    red: '#f38ba8',
    cyan: '#89dceb',
  },
  kanagawa: {
    id: 'kanagawa',
    label: 'Kanagawa Wave',
    bgBase: '#16161d',
    bgPanel: '#1f1f28',
    bgTab: '#2a2a37',
    bgSel: '#363646',
    accent: '#957fb8',
    gold: '#e6c384',
    text: '#dcd7ba',
    muted: '#9cabca',
    dim: '#727169',
    border: '#2a2a37',
    green: '#98bb6c',
    red: '#e46876',
    cyan: '#7fb4ca',
  },
  nord: {
    id: 'nord',
    label: 'Nord',
    bgBase: '#242933',
    bgPanel: '#2e3440',
    bgTab: '#3b4252',
    bgSel: '#434c5e',
    accent: '#b48ead',
    gold: '#ebcb8b',
    text: '#eceff4',
    muted: '#a5b1c2',
    dim: '#616e88',
    border: '#3b4252',
    green: '#a3be8c',
    red: '#bf616a',
    cyan: '#88c0d0',
  },
};

export const PALETTE_IDS = Object.keys(PALETTES);

function hexToRgb(hex: string): [number, number, number] {
  const h = hex.replace('#', '');
  return [
    parseInt(h.slice(0, 2), 16),
    parseInt(h.slice(2, 4), 16),
    parseInt(h.slice(4, 6), 16),
  ];
}

export function fg(hex: string, s: string): string {
  const [r, g, b] = hexToRgb(hex);
  return `\x1b[38;2;${r};${g};${b}m${s}\x1b[0m`;
}

export function fgBold(hex: string, s: string): string {
  const [r, g, b] = hexToRgb(hex);
  return `\x1b[1;38;2;${r};${g};${b}m${s}\x1b[0m`;
}

export function fgItalic(hex: string, s: string): string {
  const [r, g, b] = hexToRgb(hex);
  return `\x1b[3;38;2;${r};${g};${b}m${s}\x1b[0m`;
}

export function bgLine(hex: string, s: string): string {
  const [r, g, b] = hexToRgb(hex);
  // Paint background and keep inner ANSI fg codes crisp by re-applying bg after every reset
  const rebg = s.replace(/\x1b\[0m/g, `\x1b[0;48;2;${r};${g};${b}m`);
  return `\x1b[48;2;${r};${g};${b}m${rebg}\x1b[0m`;
}

export function bgFg(bgHex: string, fgHex: string, s: string): string {
  const [br, bg, bb] = hexToRgb(bgHex);
  const [fr, fgC, fb] = hexToRgb(fgHex);
  return `\x1b[48;2;${br};${bg};${bb};38;2;${fr};${fgC};${fb}m${s}\x1b[0m`;
}

export function shortHomePath(p: string, home: string): string {
  const norm = p.replace(/\\/g, '/');
  const normHome = home.replace(/\\/g, '/').replace(/\/+$/, '');
  if (normHome && norm.toLowerCase().startsWith(normHome.toLowerCase())) {
    return '~' + norm.slice(normHome.length);
  }
  return norm;
}

export function formatCtxCompact(tokens: number): string {
  if (tokens >= 1_000_000) return `${(tokens / 1_000_000).toFixed(1)}M`;
  if (tokens >= 1_000) return `${(tokens / 1_000).toFixed(1)}K`;
  return String(tokens);
}

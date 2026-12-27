// Copyright (c) 2026 TrixSec - MIT License
// File: web-app/src/utils/syntaxHighlight.ts - Lightweight zero-dep syntax tokenizer and frontmatter parser.

export type TokenType =
  | 'plain'
  | 'kw'
  | 'str'
  | 'num'
  | 'com'
  | 'fn'
  | 'type'
  | 'op'
  | 'prop'
  | 'tag'
  | 'var'
  | 'meta'
  | 'add'
  | 'del';

export interface CodeToken {
  type: TokenType;
  text: string;
}

const EXT_TO_LANG: Record<string, string> = {
  '.ts': 'typescript',
  '.tsx': 'tsx',
  '.mts': 'typescript',
  '.cts': 'typescript',
  '.js': 'javascript',
  '.jsx': 'jsx',
  '.mjs': 'javascript',
  '.cjs': 'javascript',
  '.py': 'python',
  '.pyi': 'python',
  '.json': 'json',
  '.jsonc': 'json',
  '.md': 'markdown',
  '.mdx': 'markdown',
  '.markdown': 'markdown',
  '.css': 'css',
  '.scss': 'css',
  '.less': 'css',
  '.html': 'html',
  '.htm': 'html',
  '.xml': 'xml',
  '.svg': 'xml',
  '.sh': 'bash',
  '.bash': 'bash',
  '.zsh': 'bash',
  '.ps1': 'powershell',
  '.psm1': 'powershell',
  '.bat': 'bash',
  '.cmd': 'bash',
  '.yml': 'yaml',
  '.yaml': 'yaml',
  '.toml': 'toml',
  '.ini': 'toml',
  '.cfg': 'toml',
  '.env': 'toml',
  '.rs': 'rust',
  '.go': 'go',
  '.sql': 'sql',
  '.c': 'c',
  '.h': 'c',
  '.cpp': 'cpp',
  '.hpp': 'cpp',
  '.cc': 'cpp',
  '.java': 'java',
  '.kt': 'java',
  '.rb': 'python',
  '.php': 'javascript',
  '.diff': 'diff',
  '.patch': 'diff',
};

const ALIAS_TO_LANG: Record<string, string> = {
  ts: 'typescript',
  tsx: 'tsx',
  js: 'javascript',
  jsx: 'jsx',
  py: 'python',
  python3: 'python',
  sh: 'bash',
  shell: 'bash',
  zsh: 'bash',
  powershell: 'powershell',
  pwsh: 'powershell',
  ps1: 'powershell',
  yml: 'yaml',
  md: 'markdown',
  mdx: 'markdown',
  rs: 'rust',
  golang: 'go',
  html: 'html',
  xml: 'xml',
  svg: 'xml',
  css: 'css',
  scss: 'css',
  json: 'json',
  jsonc: 'json',
  toml: 'toml',
  ini: 'toml',
  sql: 'sql',
  diff: 'diff',
  patch: 'diff',
  c: 'c',
  cpp: 'cpp',
  'c++': 'cpp',
  java: 'java',
  go: 'go',
  rust: 'rust',
  typescript: 'typescript',
  javascript: 'javascript',
  python: 'python',
  yaml: 'yaml',
  markdown: 'markdown',
  bash: 'bash',
};

export function detectLanguage(pathOrLang: string): string {
  const s = (pathOrLang || '').trim();
  if (!s) return 'text';
  const low = s.toLowerCase();
  if (ALIAS_TO_LANG[low]) return ALIAS_TO_LANG[low];
  const base = low.split(/[\\/]/).pop() || low;
  if (base === 'dockerfile' || base.startsWith('dockerfile.')) return 'bash';
  if (base === 'makefile') return 'bash';
  if (base === '.gitignore' || base === '.dockerignore' || base === '.env' || base.startsWith('.env.')) return 'toml';
  const dot = base.lastIndexOf('.');
  if (dot >= 0) {
    const ext = base.slice(dot);
    if (EXT_TO_LANG[ext]) return EXT_TO_LANG[ext];
  }
  return 'text';
}

export function isMarkdownFile(path: string): boolean {
  const low = (path || '').toLowerCase();
  return low.endsWith('.md') || low.endsWith('.mdx') || low.endsWith('.markdown');
}

const KEYWORDS: Record<string, Set<string>> = {
  js: new Set([
    'async', 'await', 'break', 'case', 'catch', 'class', 'const', 'continue', 'debugger',
    'default', 'delete', 'do', 'else', 'enum', 'export', 'extends', 'finally', 'for',
    'from', 'function', 'if', 'implements', 'import', 'in', 'instanceof', 'interface',
    'let', 'new', 'of', 'package', 'private', 'protected', 'public', 'readonly', 'return',
    'static', 'super', 'switch', 'this', 'throw', 'try', 'type', 'typeof', 'var', 'void',
    'while', 'with', 'yield', 'as', 'keyof', 'infer', 'declare', 'namespace', 'module',
    'true', 'false', 'null', 'undefined', 'NaN', 'Infinity',
  ]),
  python: new Set([
    'and', 'as', 'assert', 'async', 'await', 'break', 'class', 'continue', 'def', 'del',
    'elif', 'else', 'except', 'finally', 'for', 'from', 'global', 'if', 'import', 'in',
    'is', 'lambda', 'nonlocal', 'not', 'or', 'pass', 'raise', 'return', 'try', 'while',
    'with', 'yield', 'match', 'case', 'True', 'False', 'None', 'self', 'cls',
  ]),
  rust: new Set([
    'as', 'async', 'await', 'break', 'const', 'continue', 'crate', 'dyn', 'else', 'enum',
    'extern', 'false', 'fn', 'for', 'if', 'impl', 'in', 'let', 'loop', 'match', 'mod',
    'move', 'mut', 'pub', 'ref', 'return', 'self', 'Self', 'static', 'struct', 'super',
    'trait', 'true', 'type', 'unsafe', 'use', 'where', 'while',
  ]),
  go: new Set([
    'break', 'case', 'chan', 'const', 'continue', 'default', 'defer', 'else', 'fallthrough',
    'for', 'func', 'go', 'goto', 'if', 'import', 'interface', 'map', 'package', 'range',
    'return', 'select', 'struct', 'switch', 'type', 'var', 'true', 'false', 'nil', 'iota',
  ]),
  sql: new Set([
    'select', 'from', 'where', 'insert', 'into', 'values', 'update', 'set', 'delete',
    'create', 'table', 'index', 'view', 'drop', 'alter', 'add', 'column', 'join', 'inner',
    'left', 'right', 'outer', 'on', 'group', 'by', 'order', 'asc', 'desc', 'limit', 'offset',
    'having', 'as', 'and', 'or', 'not', 'in', 'is', 'null', 'primary', 'key', 'foreign',
    'references', 'unique', 'default', 'distinct', 'union', 'all', 'case', 'when', 'then',
    'else', 'end', 'exists', 'like', 'between', 'with', 'if', 'autoincrement', 'pragma',
  ]),
  bash: new Set([
    'if', 'then', 'else', 'elif', 'fi', 'for', 'in', 'do', 'done', 'while', 'until', 'case',
    'esac', 'function', 'return', 'local', 'export', 'unset', 'readonly', 'shift', 'exit',
    'echo', 'printf', 'cd', 'pwd', 'set', 'source', 'true', 'false', 'param', 'foreach',
  ]),
  c: new Set([
    'auto', 'break', 'case', 'char', 'const', 'continue', 'default', 'do', 'double', 'else',
    'enum', 'extern', 'float', 'for', 'goto', 'if', 'inline', 'int', 'long', 'register',
    'return', 'short', 'signed', 'sizeof', 'static', 'struct', 'switch', 'typedef', 'union',
    'unsigned', 'void', 'volatile', 'while', 'class', 'namespace', 'template', 'typename',
    'public', 'private', 'protected', 'virtual', 'override', 'new', 'delete', 'try', 'catch',
    'throw', 'nullptr', 'true', 'false', 'final', 'extends', 'implements', 'import', 'package',
    'boolean', 'throws', 'synchronized', 'abstract',
  ]),
};

function langFamily(lang: string): string {
  if (lang === 'typescript' || lang === 'tsx' || lang === 'javascript' || lang === 'jsx') return 'js';
  if (lang === 'python') return 'python';
  if (lang === 'rust') return 'rust';
  if (lang === 'go') return 'go';
  if (lang === 'sql') return 'sql';
  if (lang === 'bash' || lang === 'powershell') return 'bash';
  if (lang === 'c' || lang === 'cpp' || lang === 'java') return 'c';
  return lang;
}

function tokenizeLineGeneric(
  line: string,
  lang: string,
  state: { blockComment: boolean; pyDocstring: string | null },
): CodeToken[] {
  const family = langFamily(lang);
  const tokens: CodeToken[] = [];
  const push = (type: TokenType, text: string) => {
    if (!text) return;
    const prev = tokens[tokens.length - 1];
    if (prev && prev.type === type) prev.text += text;
    else tokens.push({ type, text });
  };

  if (lang === 'diff') {
    if (line.startsWith('+++') || line.startsWith('---') || line.startsWith('@@')) {
      return [{ type: 'meta', text: line }];
    }
    if (line.startsWith('+')) return [{ type: 'add', text: line }];
    if (line.startsWith('-')) return [{ type: 'del', text: line }];
    return [{ type: 'plain', text: line }];
  }

  if (lang === 'markdown') {
    if (/^\s*#{1,6}\s/.test(line)) return [{ type: 'kw', text: line }];
    if (/^\s*```/.test(line)) return [{ type: 'meta', text: line }];
    if (/^\s*>\s?/.test(line)) return [{ type: 'com', text: line }];
    const re = /(`[^`]+`|\*\*[^*]+\*\*|\[[^\]]+\]\([^)]+\))/g;
    let last = 0;
    let m: RegExpExecArray | null;
    while ((m = re.exec(line)) !== null) {
      if (m.index > last) push('plain', line.slice(last, m.index));
      const seg = m[0];
      if (seg.startsWith('`')) push('str', seg);
      else if (seg.startsWith('**')) push('type', seg);
      else push('fn', seg);
      last = re.lastIndex;
    }
    if (last < line.length) push('plain', line.slice(last));
    return tokens.length ? tokens : [{ type: 'plain', text: '' }];
  }

  if (lang === 'yaml' || lang === 'toml') {
    const trimmed = line.trimStart();
    if (trimmed.startsWith('#') || trimmed.startsWith(';')) {
      return [{ type: 'com', text: line }];
    }
    if (lang === 'toml' && /^\[[^\]]+\]\s*$/.test(trimmed)) {
      return [{ type: 'meta', text: line }];
    }
    const kv = line.match(/^(\s*(?:-\s+)?)([A-Za-z0-9_.-]+)(\s*[:=]\s*)(.*)$/);
    if (kv) {
      if (kv[1]) push('plain', kv[1]);
      push('prop', kv[2]);
      push('op', kv[3]);
      const val = kv[4];
      if (/^(true|false|null|yes|no)\b/i.test(val.trim())) push('kw', val);
      else if (/^-?\d+(\.\d+)?\s*(#.*)?$/.test(val.trim())) push('num', val);
      else if (/^["']/.test(val.trim())) push('str', val);
      else push('plain', val);
      return tokens;
    }
    return [{ type: 'plain', text: line }];
  }

  if (lang === 'json') {
    const re = /("(?:\\.|[^"\\])*")(\s*:)?|\b(true|false|null)\b|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|[{}\[\],:]/g;
    let last = 0;
    let m: RegExpExecArray | null;
    while ((m = re.exec(line)) !== null) {
      if (m.index > last) push('plain', line.slice(last, m.index));
      if (m[1]) {
        push(m[2] ? 'prop' : 'str', m[1]);
        if (m[2]) push('op', m[2]);
      } else if (m[3]) {
        push('kw', m[3]);
      } else if (/^-?\d/.test(m[0])) {
        push('num', m[0]);
      } else {
        push('op', m[0]);
      }
      last = re.lastIndex;
    }
    if (last < line.length) push('plain', line.slice(last));
    return tokens.length ? tokens : [{ type: 'plain', text: '' }];
  }

  if (lang === 'html' || lang === 'xml') {
    let i = 0;
    while (i < line.length) {
      if (state.blockComment) {
        const end = line.indexOf('-->', i);
        if (end === -1) {
          push('com', line.slice(i));
          return tokens;
        }
        push('com', line.slice(i, end + 3));
        i = end + 3;
        state.blockComment = false;
        continue;
      }
      if (line.startsWith('<!--', i)) {
        const end = line.indexOf('-->', i + 4);
        if (end === -1) {
          push('com', line.slice(i));
          state.blockComment = true;
          return tokens;
        }
        push('com', line.slice(i, end + 3));
        i = end + 3;
        continue;
      }
      if (line[i] === '<') {
        const end = line.indexOf('>', i);
        const tagSlice = end === -1 ? line.slice(i) : line.slice(i, end + 1);
        const tagMatch = tagSlice.match(/^(<\/?)([A-Za-z0-9:_-]+)([\s\S]*?)(\/?>)$/);
        if (tagMatch) {
          push('op', tagMatch[1]);
          push('tag', tagMatch[2]);
          const attrs = tagMatch[3];
          const attrRe = /([A-Za-z0-9:_-]+)(=)("[^"]*"|'[^']*')/g;
          let alast = 0;
          let am: RegExpExecArray | null;
          while ((am = attrRe.exec(attrs)) !== null) {
            if (am.index > alast) push('plain', attrs.slice(alast, am.index));
            push('prop', am[1]);
            push('op', am[2]);
            push('str', am[3]);
            alast = attrRe.lastIndex;
          }
          if (alast < attrs.length) push('plain', attrs.slice(alast));
          push('op', tagMatch[4]);
        } else {
          push('tag', tagSlice);
        }
        i = end === -1 ? line.length : end + 1;
        continue;
      }
      const next = line.indexOf('<', i);
      if (next === -1) {
        push('plain', line.slice(i));
        break;
      }
      push('plain', line.slice(i, next));
      i = next;
    }
    return tokens.length ? tokens : [{ type: 'plain', text: '' }];
  }

  if (lang === 'css') {
    let i = 0;
    while (i < line.length) {
      if (state.blockComment) {
        const end = line.indexOf('*/', i);
        if (end === -1) {
          push('com', line.slice(i));
          return tokens;
        }
        push('com', line.slice(i, end + 2));
        i = end + 2;
        state.blockComment = false;
        continue;
      }
      if (line.startsWith('/*', i)) {
        const end = line.indexOf('*/', i + 2);
        if (end === -1) {
          push('com', line.slice(i));
          state.blockComment = true;
          return tokens;
        }
        push('com', line.slice(i, end + 2));
        i = end + 2;
        continue;
      }
      const rest = line.slice(i);
      const mAt = rest.match(/^@[A-Za-z-]+/);
      if (mAt) { push('kw', mAt[0]); i += mAt[0].length; continue; }
      const mVar = rest.match(/^--[A-Za-z0-9_-]+/);
      if (mVar) { push('var', mVar[0]); i += mVar[0].length; continue; }
      const mProp = rest.match(/^([a-z-]+)(\s*:)/);
      if (mProp && i > 0) { push('prop', mProp[1]); push('op', mProp[2]); i += mProp[0].length; continue; }
      const mHex = rest.match(/^#[0-9a-fA-F]{3,8}\b/);
      if (mHex) { push('num', mHex[0]); i += mHex[0].length; continue; }
      const mNum = rest.match(/^-?\d+(?:\.\d+)?(?:px|rem|em|%|vh|vw|ms|s|deg|fr)?\b/);
      if (mNum) { push('num', mNum[0]); i += mNum[0].length; continue; }
      const mStr = rest.match(/^("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')/);
      if (mStr) { push('str', mStr[0]); i += mStr[0].length; continue; }
      const mSel = rest.match(/^[.#][A-Za-z_-][A-Za-z0-9_-]*/);
      if (mSel) { push('tag', mSel[0]); i += mSel[0].length; continue; }
      push('plain', line[i]);
      i++;
    }
    return tokens.length ? tokens : [{ type: 'plain', text: '' }];
  }

  // Programming languages (js/ts/py/rust/go/sql/bash/c/cpp/java)
  const kwSet = KEYWORDS[family];
  const hasSlashComment = family === 'js' || family === 'rust' || family === 'go' || family === 'c';
  const hasHashComment = family === 'python' || family === 'bash';
  const hasDashComment = family === 'sql';

  let i = 0;
  const n = line.length;
  while (i < n) {
    if (state.blockComment) {
      const end = line.indexOf('*/', i);
      if (end === -1) {
        push('com', line.slice(i));
        return tokens;
      }
      push('com', line.slice(i, end + 2));
      i = end + 2;
      state.blockComment = false;
      continue;
    }
    if (state.pyDocstring) {
      const end = line.indexOf(state.pyDocstring, i);
      if (end === -1) {
        push('str', line.slice(i));
        return tokens;
      }
      push('str', line.slice(i, end + 3));
      i = end + 3;
      state.pyDocstring = null;
      continue;
    }

    const ch = line[i];

    // Comments
    if (hasSlashComment && ch === '/' && line[i + 1] === '/') {
      push('com', line.slice(i));
      break;
    }
    if (hasSlashComment && ch === '/' && line[i + 1] === '*') {
      const end = line.indexOf('*/', i + 2);
      if (end === -1) {
        push('com', line.slice(i));
        state.blockComment = true;
        break;
      }
      push('com', line.slice(i, end + 2));
      i = end + 2;
      continue;
    }
    if (hasHashComment && ch === '#') {
      push('com', line.slice(i));
      break;
    }
    if (hasDashComment && ch === '-' && line[i + 1] === '-') {
      push('com', line.slice(i));
      break;
    }

    // Python triple-quoted strings
    if (family === 'python' && (line.startsWith('"""', i) || line.startsWith("'''", i))) {
      const delim = line.slice(i, i + 3);
      const end = line.indexOf(delim, i + 3);
      if (end === -1) {
        push('str', line.slice(i));
        state.pyDocstring = delim;
        break;
      }
      push('str', line.slice(i, end + 3));
      i = end + 3;
      continue;
    }

    // Decorators / attributes / preprocessor
    if ((family === 'python' || family === 'js') && ch === '@') {
      const m = line.slice(i).match(/^@[A-Za-z_][A-Za-z0-9_.]*/);
      if (m) {
        push('meta', m[0]);
        i += m[0].length;
        continue;
      }
    }
    if (family === 'c' && ch === '#' && line.slice(0, i).trim() === '') {
      const m = line.slice(i).match(/^#[A-Za-z_]+/);
      if (m) {
        push('meta', m[0]);
        i += m[0].length;
        continue;
      }
    }
    if (family === 'bash' && ch === '$') {
      const m = line.slice(i).match(/^\$(?:\{[^}]+\}|[A-Za-z_][A-Za-z0-9_]*|\d)/);
      if (m) {
        push('var', m[0]);
        i += m[0].length;
        continue;
      }
    }

    // Strings
    if (ch === '"' || ch === "'" || (ch === '`' && (family === 'js' || family === 'go' || family === 'bash'))) {
      let j = i + 1;
      while (j < n) {
        if (line[j] === '\\') { j += 2; continue; }
        if (line[j] === ch) { j++; break; }
        j++;
      }
      push('str', line.slice(i, j));
      i = j;
      continue;
    }

    // Numbers
    if ((ch >= '0' && ch <= '9') && (i === 0 || !/[A-Za-z0-9_$]/.test(line[i - 1]))) {
      const m = line.slice(i).match(/^(?:0x[0-9a-fA-F_]+|0b[01_]+|\d[\d_]*(?:\.\d[\d_]*)?(?:[eE][+-]?\d+)?)/);
      if (m) {
        push('num', m[0]);
        i += m[0].length;
        continue;
      }
    }

    // Identifiers / keywords / types / function calls
    if (/[A-Za-z_$]/.test(ch)) {
      const m = line.slice(i).match(/^[A-Za-z_$][A-Za-z0-9_$]*/);
      if (m) {
        const word = m[0];
        const nextChar = line[i + word.length];
        const lookup = family === 'sql' ? word.toLowerCase() : word;
        if (kwSet && kwSet.has(lookup)) {
          push('kw', word);
        } else if (nextChar === '(') {
          push('fn', word);
        } else if (/^[A-Z][A-Za-z0-9_]*$/.test(word) && word.length > 1) {
          push('type', word);
        } else {
          push('plain', word);
        }
        i += word.length;
        continue;
      }
    }

    // Operators & punctuation
    if (/[=<>!+\-*/%&|^~?:]/.test(ch)) {
      push('op', ch);
      i++;
      continue;
    }

    push('plain', ch);
    i++;
  }

  return tokens.length ? tokens : [{ type: 'plain', text: '' }];
}

export function highlightCodeLines(code: string, langOrPath: string): CodeToken[][] {
  const lang = detectLanguage(langOrPath);
  const lines = code.split('\n');
  if (lang === 'text') {
    return lines.map((l) => [{ type: 'plain', text: l }]);
  }
  const state = { blockComment: false, pyDocstring: null as string | null };
  return lines.map((line) => tokenizeLineGeneric(line, lang, state));
}

export function parseFrontmatter(md: string): {
  frontmatter: Array<{ key: string; value: string }>;
  body: string;
} {
  const norm = md.replace(/\r\n/g, '\n');
  if (!norm.startsWith('---\n')) return { frontmatter: [], body: norm };
  const endIdx = norm.indexOf('\n---', 4);
  if (endIdx === -1) return { frontmatter: [], body: norm };
  const afterEnd = endIdx + 4;
  if (afterEnd < norm.length && norm[afterEnd] !== '\n') return { frontmatter: [], body: norm };

  const block = norm.slice(4, endIdx);
  const items: Array<{ key: string; value: string }> = [];
  for (const rawLine of block.split('\n')) {
    const m = rawLine.match(/^\s*([A-Za-z0-9_.-]+)\s*:\s*(.*)$/);
    if (m) {
      const val = m[2].trim().replace(/^["']|["']$/g, '');
      if (val) items.push({ key: m[1].trim(), value: val });
    }
  }
  if (!items.length) return { frontmatter: [], body: norm };
  return {
    frontmatter: items,
    body: norm.slice(afterEnd).replace(/^\n+/, ''),
  };
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

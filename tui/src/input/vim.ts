/** Pure Vim Normal/Insert mode state machine for TUI prompt editing (zero deps). */

export type VimMode = 'insert' | 'normal';

export interface VimState {
  mode: VimMode;
  pendingOp: '' | 'd' | 'c' | 'g';
  undoStack: Array<{ text: string; cursor: number }>;
}

export interface VimStepResult {
  handled: boolean;
  text: string;
  cursor: number;
  state: VimState;
}

export function createVimState(initialMode: VimMode = 'insert'): VimState {
  return { mode: initialMode, pendingOp: '', undoStack: [] };
}

function isWordChar(ch: string): boolean {
  return /[A-Za-z0-9_]/.test(ch);
}

function nextWordPos(text: string, pos: number): number {
  let i = pos;
  const n = text.length;
  if (i >= n) return n;
  const startWord = isWordChar(text[i]!);
  while (i < n && !/\s/.test(text[i]!) && isWordChar(text[i]!) === startWord) i++;
  while (i < n && /\s/.test(text[i]!)) i++;
  return Math.min(i, Math.max(0, n - 1));
}

function prevWordPos(text: string, pos: number): number {
  let i = Math.max(0, pos - 1);
  while (i > 0 && /\s/.test(text[i]!)) i--;
  const curWord = isWordChar(text[i] ?? '');
  while (i > 0 && !/\s/.test(text[i - 1]!) && isWordChar(text[i - 1]!) === curWord) i--;
  return i;
}

function endWordPos(text: string, pos: number): number {
  const n = text.length;
  if (n === 0) return 0;
  let i = Math.min(pos + 1, n - 1);
  while (i < n - 1 && /\s/.test(text[i]!)) i++;
  const curWord = isWordChar(text[i]!);
  while (i < n - 1 && !/\s/.test(text[i + 1]!) && isWordChar(text[i + 1]!) === curWord) i++;
  return i;
}

function pushUndo(state: VimState, text: string, cursor: number): VimState['undoStack'] {
  const next = [...state.undoStack, { text, cursor }];
  return next.length > 50 ? next.slice(-50) : next;
}

export function stepVimKey(
  state: VimState,
  text: string,
  cursor: number,
  key: string,
): VimStepResult {
  const clamp = (p: number, len: number) => Math.max(0, Math.min(p, Math.max(0, len)));

  if (state.mode === 'insert') {
    if (key === 'escape') {
      return {
        handled: true,
        text,
        cursor: clamp(cursor - 1, Math.max(0, text.length - 1)),
        state: { ...state, mode: 'normal', pendingOp: '' },
      };
    }
    return { handled: false, text, cursor, state };
  }

  // Normal mode
  if (key === 'escape') {
    return { handled: true, text, cursor, state: { ...state, pendingOp: '' } };
  }

  // Pending operator (d / c / g)
  if (state.pendingOp === 'd' || state.pendingOp === 'c') {
    const op = state.pendingOp;
    const toInsert = op === 'c';
    let start = cursor;
    let end = cursor;
    if (key === op) {
      start = 0;
      end = text.length;
    } else if (key === 'w') {
      end = nextWordPos(text, cursor);
      if (end === cursor && cursor < text.length) end = text.length;
    } else if (key === 'e') {
      end = Math.min(text.length, endWordPos(text, cursor) + 1);
    } else if (key === '$') {
      end = text.length;
    } else if (key === '0') {
      start = 0;
      end = cursor;
    } else if (key === 'b') {
      start = prevWordPos(text, cursor);
      end = cursor;
    } else {
      return { handled: true, text, cursor, state: { ...state, pendingOp: '' } };
    }
    const nextText = text.slice(0, start) + text.slice(end);
    return {
      handled: true,
      text: nextText,
      cursor: clamp(start, toInsert ? nextText.length : Math.max(0, nextText.length - 1)),
      state: {
        mode: toInsert ? 'insert' : 'normal',
        pendingOp: '',
        undoStack: pushUndo(state, text, cursor),
      },
    };
  }

  if (state.pendingOp === 'g') {
    if (key === 'g') {
      return { handled: true, text, cursor: 0, state: { ...state, pendingOp: '' } };
    }
    return { handled: true, text, cursor, state: { ...state, pendingOp: '' } };
  }

  switch (key) {
    case 'h':
      return { handled: true, text, cursor: clamp(cursor - 1, Math.max(0, text.length - 1)), state };
    case 'l':
      return { handled: true, text, cursor: clamp(cursor + 1, Math.max(0, text.length - 1)), state };
    case '0':
      return { handled: true, text, cursor: 0, state };
    case '^': {
      const m = text.match(/^\s*/);
      return { handled: true, text, cursor: Math.min(m ? m[0].length : 0, Math.max(0, text.length - 1)), state };
    }
    case '$':
      return { handled: true, text, cursor: Math.max(0, text.length - 1), state };
    case 'G':
      return { handled: true, text, cursor: Math.max(0, text.length - 1), state };
    case 'w':
      return { handled: true, text, cursor: nextWordPos(text, cursor), state };
    case 'b':
      return { handled: true, text, cursor: prevWordPos(text, cursor), state };
    case 'e':
      return { handled: true, text, cursor: endWordPos(text, cursor), state };
    case 'i':
      return { handled: true, text, cursor: clamp(cursor, text.length), state: { ...state, mode: 'insert' } };
    case 'I':
      return { handled: true, text, cursor: 0, state: { ...state, mode: 'insert' } };
    case 'a':
      return { handled: true, text, cursor: clamp(cursor + 1, text.length), state: { ...state, mode: 'insert' } };
    case 'A':
      return { handled: true, text, cursor: text.length, state: { ...state, mode: 'insert' } };
    case 'x': {
      if (!text.length) return { handled: true, text, cursor: 0, state };
      const nextText = text.slice(0, cursor) + text.slice(cursor + 1);
      return {
        handled: true,
        text: nextText,
        cursor: clamp(cursor, Math.max(0, nextText.length - 1)),
        state: { ...state, undoStack: pushUndo(state, text, cursor) },
      };
    }
    case 'X': {
      if (cursor <= 0) return { handled: true, text, cursor: 0, state };
      const nextText = text.slice(0, cursor - 1) + text.slice(cursor);
      return {
        handled: true,
        text: nextText,
        cursor: clamp(cursor - 1, Math.max(0, nextText.length - 1)),
        state: { ...state, undoStack: pushUndo(state, text, cursor) },
      };
    }
    case 'D': {
      const nextText = text.slice(0, cursor);
      return {
        handled: true,
        text: nextText,
        cursor: clamp(cursor - 1, Math.max(0, nextText.length - 1)),
        state: { ...state, undoStack: pushUndo(state, text, cursor) },
      };
    }
    case 'C': {
      const nextText = text.slice(0, cursor);
      return {
        handled: true,
        text: nextText,
        cursor: nextText.length,
        state: { mode: 'insert', pendingOp: '', undoStack: pushUndo(state, text, cursor) },
      };
    }
    case 'd':
    case 'c':
    case 'g':
      return { handled: true, text, cursor, state: { ...state, pendingOp: key } };
    case 'u': {
      const prev = state.undoStack[state.undoStack.length - 1];
      if (!prev) return { handled: true, text, cursor, state };
      return {
        handled: true,
        text: prev.text,
        cursor: clamp(prev.cursor, Math.max(0, prev.text.length - 1)),
        state: { ...state, undoStack: state.undoStack.slice(0, -1) },
      };
    }
    default:
      return { handled: true, text, cursor, state };
  }
}

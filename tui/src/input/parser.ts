/** Zero-dependency raw-mode keyboard & SGR mouse parser for Node 22+. */

export type InputEvent =
  | { kind: 'key'; name: string; ctrl: boolean; meta: boolean; shift: boolean; char: string }
  | { kind: 'mouse'; button: 'left' | 'right' | 'middle' | 'wheel_up' | 'wheel_down'; action: 'press' | 'release' | 'move'; col: number; row: number };

const SGR_MOUSE_RE = /^\x1b\[<(\d+);(\d+);(\d+)([mM])/;

export function parseInputChunk(raw: string): InputEvent[] {
  const events: InputEvent[] = [];
  let i = 0;

  while (i < raw.length) {
    const rest = raw.slice(i);

    // SGR mouse sequence: ESC [ < btn ; col ; row (M|m)
    if (rest.startsWith('\x1b[<')) {
      const m = SGR_MOUSE_RE.exec(rest);
      if (m) {
        const code = Number(m[1]);
        const col = Number(m[2]);
        const row = Number(m[3]);
        const pressed = m[4] === 'M';

        if (code === 64) {
          events.push({ kind: 'mouse', button: 'wheel_up', action: 'press', col, row });
        } else if (code === 65) {
          events.push({ kind: 'mouse', button: 'wheel_down', action: 'press', col, row });
        } else {
          const base = code & 0x03;
          const isMove = (code & 32) !== 0;
          const button = base === 0 ? 'left' : base === 1 ? 'middle' : 'right';
          events.push({
            kind: 'mouse',
            button,
            action: isMove ? 'move' : pressed ? 'press' : 'release',
            col,
            row,
          });
        }
        i += m[0].length;
        continue;
      }
    }

    // Legacy X10 / VT200 mouse sequence: ESC [ M Cb Cx Cy (3 bytes offset by 32)
    if (rest.startsWith('\x1b[M') && rest.length >= 6) {
      const cb = rest.charCodeAt(3) - 32;
      const col = rest.charCodeAt(4) - 32;
      const row = rest.charCodeAt(5) - 32;
      if (cb === 64) {
        events.push({ kind: 'mouse', button: 'wheel_up', action: 'press', col, row });
      } else if (cb === 65) {
        events.push({ kind: 'mouse', button: 'wheel_down', action: 'press', col, row });
      } else if ((cb & 0x03) === 3) {
        events.push({ kind: 'mouse', button: 'left', action: 'release', col, row });
      } else {
        const base = cb & 0x03;
        const button = base === 0 ? 'left' : base === 1 ? 'middle' : 'right';
        events.push({ kind: 'mouse', button, action: 'press', col, row });
      }
      i += 6;
      continue;
    }

    // Standard CSI arrow / navigation keys
    if (rest.startsWith('\x1b[')) {
      if (rest.startsWith('\x1b[A')) { events.push(k('up')); i += 3; continue; }
      if (rest.startsWith('\x1b[B')) { events.push(k('down')); i += 3; continue; }
      if (rest.startsWith('\x1b[C')) { events.push(k('right')); i += 3; continue; }
      if (rest.startsWith('\x1b[D')) { events.push(k('left')); i += 3; continue; }
      if (rest.startsWith('\x1b[H')) { events.push(k('home')); i += 3; continue; }
      if (rest.startsWith('\x1b[F')) { events.push(k('end')); i += 3; continue; }
      if (rest.startsWith('\x1b[3~')) { events.push(k('delete')); i += 4; continue; }
      if (rest.startsWith('\x1b[5~')) { events.push(k('pageup')); i += 4; continue; }
      if (rest.startsWith('\x1b[6~')) { events.push(k('pagedown')); i += 4; continue; }
      if (rest.startsWith('\x1b[1~')) { events.push(k('home')); i += 4; continue; }
      if (rest.startsWith('\x1b[4~')) { events.push(k('end')); i += 4; continue; }
      // Shift+Enter (kitty / xterm modifyOtherKeys)
      if (rest.startsWith('\x1b[13;2u') || rest.startsWith('\x1b[27;2;13~')) {
        const len = rest.startsWith('\x1b[13;2u') ? 7 : 10;
        events.push({ kind: 'key', name: 'enter', ctrl: false, meta: false, shift: true, char: '\n' });
        i += len;
        continue;
      }
      // Consume unknown CSI sequence safely
      const csi = /^\x1b\[[0-9;?]*[ -/]*[@-~]/.exec(rest);
      if (csi) {
        i += csi[0].length;
        continue;
      }
    }

    // F1 (SS3)
    if (rest.startsWith('\x1bOP')) {
      events.push(k('f1'));
      i += 3;
      continue;
    }

    const ch = raw[i];
    const code = ch.charCodeAt(0);

    if (code === 0x1b) {
      if (i + 1 < raw.length) {
        const next = raw[i + 1];
        events.push({ kind: 'key', name: next.toLowerCase(), ctrl: false, meta: true, shift: false, char: '' });
        i += 2;
      } else {
        events.push(k('escape'));
        i += 1;
      }
      continue;
    }

    if (code === 0x0d) { events.push(k('enter')); i += 1; continue; }
    if (code === 0x0a) { events.push({ kind: 'key', name: 'j', ctrl: true, meta: false, shift: false, char: '\n' }); i += 1; continue; }
    if (code === 0x09) { events.push(k('tab')); i += 1; continue; }
    if (code === 0x7f || code === 0x08) { events.push(k('backspace')); i += 1; continue; }

    if (code >= 1 && code <= 26) {
      const letter = String.fromCharCode(code + 96);
      events.push({ kind: 'key', name: letter, ctrl: true, meta: false, shift: false, char: '' });
      i += 1;
      continue;
    }

    if (code >= 32) {
      events.push({ kind: 'key', name: ch, ctrl: false, meta: false, shift: false, char: ch });
    }
    i += 1;
  }

  return events;
}

function k(name: string): InputEvent {
  return { kind: 'key', name, ctrl: false, meta: false, shift: false, char: '' };
}

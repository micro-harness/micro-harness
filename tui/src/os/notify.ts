/** Terminal notifications (bell / OSC 9 / OSC 777 / Kitty) and ref-counted OS sleep prevention (zero deps). */

import { spawn, type ChildProcess } from 'node:child_process';

export type NotifChannel = 'auto' | 'bell' | 'iterm2' | 'kitty' | 'ghostty' | 'disabled';

export function sendTerminalNotification(
  message: string,
  title = 'Micro Harness',
  channel: NotifChannel = 'auto',
  write: (s: string) => void = s => {
    process.stdout.write(s);
  },
): string {
  if (channel === 'disabled') return 'disabled';
  const safeMsg = message.replace(/[\x00-\x1f\x7f]/g, ' ').slice(0, 200);
  const safeTitle = title.replace(/[\x00-\x1f\x7f;]/g, ' ').slice(0, 80);
  const term = process.env.TERM_PROGRAM || process.env.TERM || '';

  const effective: NotifChannel =
    channel === 'auto'
      ? term.includes('iTerm')
        ? 'iterm2'
        : term.includes('kitty')
          ? 'kitty'
          : term.includes('ghostty')
            ? 'ghostty'
            : 'bell'
      : channel;

  if (effective === 'iterm2') {
    write(`\x1b]9;${safeTitle}: ${safeMsg}\x07`);
    return 'iterm2';
  }
  if (effective === 'kitty') {
    const id = Math.floor(Math.random() * 10000);
    write(`\x1b]99;i=${id}:d=0:p=title;${safeTitle}\x1b\\\x1b]99;i=${id}:d=1:p=body;${safeMsg}\x1b\\`);
    return 'kitty';
  }
  if (effective === 'ghostty') {
    write(`\x1b]777;notify;${safeTitle};${safeMsg}\x07`);
    return 'ghostty';
  }
  write('\x07');
  return 'bell';
}

let refCount = 0;
let caffeinateProc: ChildProcess | null = null;
let restartTimer: ReturnType<typeof setInterval> | null = null;

function spawnCaffeinate(): void {
  if (process.platform !== 'darwin' || caffeinateProc) return;
  try {
    const proc = spawn('caffeinate', ['-i', '-t', '300'], { stdio: 'ignore' });
    proc.unref();
    caffeinateProc = proc;
    proc.on('exit', () => {
      if (caffeinateProc === proc) caffeinateProc = null;
    });
    proc.on('error', () => {
      if (caffeinateProc === proc) caffeinateProc = null;
    });
  } catch {
    caffeinateProc = null;
  }
}

function killCaffeinate(): void {
  if (!caffeinateProc) return;
  const p = caffeinateProc;
  caffeinateProc = null;
  try {
    p.kill('SIGKILL');
  } catch {
    // ignore
  }
}

export function startPreventSleep(): void {
  refCount++;
  if (refCount === 1 && process.platform === 'darwin') {
    spawnCaffeinate();
    restartTimer = setInterval(() => {
      if (refCount > 0) {
        killCaffeinate();
        spawnCaffeinate();
      }
    }, 240_000);
    restartTimer.unref();
  }
}

export function stopPreventSleep(): void {
  if (refCount > 0) refCount--;
  if (refCount === 0) {
    if (restartTimer) {
      clearInterval(restartTimer);
      restartTimer = null;
    }
    killCaffeinate();
  }
}

/** Cross-platform clipboard image paste & text copy helpers (zero deps). */

import { execSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

export interface ClipboardImage {
  base64: string;
  mediaType: string;
  filename: string;
}

export function readClipboardImage(): ClipboardImage | null {
  const tmpFile = path.join(os.tmpdir(), `mh_clipboard_${Date.now()}.png`);
  try {
    if (process.platform === 'win32') {
      const escaped = tmpFile.replace(/'/g, "''");
      execSync(
        `powershell -NoProfile -Command "$img = Get-Clipboard -Format Image; if ($img) { $img.Save('${escaped}', [System.Drawing.Imaging.ImageFormat]::Png); exit 0 } else { exit 1 }"`,
        { stdio: 'ignore', timeout: 5000 },
      );
    } else if (process.platform === 'darwin') {
      execSync(
        `osascript -e 'set png_data to (the clipboard as «class PNGf»)' -e 'set fp to open for access POSIX file "${tmpFile}" with write permission' -e 'write png_data to fp' -e 'close access fp'`,
        { stdio: 'ignore', timeout: 5000 },
      );
    } else {
      execSync(
        `xclip -selection clipboard -t image/png -o > "${tmpFile}" 2>/dev/null || wl-paste --type image/png > "${tmpFile}" 2>/dev/null`,
        { stdio: 'ignore', timeout: 5000 },
      );
    }
    if (!fs.existsSync(tmpFile)) return null;
    const buf = fs.readFileSync(tmpFile);
    if (buf.length < 32) return null;
    return {
      base64: buf.toString('base64'),
      mediaType: 'image/png',
      filename: 'clipboard.png',
    };
  } catch {
    return null;
  } finally {
    try {
      if (fs.existsSync(tmpFile)) fs.unlinkSync(tmpFile);
    } catch {
      // ignore cleanup error
    }
  }
}

export function copyTextToClipboard(text: string): boolean {
  try {
    if (process.platform === 'win32') {
      execSync('clip', { input: text, stdio: ['pipe', 'ignore', 'ignore'], timeout: 3000 });
      return true;
    }
    if (process.platform === 'darwin') {
      execSync('pbcopy', { input: text, stdio: ['pipe', 'ignore', 'ignore'], timeout: 3000 });
      return true;
    }
    execSync('xclip -selection clipboard 2>/dev/null || wl-copy 2>/dev/null', {
      input: text,
      stdio: ['pipe', 'ignore', 'ignore'],
      timeout: 3000,
    });
    return true;
  } catch {
    return false;
  }
}

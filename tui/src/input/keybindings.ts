/** Default keybindings and user `~/.micro_harness/keybindings.json` loader (zero deps). */

import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

export interface KeybindingBlock {
  context: 'Global' | 'Chat' | 'Autocomplete' | 'Confirmation';
  bindings: Record<string, string>;
}

const RESERVED_SHORTCUTS = new Set(['ctrl+c', 'ctrl+d']);
const IMAGE_PASTE_KEY = process.platform === 'win32' ? 'alt+v' : 'ctrl+v';

export const DEFAULT_KEYBINDINGS: KeybindingBlock[] = [
  {
    context: 'Global',
    bindings: {
      'ctrl+c': 'app:interrupt',
      'ctrl+d': 'app:exit',
      'ctrl+l': 'app:redraw',
      'ctrl+o': 'app:toggleTranscript',
      'ctrl+r': 'history:search',
    },
  },
  {
    context: 'Chat',
    bindings: {
      escape: 'chat:cancel',
      'shift+tab': 'chat:cycleMode',
      'meta+p': 'chat:modelPicker',
      'meta+t': 'chat:thinkingToggle',
      enter: 'chat:submit',
      up: 'history:previous',
      down: 'history:next',
      [IMAGE_PASTE_KEY]: 'chat:imagePaste',
    },
  },
  {
    context: 'Autocomplete',
    bindings: {
      tab: 'autocomplete:accept',
      escape: 'autocomplete:dismiss',
      up: 'autocomplete:previous',
      down: 'autocomplete:next',
    },
  },
];

export interface LoadedKeybindings {
  merged: Record<string, Record<string, string>>;
  warnings: string[];
  configPath: string;
}

export function loadKeybindings(customPath?: string): LoadedKeybindings {
  const configPath = customPath || path.join(os.homedir(), '.micro_harness', 'keybindings.json');
  const merged: Record<string, Record<string, string>> = {};
  for (const blk of DEFAULT_KEYBINDINGS) {
    merged[blk.context] = { ...blk.bindings };
  }
  const warnings: string[] = [];

  if (fs.existsSync(configPath)) {
    try {
      const parsed = JSON.parse(fs.readFileSync(configPath, 'utf-8')) as unknown;
      const blocks: KeybindingBlock[] = Array.isArray(parsed)
        ? (parsed as KeybindingBlock[])
        : Array.isArray((parsed as { bindings?: KeybindingBlock[] })?.bindings)
          ? (parsed as { bindings: KeybindingBlock[] }).bindings
          : [];
      for (const blk of blocks) {
        if (!blk || !blk.context || !blk.bindings) continue;
        const target = (merged[blk.context] ??= {});
        for (const [chord, action] of Object.entries(blk.bindings)) {
          const norm = chord.trim().toLowerCase();
          if (RESERVED_SHORTCUTS.has(norm)) {
            warnings.push(`Ignored override for reserved shortcut "${norm}"`);
            continue;
          }
          if (action === null || action === 'unbound') {
            delete target[norm];
          } else {
            target[norm] = String(action);
          }
        }
      }
    } catch (err) {
      warnings.push(`Failed to parse ${configPath}: ${String(err)}`);
    }
  }
  return { merged, warnings, configPath };
}

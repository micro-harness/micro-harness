// Copyright (c) 2026 TrixSec - MIT License
// File: web-app/src/components/IntelligentUiView.tsx - ChatGPT-style Intelligent UI renderer (OpenUI Lang 1.0 + @openuidev/intelligent-ui-library).

import { Component, type ReactNode, useCallback } from 'react';
import { library as baseLibrary, ThemeProvider } from '@openuidev/intelligent-ui-library';
import { defineAction, Renderer, type ActionEvent } from '@openuidev/react-lang';
import { z } from 'zod/v4';
import 'katex/dist/katex.min.css';

const CopyToClipboard = defineAction({
  name: 'CopyToClipboard',
  description: 'Copy text to the clipboard',
  params: z.object({ text: z.string() }),
});

export const zeroHarnessUiLibrary = baseLibrary.extend({
  actions: { add: [CopyToClipboard] },
});

function isSafeWebUrl(raw: string): string | null {
  try {
    const u = new URL(raw);
    if (u.protocol === 'http:' || u.protocol === 'https:') return u.toString();
    return null;
  } catch {
    return null;
  }
}

async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const area = document.createElement('textarea');
    area.value = text;
    area.setAttribute('readonly', '');
    area.style.cssText = 'position:fixed;opacity:0;pointer-events:none';
    document.body.appendChild(area);
    area.select();
    const ok = document.execCommand('copy');
    area.remove();
    return ok;
  }
}

class UiErrorBoundary extends Component<
  { fallback: ReactNode; children: ReactNode },
  { hasError: boolean }
> {
  constructor(props: { fallback: ReactNode; children: ReactNode }) {
    super(props);
    this.state = { hasError: false };
  }
  static getDerivedStateFromError() {
    return { hasError: true };
  }
  componentDidUpdate(prevProps: { children: ReactNode }) {
    if (prevProps.children !== this.props.children && this.state.hasError) {
      this.setState({ hasError: false });
    }
  }
  render() {
    return this.state.hasError ? this.props.fallback : this.props.children;
  }
}

/**
 * Heuristic check for whether a full assistant message is a pure OpenUI Lang 1.0 program
 * (starts with `root = ...` or `$var = ...` + `root = ...`).
 */
export function isPureOpenUiProgram(text: string): boolean {
  const trimmed = text.trim();
  if (!trimmed) return false;
  if (/^root\s*=\s*[A-Z][A-Za-z0-9_]*\s*\(/.test(trimmed)) return true;
  const lines = trimmed.split('\n').slice(0, 12);
  let sawStateOrDef = false;
  for (const rawLine of lines) {
    const ln = rawLine.trim();
    if (!ln || ln.startsWith('//')) continue;
    if (/^root\s*=\s*[A-Z][A-Za-z0-9_]*\s*\(/.test(ln)) return true;
    if (/^(\$?[a-zA-Z_][a-zA-Z0-9_]*)\s*=/.test(ln)) {
      sawStateOrDef = true;
      continue;
    }
    if (!sawStateOrDef) return false;
  }
  return false;
}

export function IntelligentUiView({
  program,
  isStreaming = false,
  onToast,
  onSendFollowup,
}: {
  program: string;
  isStreaming?: boolean;
  onToast?: (msg: string) => void;
  onSendFollowup?: (msg: string) => void;
}) {
  const handleAction = useCallback(
    (event: ActionEvent) => {
      const evType = String(event.type || '');
      const params = (event.params ?? {}) as Record<string, unknown>;

      if (evType === 'CopyToClipboard') {
        const txt = typeof params.text === 'string' ? params.text : '';
        if (txt) {
          void copyText(txt).then((ok) => {
            if (ok) onToast?.('Copied to clipboard');
          });
        }
        return;
      }

      if (evType === 'open_url') {
        const url = isSafeWebUrl(String(params.url ?? ''));
        if (url) window.open(url, '_blank', 'noopener,noreferrer');
        return;
      }

      if (evType === 'continue_conversation') {
        const msg =
          (typeof event.humanFriendlyMessage === 'string' && event.humanFriendlyMessage.trim()) ||
          (typeof params.message === 'string' && params.message.trim()) ||
          '';
        const formState =
          params.formState && typeof params.formState === 'object' && Object.keys(params.formState as object).length > 0
            ? `\n\nContext and form values: ${JSON.stringify(params.formState)}`
            : '';
        if (msg || formState) {
          onSendFollowup?.(`${msg}${formState}`.trim());
        }
      }
    },
    [onToast, onSendFollowup],
  );

  return (
    <div className="iui-host" data-theme="dark">
      <UiErrorBoundary
        fallback={
          <div className="code-block cgpt-code-block">
            <div className="code-block-header">
              <span className="code-lang-label">
                <span className="code-glyph">&lt;/&gt;</span> openui
              </span>
            </div>
            <pre>{program}</pre>
          </div>
        }
      >
        <ThemeProvider mode="dark">
          <Renderer
            response={program}
            library={zeroHarnessUiLibrary}
            isStreaming={isStreaming}
            onAction={handleAction}
          />
        </ThemeProvider>
      </UiErrorBoundary>
    </div>
  );
}

// Copyright (c) 2026 TrixSec - MIT License
// File: web-app/src/components/MermaidDiagram.tsx - Lazy-loaded Mermaid diagram renderer with Vanta Black theme, zoom, and code toggle.

import mermaid from 'mermaid';
import { useEffect, useId, useState } from 'react';

let mermaidInitialized = false;

function ensureMermaidInit(): void {
  if (mermaidInitialized) return;
  mermaidInitialized = true;
  mermaid.initialize({
    startOnLoad: false,
    securityLevel: 'strict',
    theme: 'base',
    fontFamily: "'Inter', -apple-system, BlinkMacSystemFont, sans-serif",
    flowchart: {
      curve: 'basis',
      padding: 12,
      nodeSpacing: 28,
      rankSpacing: 36,
      useMaxWidth: true,
    },
    themeVariables: {
      darkMode: true,
      background: '#000000',
      mainBkg: '#0d0d10',
      secondBkg: '#111116',
      tertiaryColor: '#09090c',
      primaryColor: '#121218',
      primaryTextColor: '#f4f4f5',
      primaryBorderColor: '#2e2e38',
      secondaryColor: '#0b0b0f',
      secondaryTextColor: '#e4e4e7',
      secondaryBorderColor: '#26262f',
      tertiaryTextColor: '#d4d4d8',
      tertiaryBorderColor: '#22222b',
      lineColor: '#71717a',
      textColor: '#e4e4e7',
      nodeTextColor: '#f4f4f5',
      edgeLabelBackground: '#09090c',
      clusterBkg: '#07070a',
      clusterBorder: '#272730',
      titleColor: '#f4f4f5',
      actorBkg: '#121218',
      actorBorder: '#32323d',
      actorTextColor: '#f4f4f5',
      actorLineColor: '#52525b',
      signalColor: '#a1a1aa',
      signalTextColor: '#f4f4f5',
      labelBoxBkgColor: '#0d0d10',
      labelBoxBorderColor: '#272730',
      labelTextColor: '#e4e4e7',
      noteBkgColor: '#14141c',
      noteTextColor: '#e4e4e7',
      noteBorderColor: '#2e2e38',
      fontSize: '13px',
    },
  });
}

let renderSeq = 0;

export function MermaidDiagram({
  code,
  isStreaming = false,
}: {
  code: string;
  isStreaming?: boolean;
}) {
  const reactId = useId();
  const [svg, setSvg] = useState<string>('');
  const [error, setError] = useState<string>('');
  const [viewMode, setViewMode] = useState<'diagram' | 'code'>('diagram');
  const [zoom, setZoom] = useState<number>(1);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    const src = code.trim();
    if (!src || isStreaming) return;
    let cancelled = false;
    ensureMermaidInit();

    const safeId = `mmd_${reactId.replace(/[^a-zA-Z0-9_-]/g, '')}_${++renderSeq}`;
    mermaid
      .render(safeId, src)
      .then((res) => {
        if (cancelled) return;
        setSvg(res.svg);
        setError('');
      })
      .catch((err) => {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : String(err));
        // Clean up any stray error element Mermaid injects into document.body
        const stray = document.getElementById(`d${safeId}`);
        if (stray) stray.remove();
      });

    return () => {
      cancelled = true;
    };
  }, [code, isStreaming, reactId]);

  const showCode = viewMode === 'code' || Boolean(error) || isStreaming;

  return (
    <div className="mermaid-card">
      <div className="mermaid-card-head">
        <span className="mermaid-card-lang">mermaid</span>
        <div className="mermaid-card-actions">
          {!error && !isStreaming && viewMode === 'diagram' && (
            <>
              <button
                type="button"
                className="fe-mini-btn"
                title="Zoom out"
                onClick={() => setZoom((z) => Math.max(0.5, Math.round((z - 0.15) * 100) / 100))}
              >
                −
              </button>
              <button
                type="button"
                className="fe-mini-btn"
                title="Reset zoom"
                onClick={() => setZoom(1)}
              >
                {Math.round(zoom * 100)}%
              </button>
              <button
                type="button"
                className="fe-mini-btn"
                title="Zoom in"
                onClick={() => setZoom((z) => Math.min(2.5, Math.round((z + 0.15) * 100) / 100))}
              >
                +
              </button>
            </>
          )}
          {!isStreaming && (
            <button
              type="button"
              className="fe-mini-btn"
              onClick={() => setViewMode((m) => (m === 'diagram' ? 'code' : 'diagram'))}
            >
              {viewMode === 'diagram' ? 'Code' : 'Diagram'}
            </button>
          )}
          <button
            type="button"
            className="fe-mini-btn"
            onClick={() => {
              navigator.clipboard?.writeText(code).catch(() => {});
              setCopied(true);
              window.setTimeout(() => setCopied(false), 1200);
            }}
          >
            {copied ? 'Copied' : 'Copy'}
          </button>
        </div>
      </div>

      {showCode ? (
        <div className="mermaid-code-wrap">
          {error && !isStreaming && (
            <div className="mermaid-error-banner">Mermaid render error: {error}</div>
          )}
          <pre className="fe-code-pre">
            <code>{code}</code>
          </pre>
        </div>
      ) : svg ? (
        <div className="mermaid-svg-viewport">
          <div
            className="mermaid-svg-canvas"
            style={{
              transform: zoom === 1 ? undefined : `scale(${zoom})`,
              transformOrigin: 'top center',
            }}
            dangerouslySetInnerHTML={{ __html: svg }}
          />
        </div>
      ) : (
        <div className="mermaid-loading">Rendering diagram…</div>
      )}
    </div>
  );
}

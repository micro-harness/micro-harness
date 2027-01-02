// Copyright (c) 2026 TrixSec - MIT License
// File: web-app/src/components/BrowserPanel.tsx - Full-duplex WebSocket + GPU ImageBitmap canvas live browser.

import { useCallback, useEffect, useRef, useState } from 'react';
import type { HarnessApi } from '../api';
import type { ImagePayload } from '../types';

export interface BrowserState {
  active: boolean;
  url: string;
  title: string;
  frame_b64: string;
  updated_at: number;
  viewport_width?: number;
  viewport_height?: number;
  screencast?: boolean;
}

const MOUSE_BUTTON_NAMES: Record<number, 'left' | 'middle' | 'right'> = {
  0: 'left',
  1: 'middle',
  2: 'right',
};

export function BrowserPanel({
  visible,
  api,
  liveState,
  onStateChange,
  onAttachScreenshot,
  onSwitchToFiles,
  onClose,
}: {
  visible: boolean;
  api: HarnessApi;
  liveState: BrowserState | null;
  onStateChange: (s: BrowserState) => void;
  onAttachScreenshot?: (img: ImagePayload) => void;
  onSwitchToFiles?: () => void;
  onClose: () => void;
}) {
  const [urlInput, setUrlInput] = useState('');
  const [navBusy, setNavBusy] = useState(false);
  const [panelWidth, setPanelWidth] = useState(500);
  const [hasFrame, setHasFrame] = useState(false);
  const [clickPulse, setClickPulse] = useState<{ x: number; y: number; id: number } | null>(null);

  const focusedUrlRef = useRef(false);
  const viewportRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const lastSizeRef = useRef<{ w: number; h: number }>({ w: 0, h: 0 });
  const pendingBlobRef = useRef<Blob | null>(null);
  const decodingRef = useRef(false);
  const lastMoveSentRef = useRef(0);
  const scrollAccumRef = useRef<{ dx: number; dy: number; x: number; y: number; raf: number | null }>({
    dx: 0,
    dy: 0,
    x: 240,
    y: 360,
    raf: null,
  });
  const onStateChangeRef = useRef(onStateChange);
  onStateChangeRef.current = onStateChange;

  const measureViewport = useCallback(() => {
    const el = viewportRef.current;
    if (!el) return { width: 500, height: 720 };
    const r = el.getBoundingClientRect();
    return {
      width: Math.max(320, Math.round(r.width)),
      height: Math.max(320, Math.round(r.height)),
    };
  }, []);

  const sendWs = useCallback((payload: Record<string, unknown>): boolean => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify(payload));
      return true;
    }
    return false;
  }, []);

  // Latest-frame-only GPU decode via createImageBitmap (zero backlog lag!)
  const pumpDecode = useCallback(() => {
    if (decodingRef.current) return;
    const blob = pendingBlobRef.current;
    if (!blob) return;
    pendingBlobRef.current = null;
    decodingRef.current = true;
    createImageBitmap(blob)
      .then((bmp) => {
        const canvas = canvasRef.current;
        if (canvas) {
          if (canvas.width !== bmp.width || canvas.height !== bmp.height) {
            canvas.width = bmp.width;
            canvas.height = bmp.height;
          }
          const ctx = canvas.getContext('2d', { alpha: false });
          if (ctx) ctx.drawImage(bmp, 0, 0);
          setHasFrame(true);
        }
        bmp.close();
      })
      .catch(() => {})
      .finally(() => {
        decodingRef.current = false;
        if (pendingBlobRef.current) pumpDecode();
      });
  }, []);

  useEffect(() => {
    if (!focusedUrlRef.current && liveState?.url) {
      setUrlInput(liveState.url);
    }
  }, [liveState?.url]);

  // Persistent full-duplex WebSocket while BrowserPanel is visible
  useEffect(() => {
    if (!visible) return;
    let closed = false;
    let reconnectTimer: number | null = null;
    let metaTimer: number | null = null;

    const connect = () => {
      if (closed) return;
      const base = api.baseUrl.replace(/^http/i, 'ws');
      const ws = new WebSocket(`${base}/browser/ws`);
      ws.binaryType = 'blob';
      wsRef.current = ws;

      ws.onopen = () => {
        const sz = measureViewport();
        lastSizeRef.current = { w: sz.width, h: sz.height };
        ws.send(JSON.stringify({ action: 'resize', width: sz.width, height: sz.height }));
        metaTimer = window.setInterval(() => {
          if (ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ action: 'meta' }));
          }
        }, 2500);
      };

      ws.onmessage = (ev) => {
        if (ev.data instanceof Blob) {
          pendingBlobRef.current = ev.data;
          pumpDecode();
          return;
        }
        if (typeof ev.data === 'string') {
          try {
            const msg = JSON.parse(ev.data) as BrowserState & { type?: string };
            if (msg.type === 'meta') {
              onStateChangeRef.current(msg);
              setNavBusy(false);
              if (!msg.active) setHasFrame(false);
            }
          } catch {
            // ignore
          }
        }
      };

      ws.onclose = () => {
        if (wsRef.current === ws) wsRef.current = null;
        if (metaTimer !== null) {
          window.clearInterval(metaTimer);
          metaTimer = null;
        }
        if (!closed) {
          reconnectTimer = window.setTimeout(connect, 700);
        }
      };
    };

    connect();
    return () => {
      closed = true;
      if (reconnectTimer !== null) window.clearTimeout(reconnectTimer);
      if (metaTimer !== null) window.clearInterval(metaTimer);
      const ws = wsRef.current;
      wsRef.current = null;
      if (ws) ws.close();
    };
  }, [visible, api.baseUrl, measureViewport, pumpDecode]);

  // Sync CDP viewport whenever panel resizes
  useEffect(() => {
    if (!visible) return;
    const el = viewportRef.current;
    if (!el) return;
    let timer: number | null = null;
    const syncSize = () => {
      const { width, height } = measureViewport();
      if (Math.abs(width - lastSizeRef.current.w) < 8 && Math.abs(height - lastSizeRef.current.h) < 8) {
        return;
      }
      lastSizeRef.current = { w: width, h: height };
      if (timer !== null) window.clearTimeout(timer);
      timer = window.setTimeout(() => {
        if (!sendWs({ action: 'resize', width, height })) {
          api.browserAction('resize', { width, height }).then((s) => {
            if (s.active) onStateChangeRef.current(s);
          }).catch(() => {});
        }
      }, 180);
    };
    const obs = new ResizeObserver(syncSize);
    obs.observe(el);
    return () => {
      obs.disconnect();
      if (timer !== null) window.clearTimeout(timer);
    };
  }, [visible, api, measureViewport, sendWs]);

  if (!visible) return null;

  const runNav = async (
    action: 'open' | 'back' | 'forward' | 'reload' | 'close',
    url?: string,
  ) => {
    setNavBusy(true);
    const sz = measureViewport();
    const payload: Record<string, unknown> =
      action === 'open' && url
        ? { action, url, width: sz.width, height: sz.height }
        : { action };
    if (sendWs(payload)) {
      if (action === 'close') {
        setHasFrame(false);
        setNavBusy(false);
      } else if (action !== 'open') {
        window.setTimeout(() => setNavBusy(false), 300);
      }
      return;
    }
    try {
      const s = await api.browserAction(
        action,
        action === 'open' && url ? { url, width: sz.width, height: sz.height } : undefined,
      );
      onStateChange(s);
      if (action === 'close') setHasFrame(false);
    } catch {
      // ignore transient errors
    } finally {
      setNavBusy(false);
    }
  };

  const mapPointer = (clientX: number, clientY: number) => {
    const target = canvasRef.current || viewportRef.current;
    if (!target) return { x: 0, y: 0, pctX: 0, pctY: 0 };
    const rect = target.getBoundingClientRect();
    const vw = liveState?.viewport_width || Math.round(rect.width) || 480;
    const vh = liveState?.viewport_height || Math.round(rect.height) || 720;
    const relX = Math.max(0, Math.min(1, (clientX - rect.left) / Math.max(1, rect.width)));
    const relY = Math.max(0, Math.min(1, (clientY - rect.top) / Math.max(1, rect.height)));
    return {
      x: Math.round(relX * vw),
      y: Math.round(relY * vh),
      pctX: relX * 100,
      pctY: relY * 100,
    };
  };

  const handleMouseDown = (e: React.MouseEvent<HTMLDivElement>) => {
    if (!liveState?.active) return;
    viewportRef.current?.focus();
    const pt = mapPointer(e.clientX, e.clientY);
    const button = MOUSE_BUTTON_NAMES[e.button] || 'left';
    const id = Date.now();
    setClickPulse({ x: pt.pctX, y: pt.pctY, id });
    window.setTimeout(() => {
      setClickPulse((cur) => (cur && cur.id === id ? null : cur));
    }, 280);
    if (!sendWs({ action: 'mouse', type: 'mousePressed', x: pt.x, y: pt.y, button, buttons: e.buttons, click_count: e.detail || 1 })) {
      void api.browserAction('click', { x: pt.x, y: pt.y, button, click_count: e.detail || 1 }).catch(() => {});
    }
  };

  const handleMouseUp = (e: React.MouseEvent<HTMLDivElement>) => {
    if (!liveState?.active) return;
    const pt = mapPointer(e.clientX, e.clientY);
    const button = MOUSE_BUTTON_NAMES[e.button] || 'left';
    sendWs({ action: 'mouse', type: 'mouseReleased', x: pt.x, y: pt.y, button, buttons: e.buttons, click_count: e.detail || 1 });
  };

  const handleMouseMove = (e: React.MouseEvent<HTMLDivElement>) => {
    if (!liveState?.active) return;
    const now = performance.now();
    // 30Hz hover/drag mouse move streaming (zero lag, enables hover menus & drag selection!)
    if (now - lastMoveSentRef.current < 32) return;
    lastMoveSentRef.current = now;
    const pt = mapPointer(e.clientX, e.clientY);
    sendWs({ action: 'mouse', type: 'mouseMoved', x: pt.x, y: pt.y, button: 'none', buttons: e.buttons });
  };

  const handleWheel = useCallback((e: WheelEvent) => {
    if (!liveState?.active) return;
    e.preventDefault();
    e.stopPropagation();
    const pt = mapPointer(e.clientX, e.clientY);
    const acc = scrollAccumRef.current;
    acc.dx += e.deltaX;
    acc.dy += e.deltaY;
    acc.x = pt.x;
    acc.y = pt.y;
    if (acc.raf !== null) return;
    acc.raf = window.requestAnimationFrame(() => {
      const dx = Math.round(acc.dx);
      const dy = Math.round(acc.dy);
      const sx = acc.x;
      const sy = acc.y;
      acc.dx = 0;
      acc.dy = 0;
      acc.raf = null;
      if (dx !== 0 || dy !== 0) {
        if (!sendWs({ action: 'scroll', x: sx, y: sy, delta_x: dx, delta_y: dy })) {
          void api.browserAction('scroll', { x: sx, y: sy, delta_x: dx, delta_y: dy }).catch(() => {});
        }
      }
    });
  }, [api, liveState?.active, mapPointer, sendWs]);

  useEffect(() => {
    const el = viewportRef.current;
    if (!el) return;
    el.addEventListener('wheel', handleWheel, { passive: false });
    return () => el.removeEventListener('wheel', handleWheel);
  }, [handleWheel]);

  const handleKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (!liveState?.active) return;
    // Support Ctrl/Cmd+V paste directly into focused browser input
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'v') {
      e.preventDefault();
      navigator.clipboard?.readText().then((txt) => {
        if (txt) sendWs({ action: 'type', text: txt });
      }).catch(() => {});
      return;
    }
    // Support common shortcuts (Ctrl+A, Ctrl+C, Ctrl+Z, Ctrl+X)
    if (e.ctrlKey || e.metaKey) {
      const k = e.key.toLowerCase();
      if (k === 'a' || k === 'c' || k === 'x' || k === 'z') {
        e.preventDefault();
        const mod = (e.ctrlKey ? 2 : 0) | (e.metaKey ? 4 : 0) | (e.shiftKey ? 8 : 0);
        sendWs({ action: 'key', key: k, modifiers: mod });
      }
      return;
    }
    if (e.altKey) return;

    const special = new Set([
      'Enter', 'Backspace', 'Tab', 'Escape', 'Delete',
      'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight',
      'Home', 'End', 'PageUp', 'PageDown',
    ]);
    if (special.has(e.key)) {
      e.preventDefault();
      sendWs({ action: 'key', key: e.key, modifiers: e.shiftKey ? 8 : 0 });
      return;
    }
    if (e.key.length === 1) {
      e.preventDefault();
      sendWs({ action: 'type', text: e.key });
    }
  };

  const startResizeDrag = (e: React.MouseEvent) => {
    e.preventDefault();
    const startX = e.clientX;
    const startW = panelWidth;
    const onMove = (ev: MouseEvent) => {
      const next = Math.max(340, Math.min(960, startW + (startX - ev.clientX)));
      setPanelWidth(next);
    };
    const onUp = () => {
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
  };

  return (
    <aside className="browser-panel" style={{ width: panelWidth }}>
      <div className="browser-resize-handle" title="Drag to resize browser" onMouseDown={startResizeDrag} />
      <div className="browser-panel-head">
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
          <span className={`tool-dot ${liveState?.active ? 'ok' : ''}`} style={!liveState?.active ? { background: 'var(--text-dim)' } : undefined} />
          <span style={{ fontFamily: 'var(--font-mono)', fontSize: 11.5, fontWeight: 600 }}>Browser</span>
          {navBusy && <span style={{ fontSize: 10.5, color: 'var(--amber)', marginLeft: 4 }}>…</span>}
        </span>
        <div style={{ display: 'inline-flex', gap: 4 }}>
          <button className="icon-btn" title="Back" disabled={navBusy || !liveState?.active} onClick={() => void runNav('back')}>←</button>
          <button className="icon-btn" title="Forward" disabled={navBusy || !liveState?.active} onClick={() => void runNav('forward')}>→</button>
          <button className="icon-btn" title="Reload" disabled={navBusy || !liveState?.active} onClick={() => void runNav('reload')}>↻</button>
          {onSwitchToFiles && (
            <button className="icon-btn" title="Switch to File Explorer" aria-label="Switch to File Explorer" onClick={onSwitchToFiles}>
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                <path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z" />
              </svg>
            </button>
          )}
          <button className="icon-btn" title="Hide browser" onClick={onClose}>×</button>
        </div>
      </div>

      <form
        className="browser-url-bar"
        onSubmit={(e) => {
          e.preventDefault();
          const u = urlInput.trim();
          if (u) void runNav('open', u);
        }}
      >
        <input
          className="field-input"
          value={urlInput}
          onFocus={() => { focusedUrlRef.current = true; }}
          onBlur={() => { focusedUrlRef.current = false; }}
          onChange={(e) => setUrlInput(e.target.value)}
          placeholder="https://example.com or http://localhost:5173"
        />
        <button type="submit" disabled={navBusy} style={{ fontSize: 11.5, padding: '5px 10px' }}>Go</button>
      </form>

      <div
        ref={viewportRef}
        tabIndex={0}
        className={`browser-viewport${liveState?.active ? ' interactive' : ''}`}
        onMouseDown={handleMouseDown}
        onMouseUp={handleMouseUp}
        onMouseMove={handleMouseMove}
        onKeyDown={handleKeyDown}
        onContextMenu={(e) => { if (liveState?.active) e.preventDefault(); }}
        title={liveState?.active ? 'Click, drag, scroll, hover, or type directly inside the page' : undefined}
      >
        {liveState?.active ? (
          <>
            <canvas
              ref={canvasRef}
              style={{
                width: '100%',
                height: '100%',
                display: hasFrame ? 'block' : 'none',
                objectFit: 'fill',
              }}
            />
            {!hasFrame && (
              <div className="browser-empty">
                <div>Loading page…</div>
              </div>
            )}
            {clickPulse && (
              <span
                className="browser-click-pulse"
                style={{ left: `${clickPulse.x}%`, top: `${clickPulse.y}%` }}
              />
            )}
          </>
        ) : (
          <div className="browser-empty">
            <div>No active page yet</div>
            <div style={{ fontSize: 11, color: 'var(--text-dim)', marginTop: 4 }}>
              Enter a URL above or ask the agent to open a page.
            </div>
          </div>
        )}
      </div>

      <div className="browser-panel-foot">
        <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
          {liveState?.title || (liveState?.active ? 'Live WebSocket · click, drag, scroll, type' : 'Idle')}
        </span>
        {liveState?.active && (
          <div style={{ display: 'inline-flex', alignItems: 'center', gap: 6, flexShrink: 0 }}>
            {onAttachScreenshot && hasFrame && (
              <button
                className="pill-btn"
                style={{ fontSize: 10.5, padding: '2px 8px' }}
                title="Attach current browser view as an image in the chat composer"
                onClick={() => {
                  const canvas = canvasRef.current;
                  if (!canvas) return;
                  try {
                    const dataUrl = canvas.toDataURL('image/jpeg', 0.86);
                    const b64 = dataUrl.split(',')[1] || '';
                    if (b64) {
                      onAttachScreenshot({
                        data_base64: b64,
                        mime_type: 'image/jpeg',
                        filename: `browser_${Date.now()}.jpg`,
                      });
                    }
                  } catch {
                    // ignore
                  }
                }}
              >
                Send to chat
              </button>
            )}
            <button
              className="pill-btn red"
              style={{ fontSize: 10.5, padding: '2px 8px' }}
              disabled={navBusy}
              onClick={() => void runNav('close')}
            >
              Stop
            </button>
          </div>
        )}
      </div>
    </aside>
  );
}

// Copyright (c) 2026 TrixSec - MIT License
// File: web-app/src/utils/particleBackground.ts - Full-screen flowing dot-field canvas background.

export interface ParticleBackgroundOptions {
  spacing?: number;
  amp?: number;
  speed?: number;
  color?: string;
}

/**
 * Flowing dot-field background.
 * Usage: const stop = particleBackground(hostEl);
 */
export function particleBackground(
  host: HTMLElement,
  opts: ParticleBackgroundOptions = {},
): () => void {
  const { spacing = 11, amp = 48, speed = 1, color = '255,255,255' } = opts;
  const canvas = document.createElement('canvas');
  const ctx = canvas.getContext('2d');
  if (!ctx) return () => {};

  canvas.setAttribute('aria-hidden', 'true');
  canvas.style.cssText =
    'position:absolute;inset:0;width:100%;height:100%;z-index:-1;pointer-events:none';
  if (getComputedStyle(host).position === 'static') host.style.position = 'relative';
  host.style.isolation = 'isolate';
  host.prepend(canvas);

  const still = window.matchMedia('(prefers-reduced-motion: reduce)');
  const LEVELS = 12;
  let w = 0;
  let h = 0;
  let raf = 0;
  let last = 0;

  // Layered, domain-warped sines: cheap, smooth, never visibly repeating
  const field = (x: number, y: number, t: number): number => {
    const u = x + 90 * Math.sin(y * 0.0065 + t * 0.35);
    const v = y + 90 * Math.sin(x * 0.0050 - t * 0.27);
    return (
      0.55 * Math.sin(u * 0.0105 + v * 0.0042 + t * 0.5) +
      0.30 * Math.sin(v * 0.0140 - u * 0.0038 - t * 0.4) +
      0.15 * Math.sin((u + v) * 0.0210 + t * 0.7)
    );
  };

  function draw(t: number): void {
    if (!ctx || w <= 0 || h <= 0) return;
    ctx.clearRect(0, 0, w, h);
    const paths = Array.from({ length: LEVELS }, () => new Path2D());
    const cx = w * 0.56;
    const cy = h * 0.44;

    for (let x = -amp; x < w + amp; x += spacing) {
      for (let y = -amp; y < h + amp; y += spacing * 0.75) {
        const z = field(x, y, t);
        const slope = field(x + spacing, y, t) - z;
        // Folds (where columns bunch up) catch the light
        const fold = Math.max(0, (-slope * amp) / spacing);
        const px = x + z * amp;
        const py = y + z * amp * 0.6;
        // Keep the middle calm behind the wordmark
        const d = Math.hypot((px - cx) / 330, (py - cy) / 170);
        const calm = Math.min(1, 0.15 + d * d * 0.6);
        const a = Math.min(1, 0.16 + fold * 1.1 + z * 0.08) * calm;
        if (a < 0.04) continue;
        const size = 1 + Math.min(0.8, fold);
        paths[Math.min(LEVELS - 1, (a * LEVELS) | 0)].rect(px, py, size, size);
      }
    }
    paths.forEach((p, i) => {
      ctx.fillStyle = `rgba(${color},${(i + 1) / LEVELS})`;
      ctx.fill(p);
    });
  }

  function loop(now: number): void {
    raf = requestAnimationFrame(loop);
    if (now - last < 33) return; // ~30 fps is plenty for slow drift
    last = now;
    draw((now / 1000) * speed);
  }

  function start(): void {
    cancelAnimationFrame(raf);
    if (still.matches) draw(0);
    else raf = requestAnimationFrame(loop);
  }

  const ro = new ResizeObserver(() => {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    w = host.clientWidth;
    h = host.clientHeight;
    canvas.width = Math.max(1, Math.round(w * dpr));
    canvas.height = Math.max(1, Math.round(h * dpr));
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    draw((last / 1000) * speed);
  });
  ro.observe(host);
  still.addEventListener('change', start);
  start();

  return () => {
    cancelAnimationFrame(raf);
    ro.disconnect();
    still.removeEventListener('change', start);
    canvas.remove();
  };
}

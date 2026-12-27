// Copyright (c) 2026 TrixSec - MIT License
// File: web-app/src/components/FlowGraphView.tsx - Interactive #000000 HC SVG FlowGraph component.

import { useMemo, useState } from 'react';
import type { FlowGraphSpec, FlowNode } from '../types';

const NODE_W = 200;
const NODE_H = 58;
const GAP_X = 38;
const GAP_Y = 58;
const PAD = 24;

export function FlowGraphView({ spec }: { spec: FlowGraphSpec }) {
  const [selected, setSelected] = useState<FlowNode | null>(null);
  const horizontal = spec.layout === 'horizontal';

  const { svgW, svgH, positions } = useMemo(() => {
    const rows = new Map<number, FlowNode[]>();
    spec.nodes.forEach((n, idx) => {
      const r = typeof n.row === 'number' ? n.row : idx + 1;
      const list = rows.get(r) ?? [];
      list.push(n);
      rows.set(r, list);
    });
    const sorted = [...rows.entries()].sort((a, b) => a[0] - b[0]);
    const maxPerRow = Math.max(1, ...sorted.map(([, list]) => list.length));
    const totalCols = horizontal ? sorted.length : maxPerRow;
    const totalRows = horizontal ? maxPerRow : sorted.length;
    const w = Math.max(420, PAD * 2 + totalCols * NODE_W + (totalCols - 1) * GAP_X);
    const h = Math.max(160, PAD * 2 + totalRows * NODE_H + (totalRows - 1) * GAP_Y);
    const pos = new Map<string, { x: number; y: number; node: FlowNode }>();

    sorted.forEach(([, list], rIdx) => {
      list.forEach((n, cIdx) => {
        if (horizontal) {
          const offset = ((maxPerRow - list.length) * (NODE_H + GAP_Y)) / 2;
          pos.set(n.id, { x: PAD + rIdx * (NODE_W + GAP_X), y: PAD + offset + cIdx * (NODE_H + GAP_Y), node: n });
        } else {
          const offset = ((maxPerRow - list.length) * (NODE_W + GAP_X)) / 2;
          pos.set(n.id, { x: PAD + offset + cIdx * (NODE_W + GAP_X), y: PAD + rIdx * (NODE_H + GAP_Y), node: n });
        }
      });
    });

    return { svgW: w, svgH: h, positions: pos };
  }, [spec.nodes, horizontal]);

  const edges = spec.edges ?? [];

  return (
    <div className="genui-card">
      <div className="genui-header">
        <span>{spec.title || 'Architecture FlowGraph'}</span>
        <span style={{ color: 'var(--accent)', fontSize: 11 }}>
          {spec.layout || 'vertical'} · {spec.nodes.length} nodes
        </span>
      </div>
      <div className="flow-canvas">
        <svg width={svgW} height={svgH} viewBox={`0 0 ${svgW} ${svgH}`}>
          <defs>
            <marker id="fg-arrow" viewBox="0 0 10 10" refX={9} refY={5} markerWidth={6} markerHeight={6} orient="auto-start-reverse">
              <path d="M 0 1 L 10 5 L 0 9 z" fill="#6fc3df" />
            </marker>
          </defs>
          {edges.map((e, idx) => {
            const a = positions.get(e.from);
            const b = positions.get(e.to);
            if (!a || !b) return null;
            const d = horizontal
              ? `M ${a.x + NODE_W} ${a.y + NODE_H / 2} C ${(a.x + NODE_W + b.x) / 2} ${a.y + NODE_H / 2}, ${(a.x + NODE_W + b.x) / 2} ${b.y + NODE_H / 2}, ${b.x} ${b.y + NODE_H / 2}`
              : `M ${a.x + NODE_W / 2} ${a.y + NODE_H} C ${a.x + NODE_W / 2} ${(a.y + NODE_H + b.y) / 2}, ${b.x + NODE_W / 2} ${(a.y + NODE_H + b.y) / 2}, ${b.x + NODE_W / 2} ${b.y}`;
            return <path key={idx} d={d} fill="none" stroke="#6fc3df" strokeWidth={1.5} markerEnd="url(#fg-arrow)" />;
          })}
          {[...positions.values()].map(({ x, y, node }) => {
            const st = node.status || 'pending';
            const dot = st === 'done' ? '#89d185' : st === 'active' ? '#f38518' : '#6fc3df';
            return (
              <g key={node.id} className={`flow-node ${st}`} onClick={() => setSelected(node)}>
                <rect x={x} y={y} width={NODE_W} height={NODE_H} />
                <circle cx={x + 14} cy={y + (node.subtitle ? 20 : 29)} r={4} fill={dot} />
                <text x={x + 26} y={y + (node.subtitle ? 24 : 33)} fill="#ffffff" fontFamily="Cascadia Code, Consolas, monospace" fontSize={12} fontWeight={600}>
                  {node.label.slice(0, 22)}
                </text>
                {node.subtitle && (
                  <text x={x + 26} y={y + 42} fill="#c8c8c8" fontFamily="Cascadia Code, Consolas, monospace" fontSize={10.5}>
                    {node.subtitle.slice(0, 26)}
                  </text>
                )}
              </g>
            );
          })}
        </svg>
      </div>
      <div className="genui-detail">
        {selected
          ? `[${(selected.status || 'pending').toUpperCase()}] ${selected.label}${selected.subtitle ? ` - ${selected.subtitle}` : ''}${selected.description ? ` | ${selected.description}` : ''}`
          : 'Click any node to inspect details.'}
      </div>
    </div>
  );
}

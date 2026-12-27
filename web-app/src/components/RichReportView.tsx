// Copyright (c) 2026 TrixSec - MIT License
// File: web-app/src/components/RichReportView.tsx - ChatGPT-style structured report cards (KPI, Issue, Bar Chart, Action Plan, Header).

import React from 'react';

type Tone = 'green' | 'red' | 'amber' | 'blue' | 'muted' | 'default';

interface KpiItem {
  value: string;
  label: string;
  tone?: Tone;
}

interface TableBlock {
  title?: string;
  headers: string[];
  rows: string[][];
  boldLastRow?: boolean;
}

interface BarItem {
  label: string;
  value: number; // 0..100
  display?: string;
  tone?: Tone;
}

interface ActionStep {
  title: string;
  description?: string;
  priority?: string; // High priority | Medium priority | Low priority | Enhancement
  tone?: Tone;
}

export interface RichCardSpec {
  type?: 'header' | 'kpi_card' | 'issue_card' | 'bar_card' | 'action_plan' | 'stack';
  cards?: RichCardSpec[];
  title?: string;
  badge?: string;
  badgeTone?: Tone;
  meta?: string;
  chips?: Array<{ label: string; value: string }>;
  kpis?: KpiItem[];
  footer?: string[];
  table?: TableBlock;
  footnote?: string;
  highlight?: { value: string; label: string; subtitle?: string; tone?: Tone };
  bars?: BarItem[];
  steps?: ActionStep[];
}

function isNumericCell(val: string): boolean {
  return /^([<>~≈+-]?\s*\d[\d,._]*\s*(%|ms|s|KB|MB|GB|Qs|x)?|\d+\/\d+)$/i.test((val || '').trim());
}

function inferPriorityTone(priority?: string, explicit?: Tone): Tone {
  if (explicit) return explicit;
  const p = (priority || '').toLowerCase();
  if (p.includes('high') || p.includes('critical') || p.includes('mismatch') || p.includes('contradiction')) return 'red';
  if (p.includes('med') || p.includes('warn')) return 'amber';
  if (p.includes('enhance') || p.includes('info') || p.startsWith('/')) return 'blue';
  if (p.includes('pass') || p.includes('complete') || p.includes('ok') || p.includes('done')) return 'green';
  return 'muted';
}

function RenderTable({ table }: { table: TableBlock }) {
  return (
    <div className="cgpt-table-block">
      {table.title && <div className="cgpt-subhead">{table.title}</div>}
      <table className="cgpt-table">
        <thead>
          <tr>
            {table.headers.map((h, hi) => (
              <th key={hi} className={hi > 0 && table.rows.every((r) => isNumericCell(r[hi] ?? '')) ? 'num' : ''}>
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {table.rows.map((row, ri) => {
            const isBold = table.boldLastRow && ri === table.rows.length - 1;
            return (
              <tr key={ri} className={isBold ? 'total-row' : ''}>
                {row.map((cell, ci) => (
                  <td key={ci} className={ci > 0 && isNumericCell(cell) ? 'num' : ''}>
                    {cell}
                  </td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function SingleCard({ spec }: { spec: RichCardSpec }) {
  const kind = spec.type || (spec.steps ? 'action_plan' : spec.bars ? 'bar_card' : spec.table ? 'issue_card' : 'kpi_card');

  if (kind === 'header') {
    const bTone = inferPriorityTone(spec.badge, spec.badgeTone);
    return (
      <div className="cgpt-report-header">
        {spec.title && <h2 className="cgpt-report-title">{spec.title}</h2>}
        {(spec.badge || spec.meta) && (
          <div className="cgpt-header-meta">
            {spec.badge && <span className={`cgpt-pill tone-${bTone}`}>{spec.badge}</span>}
            {spec.meta && <span className="cgpt-meta-right">{spec.meta}</span>}
          </div>
        )}
        {spec.chips && spec.chips.length > 0 && (
          <div className="cgpt-chips">
            {spec.chips.map((ch, idx) => (
              <div key={idx} className="cgpt-chip-row">
                <span className="cgpt-chip-label">{ch.label}:</span>
                <code className="cgpt-chip-val">{ch.value}</code>
              </div>
            ))}
          </div>
        )}
      </div>
    );
  }

  if (kind === 'action_plan' && spec.steps) {
    return (
      <div className="cgpt-card">
        {spec.title && <div className="cgpt-card-head"><span className="cgpt-card-title">{spec.title}</span></div>}
        <div className="cgpt-timeline">
          {spec.steps.map((st, idx) => {
            const pTone = inferPriorityTone(st.priority, st.tone);
            return (
              <div key={idx} className="cgpt-step">
                <div className="cgpt-step-rail">
                  <span className="cgpt-step-num">{idx + 1}</span>
                  {idx < spec.steps!.length - 1 && <span className="cgpt-step-line" />}
                </div>
                <div className="cgpt-step-body">
                  <div className="cgpt-step-title">{st.title}</div>
                  {st.description && <div className="cgpt-step-desc">{st.description}</div>}
                  {st.priority && <span className={`cgpt-pill tone-${pTone}`}>{st.priority}</span>}
                </div>
              </div>
            );
          })}
        </div>
      </div>
    );
  }

  const bTone = inferPriorityTone(spec.badge, spec.badgeTone);
  return (
    <div className="cgpt-card">
      {(spec.title || spec.badge) && (
        <div className="cgpt-card-head">
          <span className="cgpt-card-title">{spec.title}</span>
          {spec.badge && <span className={`cgpt-pill tone-${bTone}`}>{spec.badge}</span>}
        </div>
      )}

      {spec.kpis && spec.kpis.length > 0 && (
        <div className={`cgpt-kpi-grid cols-${Math.min(4, Math.max(2, spec.kpis.length))}`}>
          {spec.kpis.map((k, idx) => (
            <div key={idx} className="cgpt-kpi">
              <div className={`cgpt-kpi-val tone-${k.tone || 'default'}`}>{k.value}</div>
              <div className="cgpt-kpi-lbl">{k.label}</div>
            </div>
          ))}
        </div>
      )}

      {spec.table && <RenderTable table={spec.table} />}

      {spec.highlight && (
        <div className="cgpt-highlight">
          <div className="cgpt-highlight-top">
            <span className={`cgpt-kpi-val tone-${spec.highlight.tone || 'green'}`}>{spec.highlight.value}</span>
            <span className="cgpt-highlight-lbl">{spec.highlight.label}</span>
          </div>
          {spec.highlight.subtitle && <div className="cgpt-highlight-sub">{spec.highlight.subtitle}</div>}
        </div>
      )}

      {spec.bars && spec.bars.length > 0 && (
        <div className="cgpt-bars">
          {spec.bars.map((b, idx) => (
            <div key={idx} className="cgpt-bar-track">
              <div
                className={`cgpt-bar-fill tone-${b.tone || (idx === 0 ? 'green' : 'muted')}`}
                style={{ width: `${Math.max(2, Math.min(100, Number(b.value) || 0))}%` }}
              />
            </div>
          ))}
          <div className="cgpt-bar-legend">
            {spec.bars.map((b, idx) => (
              <span key={idx}>{b.display || `${b.label} · ${b.value}%`}</span>
            ))}
          </div>
        </div>
      )}

      {spec.footnote && <div className="cgpt-footnote">{spec.footnote}</div>}

      {spec.footer && spec.footer.length > 0 && (
        <div className="cgpt-card-footer">
          {spec.footer.map((line, idx) => (
            <div key={idx}>{line}</div>
          ))}
        </div>
      )}
    </div>
  );
}

export function RichReportView({ spec }: { spec: RichCardSpec | RichCardSpec[] }) {
  const list = Array.isArray(spec) ? spec : spec.cards ? spec.cards : [spec];
  return (
    <div className="cgpt-stack">
      {list.map((item, idx) => (
        <SingleCard key={idx} spec={item} />
      ))}
    </div>
  );
}

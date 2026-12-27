// Copyright (c) 2026 TrixSec - MIT License
// File: web-app/src/components/QuestionCard.tsx - Full AskUserQuestion (1-4 questions, label+description+preview, multiSelect, Other).

import { useEffect, useState } from 'react';

export interface QuestionOptionItem {
  label: string;
  description?: string;
  preview?: string;
}

export interface StructuredQuestion {
  question: string;
  header: string;
  options: QuestionOptionItem[];
  multiSelect: boolean;
}

export interface PendingQuestionState {
  questionId: string;
  questions: StructuredQuestion[];
  // Backwards-compatible fields
  question: string;
  options: string[];
  header?: string;
  multiSelect?: boolean;
}

function parseRecommended(raw: string): { label: string; recommended: boolean } {
  const suffix = /\s*\((?:recommended|推荐)\)\s*$/i;
  return suffix.test(raw)
    ? { label: raw.replace(suffix, ''), recommended: true }
    : { label: raw, recommended: false };
}

export function QuestionCard({
  pending,
  onSubmit,
  onSkip,
}: {
  pending: PendingQuestionState;
  onSubmit: (payload: { answers: Record<string, string>; selected: string[]; custom: string }) => Promise<void> | void;
  onSkip: () => Promise<void> | void;
}) {
  const questions: StructuredQuestion[] =
    pending.questions && pending.questions.length > 0
      ? pending.questions
      : [
          {
            question: pending.question,
            header: pending.header || 'Question',
            options: (pending.options || []).map((o) => ({ label: o, description: '' })),
            multiSelect: Boolean(pending.multiSelect),
          },
        ];

  const [stepIdx, setStepIdx] = useState(0);
  const [selectedByQ, setSelectedByQ] = useState<Record<number, string[]>>({});
  const [otherByQ, setOtherByQ] = useState<Record<number, string>>({});
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setStepIdx(0);
    setSelectedByQ({});
    setOtherByQ({});
    setBusy(false);
  }, [pending.questionId]);

  const activeQ = questions[Math.min(stepIdx, questions.length - 1)];
  const curSel = selectedByQ[stepIdx] ?? [];
  const curOther = otherByQ[stepIdx] ?? '';

  const buildAnswerForIndex = (idx: number): string => {
    const sel = selectedByQ[idx] ?? [];
    const cust = (otherByQ[idx] ?? '').trim();
    const parts = [...sel];
    if (cust) parts.push(cust);
    return parts.join(', ');
  };

  const toggleOption = (optLabel: string) => {
    if (busy) return;
    setSelectedByQ((prev) => {
      const existing = prev[stepIdx] ?? [];
      if (!activeQ.multiSelect) {
        return { ...prev, [stepIdx]: existing[0] === optLabel ? [] : [optLabel] };
      }
      const next = existing.includes(optLabel) ? existing.filter((x) => x !== optLabel) : [...existing, optLabel];
      return { ...prev, [stepIdx]: next };
    });
  };

  const anyAnswered = questions.some((_, idx) => buildAnswerForIndex(idx).length > 0);
  const curAnswered = buildAnswerForIndex(stepIdx).length > 0;
  const isLastStep = stepIdx >= questions.length - 1;

  const submitAll = async (overrideSingle?: { selected?: string[]; custom?: string }) => {
    if (busy) return;
    const answers: Record<string, string> = {};
    questions.forEach((q, idx) => {
      let val = buildAnswerForIndex(idx);
      if (idx === stepIdx && overrideSingle) {
        const parts = [...(overrideSingle.selected ?? [])];
        if (overrideSingle.custom?.trim()) parts.push(overrideSingle.custom.trim());
        val = parts.join(', ');
      }
      if (val) answers[q.question] = val;
    });
    if (Object.keys(answers).length === 0) return;

    setBusy(true);
    try {
      const firstSel = overrideSingle?.selected ?? selectedByQ[0] ?? [];
      const firstCustom = (overrideSingle?.custom ?? otherByQ[0] ?? '').trim();
      await onSubmit({ answers, selected: firstSel, custom: firstCustom });
    } finally {
      setBusy(false);
    }
  };

  const handleSkip = async () => {
    if (busy) return;
    setBusy(true);
    try {
      await onSkip();
    } finally {
      setBusy(false);
    }
  };

  const activePreview =
    !activeQ.multiSelect && curSel.length === 1
      ? activeQ.options.find((o) => o.label === curSel[0])?.preview
      : undefined;

  return (
    <div
      style={{
        margin: '0 auto 10px',
        width: '100%',
        maxWidth: 820,
        border: '1px solid #262626',
        borderRadius: 14,
        background: '#0a0a0a',
        padding: '14px 16px',
        boxShadow: '0 10px 28px rgba(0, 0, 0, 0.5)',
      }}
    >
      {/* Header / multi-question tabs */}
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, marginBottom: 8, flexWrap: 'wrap' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
          {questions.map((q, idx) => {
            const done = buildAnswerForIndex(idx).length > 0;
            const current = idx === stepIdx;
            return (
              <button
                key={`${q.header}-${idx}`}
                type="button"
                onClick={() => setStepIdx(idx)}
                style={{
                  fontFamily: 'var(--font-mono)',
                  fontSize: 11,
                  fontWeight: 600,
                  padding: '3px 9px',
                  borderRadius: 999,
                  border: `1px solid ${current ? '#22c55e' : done ? '#14532d' : '#262626'}`,
                  background: current ? '#0c2919' : done ? 'rgba(34, 197, 94, 0.08)' : '#141414',
                  color: current ? '#4ade80' : done ? '#86efac' : '#9ca3af',
                  cursor: 'pointer',
                }}
              >
                {done ? '✓ ' : ''}{q.header || `Q${idx + 1}`}
              </button>
            );
          })}
        </div>
        <span style={{ fontFamily: 'var(--font-mono)', fontSize: 11, color: '#9ca3af' }}>
          {activeQ.multiSelect ? 'Multi-select · pick one or more' : 'Pick an option or type Other'}
        </span>
      </div>

      <div style={{ fontSize: 14, fontWeight: 500, color: '#ffffff', lineHeight: 1.5, marginBottom: 10 }}>
        {activeQ.question}
      </div>

      {activeQ.options.length > 0 && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6, marginBottom: 10 }}>
          {activeQ.options.map((opt, i) => {
            const { label, recommended } = parseRecommended(opt.label);
            const active = curSel.includes(opt.label);
            return (
              <button
                key={`${opt.label}-${i}`}
                type="button"
                disabled={busy}
                onClick={() => toggleOption(opt.label)}
                style={{
                  textAlign: 'left',
                  padding: '9px 12px',
                  borderRadius: 10,
                  border: `1px solid ${active ? '#22c55e' : '#1f1f1f'}`,
                  background: active ? 'rgba(34, 197, 94, 0.1)' : '#111111',
                  color: '#ffffff',
                  cursor: busy ? 'default' : 'pointer',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 3,
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, width: '100%' }}>
                  <span style={{ fontSize: 13, fontWeight: 600 }}>
                    {activeQ.multiSelect ? (active ? '☑ ' : '☐ ') : (active ? '● ' : '○ ')}
                    {label}
                  </span>
                  {recommended && (
                    <span
                      style={{
                        fontFamily: 'var(--font-mono)',
                        fontSize: 10.5,
                        padding: '1px 7px',
                        borderRadius: 999,
                        background: '#0c2919',
                        color: '#4ade80',
                        border: '1px solid #14532d',
                      }}
                    >
                      Recommended
                    </span>
                  )}
                </div>
                {opt.description && (
                  <span style={{ fontSize: 12, color: '#9ca3af', lineHeight: 1.4, paddingLeft: 16 }}>
                    {opt.description}
                  </span>
                )}
              </button>
            );
          })}
        </div>
      )}

      {activePreview && (
        <pre
          style={{
            margin: '0 0 10px',
            padding: '10px 12px',
            borderRadius: 8,
            border: '1px solid #262626',
            background: '#000000',
            color: '#e5e7eb',
            fontFamily: 'var(--font-mono)',
            fontSize: 12,
            overflowX: 'auto',
            whiteSpace: 'pre-wrap',
          }}
        >
          {activePreview}
        </pre>
      )}

      {/* Automatic "Other" free-text input + actions */}
      <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
        <input
          className="field-input"
          value={curOther}
          disabled={busy}
          autoFocus={activeQ.options.length === 0}
          onChange={(e) => setOtherByQ((prev) => ({ ...prev, [stepIdx]: e.target.value }))}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault();
              if (!isLastStep && curAnswered) {
                setStepIdx((v) => Math.min(questions.length - 1, v + 1));
              } else if (anyAnswered) {
                void submitAll();
              }
            }
          }}
          placeholder={activeQ.options.length > 0 ? 'Other (type a custom answer)...' : 'Type your answer...'}
          style={{ flex: 1, background: '#111111', borderColor: '#262626', color: '#ffffff' }}
        />
        <button
          type="button"
          className="pill-btn"
          disabled={busy}
          onClick={() => void handleSkip()}
          style={{ fontSize: 11.5, padding: '6px 11px' }}
        >
          Skip
        </button>
        {!isLastStep ? (
          <button
            type="button"
            disabled={!curAnswered || busy}
            onClick={() => setStepIdx((v) => Math.min(questions.length - 1, v + 1))}
            style={{
              fontSize: 11.5,
              padding: '6px 13px',
              borderRadius: 8,
              border: 'none',
              background: curAnswered ? '#ffffff' : '#262626',
              color: curAnswered ? '#000000' : '#6b7280',
              fontWeight: 600,
              cursor: curAnswered ? 'pointer' : 'default',
            }}
          >
            Next →
          </button>
        ) : (
          <button
            type="button"
            disabled={!anyAnswered || busy}
            onClick={() => void submitAll()}
            style={{
              fontSize: 11.5,
              padding: '6px 13px',
              borderRadius: 8,
              border: 'none',
              background: anyAnswered ? '#22c55e' : '#262626',
              color: anyAnswered ? '#000000' : '#6b7280',
              fontWeight: 600,
              cursor: anyAnswered ? 'pointer' : 'default',
            }}
          >
            {busy ? 'Sending...' : 'Submit'}
          </button>
        )}
      </div>
    </div>
  );
}

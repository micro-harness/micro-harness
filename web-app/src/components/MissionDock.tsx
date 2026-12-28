// Copyright (c) 2026 TrixSec - MIT License
// File: web-app/src/components/MissionDock.tsx - Alive floating Mission Dock TODO above the Composer (zero emojis, pure icons).

import { CheckCircle2, ChevronDown, ChevronUp, ListTodo, X } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import type { TodoItem } from '../types';

function normalizeStatus(raw: string): 'done' | 'active' | 'pending' {
  const s = (raw || '').trim().toLowerCase();
  if (s === 'completed' || s === 'done' || s === 'x') return 'done';
  if (s === 'in_progress' || s === 'active' || s === 'running' || s === '~') return 'active';
  return 'pending';
}

function splitTodoText(content: string): { title: string; detail: string } {
  const clean = (content || '').trim();
  const sep = clean.match(/\s[-–—]\s/);
  if (sep && typeof sep.index === 'number' && sep.index > 3) {
    return {
      title: clean.slice(0, sep.index).trim(),
      detail: clean.slice(sep.index + sep[0].length).trim(),
    };
  }
  return { title: clean, detail: '' };
}

export function MissionDock({
  todos,
  streaming = false,
  onDismiss,
}: {
  todos: TodoItem[];
  streaming?: boolean;
  onDismiss?: () => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const prevDoneRef = useRef<Set<number>>(new Set());
  const [freshDone, setFreshDone] = useState<Set<number>>(new Set());

  useEffect(() => {
    const nowDone = new Set<number>();
    const newlyCompleted = new Set<number>();
    todos.forEach((t, idx) => {
      if (normalizeStatus(t.status) === 'done') {
        nowDone.add(idx);
        if (!prevDoneRef.current.has(idx)) {
          newlyCompleted.add(idx);
        }
      }
    });
    prevDoneRef.current = nowDone;
    if (newlyCompleted.size > 0) {
      setFreshDone(newlyCompleted);
      const timer = window.setTimeout(() => setFreshDone(new Set()), 650);
      return () => window.clearTimeout(timer);
    }
  }, [todos]);

  if (!todos || todos.length === 0) return null;

  const normalized = todos.map((t, idx) => ({
    idx,
    status: normalizeStatus(t.status),
    ...splitTodoText(t.content),
    raw: t.content,
  }));

  const doneCount = normalized.filter((t) => t.status === 'done').length;
  const activeTask =
    normalized.find((t) => t.status === 'active') ||
    normalized.find((t) => t.status === 'pending') ||
    normalized[normalized.length - 1];
  const allDone = doneCount === normalized.length;
  const isActivelyRunning = streaming && !allDone;
  const pct = Math.round((doneCount / normalized.length) * 100);
  const activeNum = activeTask ? activeTask.idx + 1 : normalized.length;

  return (
    <div className="mission-dock-wrap">
      <div className={`zh-collapse mission-sheet-collapse${expanded ? ' open' : ''}`} aria-hidden={!expanded}>
        <div className="zh-collapse-inner">
          <div className="mission-dock-sheet" role="region" aria-label="Mission plan">
            <div className="mission-dock-sheet-head">
              <div className="mission-dock-sheet-title">
                {allDone ? (
                  <CheckCircle2 size={13} className="mission-icon-done" />
                ) : (
                  <span className={isActivelyRunning ? 'mission-live-dot' : 'mission-idle-dot'} aria-hidden="true" />
                )}
                <span>Mission Plan</span>
                <span className="mission-dock-count">
                  {doneCount} of {normalized.length} completed ({pct}%)
                </span>
              </div>
              <div className="mission-dock-head-actions">
                <button
                  type="button"
                  className="mission-dock-min-btn"
                  onClick={() => setExpanded(false)}
                  aria-label="Minimize mission plan"
                >
                  <span>Minimize</span>
                  <ChevronDown size={13} />
                </button>
                {!streaming && onDismiss && (
                  <button
                    type="button"
                    className="mission-dock-min-btn"
                    onClick={() => {
                      setExpanded(false);
                      onDismiss();
                    }}
                    title="Dismiss mission plan"
                    aria-label="Dismiss mission plan"
                  >
                    <X size={13} />
                  </button>
                )}
              </div>
            </div>
            <div className="mission-dock-list">
              {normalized.map((item) => {
                const isDone = item.status === 'done';
                const isActive = item.status === 'active' && isActivelyRunning;
                const isFresh = freshDone.has(item.idx);
                return (
                  <div
                    key={`${item.idx}-${item.title.slice(0, 24)}`}
                    className={`mission-row${isActive ? ' active' : ''}${isDone ? ' done' : ''}`}
                  >
                    <span className="mission-row-icon" aria-hidden="true">
                      {isDone ? (
                        <svg width="14" height="14" viewBox="0 0 16 16" fill="none">
                          <circle cx="8" cy="8" r="6.5" stroke="rgba(255,255,255,0.28)" strokeWidth="1" />
                          <path
                            d="M5 8.2L7.1 10.3L11.2 5.8"
                            stroke="#ffffff"
                            strokeWidth="1.5"
                            strokeLinecap="round"
                            strokeLinejoin="round"
                            className={isFresh ? 'mission-check-draw' : undefined}
                          />
                        </svg>
                      ) : isActive ? (
                        <span className="mission-live-dot" />
                      ) : (
                        <span className="mission-pending-dot" />
                      )}
                    </span>
                    <div className="mission-row-body">
                      <span className="mission-row-title">
                        <span className="mission-row-num">{String(item.idx + 1).padStart(2, '0')}</span>
                        {item.title}
                      </span>
                      {item.detail && <span className="mission-row-detail">{item.detail}</span>}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      </div>

      <div className={`mission-dock-capsule${expanded ? ' expanded' : ''}${allDone ? ' all-done' : ''}`}>
        {isActivelyRunning && <span className="mission-dock-beam" aria-hidden="true" />}

        <button
          type="button"
          className="mission-dock-capsule-main"
          onClick={() => setExpanded((v) => !v)}
          aria-expanded={expanded}
          title={allDone ? 'All tasks completed' : activeTask?.raw}
        >
          <div className="mission-dock-left">
            <ListTodo size={13} className="mission-dock-lead-icon" aria-hidden="true" />
            <div className="mission-dock-segments" aria-hidden="true">
              {normalized.map((item) => (
                <span
                  key={item.idx}
                  className={`mission-seg ${item.status === 'active' && !isActivelyRunning ? 'paused' : item.status}`}
                />
              ))}
            </div>
            <div className="mission-dock-ticker" key={`${allDone ? 'done' : activeNum}-${activeTask?.title}`}>
              <span className="mission-dock-step">
                {allDone ? 'DONE' : `${String(activeNum).padStart(2, '0')}/${normalized.length}`}
              </span>
              <span className="mission-dock-current">
                {allDone ? `All ${normalized.length} tasks completed` : activeTask?.title}
              </span>
              {!allDone && activeTask?.detail && (
                <span className="mission-dock-sub">· {activeTask.detail}</span>
              )}
            </div>
          </div>

          <div className="mission-dock-right">
            <span className={`mission-dock-pct${allDone ? ' done' : ''}`}>{pct}%</span>
            <ChevronUp size={13} className={`zh-chev-flip${expanded ? ' open' : ''}`} />
          </div>
        </button>

        {!streaming && onDismiss && (
          <button
            type="button"
            className="mission-dock-dismiss"
            onClick={() => {
              setExpanded(false);
              onDismiss();
            }}
            title="Dismiss mission plan"
            aria-label="Dismiss mission plan"
          >
            <X size={12} />
          </button>
        )}
      </div>
    </div>
  );
}

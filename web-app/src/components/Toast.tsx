// Copyright (c) 2026 TrixSec - MIT License
// File: web-app/src/components/Toast.tsx - Sleek toast notifications stack.

import { AlertCircle, CheckCircle2, Info, X } from 'lucide-react';

export interface ToastItem {
  id: string;
  kind: 'ok' | 'err' | 'info';
  text: string;
}

export function ToastStack({ items, onDismiss }: { items: ToastItem[]; onDismiss: (id: string) => void }) {
  if (!items.length) return null;
  return (
    <div className="toast-stack" role="status" aria-live="polite">
      {items.map((t) => (
        <div key={t.id} className={`toast-item ${t.kind}`}>
          <span className="toast-ico" aria-hidden="true">
            {t.kind === 'ok' ? (
              <CheckCircle2 size={16} />
            ) : t.kind === 'err' ? (
              <AlertCircle size={16} />
            ) : (
              <Info size={16} />
            )}
          </span>
          <span className="toast-text">{t.text}</span>
          <button
            type="button"
            className="toast-close"
            aria-label="Dismiss notification"
            onClick={() => onDismiss(t.id)}
          >
            <X size={14} />
          </button>
        </div>
      ))}
    </div>
  );
}

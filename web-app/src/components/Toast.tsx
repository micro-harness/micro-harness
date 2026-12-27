// Copyright (c) 2026 TrixSec - MIT License
// File: web-app/src/components/Toast.tsx - Lightweight toast notifications stack.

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
        <button key={t.id} className={`toast-item ${t.kind}`} onClick={() => onDismiss(t.id)}>
          <span>{t.text}</span>
        </button>
      ))}
    </div>
  );
}

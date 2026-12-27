// Copyright (c) 2026 TrixSec - MIT License
// File: web-app/src/components/GenerativeUiRenderer.tsx - Zod-validated allowlist renderer for Generative UI payloads.

import { FlowGraphSpecSchema } from '../types';
import { FlowGraphView } from './FlowGraphView';

export function GenerativeUiRenderer({ raw }: { raw: unknown }) {
  const parsed = FlowGraphSpecSchema.safeParse(raw);
  if (parsed.success) {
    return <FlowGraphView spec={parsed.data} />;
  }
  return (
    <div className="code-block">
      <div className="code-block-header"><span>ui.present (invalid spec)</span></div>
      <pre>{JSON.stringify(raw, null, 2)}</pre>
    </div>
  );
}

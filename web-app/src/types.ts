// Copyright (c) 2026 TrixSec - MIT License
// File: web-app/src/types.ts - Zod schemas for Generative UI / FlowGraph and shared app types.

import { z } from 'zod';

export const FlowNodeSchema = z.object({
  id: z.string(),
  label: z.string(),
  subtitle: z.string().optional(),
  description: z.string().optional(),
  status: z.enum(['done', 'active', 'pending']).optional(),
  row: z.number().optional(),
  group: z.string().optional(),
});

export const FlowEdgeSchema = z.object({
  from: z.string(),
  to: z.string(),
  label: z.string().optional(),
});

export const FlowGraphSpecSchema = z.object({
  component: z.literal('FlowGraph').optional(),
  title: z.string().optional(),
  layout: z.enum(['vertical', 'horizontal']).optional(),
  nodes: z.array(FlowNodeSchema).min(1),
  edges: z.array(FlowEdgeSchema).optional(),
});

export type FlowNode = z.infer<typeof FlowNodeSchema>;
export type FlowEdge = z.infer<typeof FlowEdgeSchema>;
export type FlowGraphSpec = z.infer<typeof FlowGraphSpecSchema>;

export interface WorkingStep {
  kind: 'thinking' | 'tool' | 'injection' | 'narration' | 'steer' | 'question';
  text: string;
  stepNumber?: number;
  callId?: string;
  questionId?: string;
  answered?: string;
  toolName?: string;
  status?: 'running' | 'ok' | 'err';
  args?: Record<string, unknown>;
  argsPreview?: string;
  outputPreview?: string;
  spilled?: boolean;
  sections?: { name: string; text: string }[];
}

export interface ChatEntry {
  id: string;
  kind: 'user' | 'assistant' | 'working' | 'flowgraph' | 'question' | 'error' | 'recap';
  text?: string;
  images?: ImagePayload[];
  spec?: FlowGraphSpec;
  steps?: WorkingStep[];
  question?: string;
  options?: string[];
  answered?: string;
  ttftMs?: number;
  liveAction?: string;
  timestamp?: number;
  summary?: { model: string; duration?: string; tokPerSec?: string };
}

export interface StreamEvent {
  seq?: number;
  ts?: number;
  type: string;
  run_id?: string;
  agent_id?: string;
  session_id?: string;
  data?: Record<string, unknown>;
}

export interface SessionInfo {
  session_id: string;
  agent_id: string;
  summary: string;
  title?: string;
  updated_at: number;
  pinned?: boolean;
  archived?: boolean;
}

export interface TodoItem {
  content: string;
  status: string;
}

export interface SubagentInfo {
  task_id: string;
  agent_id: string;
  role: string;
  label: string;
  status: 'running' | 'completed' | 'failed';
  elapsed_ms: number;
  session_id: string;
  parent_session_id?: string;
  worktree?: string;
  team_name?: string;
  fork_context?: boolean;
  verdict?: string;
  task_preview?: string;
  output_preview?: string;
  error?: string;
}

export interface AdaptationProfile {
  turns: number;
  verbosity: string;
  formality: string;
  thinking_style: string;
}

export interface ImagePayload {
  data_base64: string;
  mime_type: string;
  filename: string;
}

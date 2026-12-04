import { apiCall, apiSend, apiUpload } from './api-call';

export type GoalStep = {
  id: string;
  sequence: number;
  title: string;
  description: string;
  agent_id: string;
  due_on: string | null;
  status: string;
  command_id: string | null;
  outcome: string;
};

export type CheckIn = {
  id: string;
  value: string | null;
  note: string;
  source: string;
  created_at: string;
};

export type Goal = {
  id: string;
  title: string;
  objective: string;
  metric: string;
  unit: string;
  baseline: string | null;
  target: string | null;
  current: string | null;
  due_on: string | null;
  status: string;
  review_every_days: number;
  plan_summary: string;
  last_review: string;
  last_reviewed_at: string | null;
  next_review_at: string | null;
  created_at: string;
  steps: GoalStep[];
  check_ins: CheckIn[];
};

export type Suggestion = {
  id: string;
  kind: string;
  title: string;
  rationale: string;
  priority: string;
  href: string | null;
  status: string;
  decision_note: string;
  result: Record<string, unknown> | null;
  created_at: string;
};

export type Policy = {
  id: string;
  action_kind: string;
  mode: 'ask' | 'auto';
  max_per_day: number;
  active_from_hour: number;
  active_to_hour: number;
  max_amount: string | null;
};

export type Preference = {
  id: string;
  user_id: string | null;
  category: string;
  subject: string;
  content: string;
  source: string;
  uses: number;
  active: boolean;
  created_at: string;
};

export type Handoff = {
  id: string;
  source_agent: string;
  target_agent: string;
  trigger: string;
  summary: string;
  command_id: string | null;
  created_at: string;
};

export type TimelineEntry = {
  at: string;
  kind: 'suggestion' | 'auto' | 'handoff' | 'approval' | 'execution' | 'event';
  title: string;
  why: string;
  outcome: string;
  href: string | null;
};

export type KikoOverview = {
  suggestions: Suggestion[];
  goals: Goal[];
  kinds: Record<string, string>;
  auto_allowed: string[];
  categories: Record<string, string>;
  agents: Record<string, string>;
  can_manage: boolean;
};

export type GoalInput = {
  title: string;
  objective: string;
  metric?: string;
  unit?: string;
  baseline?: string | null;
  target?: string | null;
  due_on?: string | null;
  review_every_days?: number;
};

export const kiko = {
  overview: () => apiCall<KikoOverview>('/kiko/overview'),
  goals: () => apiCall<Goal[]>('/kiko/goals'),
  createGoal: (value: GoalInput) =>
    apiSend<{ goal: Goal; job_id: string }>('POST', '/kiko/goals', value),
  updateGoal: (id: string, value: Partial<GoalInput> & { status?: string }) =>
    apiSend<Goal>('PATCH', `/kiko/goals/${id}`, value),
  checkIn: (id: string, value: string | null, note: string) =>
    apiSend<Goal>('POST', `/kiko/goals/${id}/check-ins`, { value, note }),
  reviewGoal: (id: string) =>
    apiSend<{ job_id: string }>('POST', `/kiko/goals/${id}/review`),
  startStep: (id: string) =>
    apiSend<GoalStep>('POST', `/kiko/goal-steps/${id}/start`),
  suggestions: (state = 'pending') =>
    apiCall<Suggestion[]>(`/kiko/suggestions?state=${state}`),
  decide: (id: string, accept: boolean, note = '') =>
    apiSend<Suggestion>('POST', `/kiko/suggestions/${id}/decision`, {
      accept,
      note,
    }),
  scan: () => apiSend<{ new_suggestions: number }>('POST', '/kiko/scan'),
  policies: () => apiCall<Policy[]>('/kiko/policies'),
  setPolicy: (kind: string, value: Omit<Policy, 'id' | 'action_kind'>) =>
    apiSend<Policy>('PUT', `/kiko/policies/${encodeURIComponent(kind)}`, value),
  preferences: () => apiCall<Preference[]>('/kiko/preferences'),
  addPreference: (category: string, content: string, subject = '') =>
    apiSend<Preference>('POST', '/kiko/preferences', {
      category,
      content,
      subject,
    }),
  updatePreference: (
    id: string,
    value: { content?: string; subject?: string; active?: boolean },
  ) => apiSend<Preference>('PATCH', `/kiko/preferences/${id}`, value),
  deletePreference: (id: string) =>
    apiSend<void>('DELETE', `/kiko/preferences/${id}`),
  handoffs: () => apiCall<Handoff[]>('/kiko/handoffs'),
  timeline: (days = 7) =>
    apiCall<TimelineEntry[]>(`/kiko/timeline?days=${days}`),
  voice: (audio: Blob, create: boolean) => {
    const form = new FormData();
    const type = audio.type.includes('mp4') ? 'm4a' : 'webm';
    form.append('audio', audio, `voz.${type}`);
    form.append('create', create ? 'true' : 'false');
    form.append('language', 'pt');
    return apiUpload<{
      text: string;
      duration_seconds: number;
      command_id?: string;
    }>('/kiko/voice', form);
  },
  command: (text: string) =>
    apiSend<{ command_id: string }>('POST', '/kiko/commands', { text }),
};

export const SUGGESTION_STATUS: Record<string, string> = {
  pending: 'À espera de decisão',
  accepted: 'Aceite',
  dismissed: 'Recusada',
  auto_executed: 'Feita automaticamente',
  expired: 'Expirou',
  failed: 'Falhou',
};

export const GOAL_STATUS: Record<string, string> = {
  planning: 'A planear',
  active: 'Ativo',
  paused: 'Em pausa',
  completed: 'Concluído',
  cancelled: 'Cancelado',
};

export const STEP_STATUS: Record<string, string> = {
  planned: 'Planeado',
  in_progress: 'Em curso',
  done: 'Feito',
  skipped: 'Ignorado',
  failed: 'Falhou',
};

export const PRIORITY: Record<string, string> = {
  high: 'Alta',
  normal: 'Normal',
  low: 'Baixa',
};

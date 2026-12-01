import { apiError } from './api-messages';
import { authFetch } from './auth-client';
import type { Job } from './autopilot-client';

export type TodayPlan = {
  date: string;
  tasks: {
    id: string;
    title: string;
    due_at: string | null;
    overdue: boolean;
    status: string;
    priority: string;
    command_id: string;
  }[];
  reminders: {
    id: string;
    title: string;
    remind_at: string;
    overdue: boolean;
    href: string | null;
  }[];
  follow_ups: {
    kind: 'proposal' | 'opportunity';
    id: string;
    title: string;
    due_at: string | null;
  }[];
  content: { id: string; title: string; scheduled_for: string | null }[];
  emails_to_answer: {
    id: string;
    subject: string;
    sender: string;
    importance: string;
    summary: string;
  }[];
  emails_to_answer_total: number;
  approvals: { tasks: number; publications: number; ads: number };
};

export type Triage = {
  id: string;
  account_id: string;
  message_id: string;
  subject: string;
  sender: string;
  received_at: string | null;
  summary: string;
  importance: 'high' | 'normal' | 'low';
  category: string;
  needs_reply: boolean;
  suggested_action: string;
  handled: boolean;
  command_id: string | null;
};

export type Proposal = {
  id: string;
  client_id: string;
  opportunity_id: string | null;
  title: string;
  reference: string;
  amount: string;
  currency: string;
  status: 'draft' | 'sent' | 'accepted' | 'rejected' | 'expired';
  document_url: string;
  notes: string;
  sent_at: string | null;
  valid_until: string | null;
  follow_up_at: string | null;
  decided_at: string | null;
  created_at: string;
};

export type CommercialReport = {
  period_days: number;
  opportunities_created: number;
  opportunities_won: number;
  opportunities_lost: number;
  won_value: number;
  win_rate: number | null;
  open_pipeline_value: number;
  pipeline_by_stage: Record<
    string,
    { count: number; value: number; weighted: number }
  >;
  proposals_by_status: Record<string, { count: number; value: number }>;
  proposal_acceptance_rate: number | null;
  overdue_follow_ups: number;
};

export type Team = {
  id: string;
  name: string;
  description: string;
  lead_user_id: string | null;
  members: { user_id: string; email: string; full_name: string }[];
};

export type Asset = {
  id: string;
  name: string;
  media_type: string;
  metadata_payload: Record<string, unknown>;
  created_at: string;
};

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await authFetch('/api/v1' + path, {
    ...init,
    headers: init?.body ? { 'Content-Type': 'application/json' } : undefined,
  });
  if (!response.ok)
    throw await apiError(response, `O pedido falhou (${response.status}).`);
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

const send = <T>(method: string, path: string, body: unknown) =>
  call<T>(path, { method, body: JSON.stringify(body) });

export const productivity = {
  today: () => call<TodayPlan>('/productivity/today'),
  addReminder: (title: string, remind_at: string) =>
    send('POST', '/productivity/reminders', { title, remind_at }),
  closeReminder: (id: string, status: 'done' | 'dismissed') =>
    send('PATCH', `/productivity/reminders/${id}`, { status }),
  triage: (account_id: string) =>
    send<Job>('POST', '/email/triage', { account_id }),
  triaged: (needsReply?: boolean) =>
    call<Triage[]>(
      `/email/triage${needsReply === undefined ? '' : `?needs_reply=${needsReply}`}`,
    ),
  handled: (id: string) =>
    send<Triage>('POST', `/email/triage/${id}/handled`, { handled: true }),
  commandFromEmail: (id: string) =>
    send<{ command_id: string }>('POST', `/email/triage/${id}/command`, {}),
  proposals: (clientId?: string) =>
    call<Proposal[]>(
      `/crm/proposals${clientId ? `?client_id=${clientId}` : ''}`,
    ),
  createProposal: (value: Record<string, unknown>) =>
    send<Proposal>('POST', '/crm/proposals', value),
  updateProposal: (id: string, value: Record<string, unknown>) =>
    send<Proposal>('PATCH', `/crm/proposals/${id}`, value),
  report: (days = 30) =>
    call<CommercialReport>(`/crm/reports/commercial?days=${days}`),
  teams: () => call<Team[]>('/workspaces/teams'),
  createTeam: (name: string, description: string) =>
    send<{ id: string }>('POST', '/workspaces/teams', { name, description }),
  addTeamMember: (teamId: string, userId: string) =>
    send('POST', `/workspaces/teams/${teamId}/members`, { user_id: userId }),
  removeTeamMember: (teamId: string, userId: string) =>
    call(`/workspaces/teams/${teamId}/members/${userId}`, { method: 'DELETE' }),
  deleteTeam: (teamId: string) =>
    call(`/workspaces/teams/${teamId}`, { method: 'DELETE' }),
  generateImage: (contentId: string, size: string, prompt?: string) =>
    send<Job>('POST', `/autopilot/studio/content/${contentId}/images`, {
      size,
      ...(prompt ? { prompt } : {}),
    }),
  assets: (contentId: string) =>
    call<Asset[]>(`/autopilot/studio/content/${contentId}/assets`),
  mediaUrl: async (assetId: string) => {
    const response = await authFetch(`/api/v1/autopilot/media/${assetId}`);
    if (!response.ok) throw new Error('image unavailable');
    return URL.createObjectURL(await response.blob());
  },
};

export const IMPORTANCE: Record<string, string> = {
  high: 'Alta',
  normal: 'Normal',
  low: 'Baixa',
};

export const CATEGORY: Record<string, string> = {
  customer_request: 'Pedido de cliente',
  sales_lead: 'Potencial cliente',
  support: 'Suporte',
  invoice: 'Faturação',
  meeting: 'Reunião',
  newsletter: 'Newsletter',
  internal: 'Interno',
  personal: 'Pessoal',
  other: 'Outro',
};

export const PROPOSAL_STATUS: Record<Proposal['status'], string> = {
  draft: 'Rascunho',
  sent: 'Enviada',
  accepted: 'Aceite',
  rejected: 'Recusada',
  expired: 'Expirada',
};

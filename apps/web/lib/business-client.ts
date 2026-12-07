import { apiCall, apiSend, apiText, apiUpload } from './api-call';

// --- operations ----------------------------------------------------------------------------

export type Monitor = {
  id: string;
  name: string;
  kind: 'http' | 'ssl' | 'domain' | 'backup' | 'nodera';
  target: string;
  interval_minutes: number;
  warn_days: number;
  expires_on: string | null;
  enabled: boolean;
  last_status: 'up' | 'warning' | 'down' | 'unknown';
  last_detail: string;
  last_checked_at: string | null;
};

export type Incident = {
  id: string;
  monitor_id: string;
  status: 'open' | 'resolved';
  severity: string;
  title: string;
  detail: string;
  opened_at: string;
  resolved_at: string | null;
};

export type MonitorCheck = {
  id: string;
  status: string;
  latency_ms: number | null;
  detail: string;
  checked_at: string;
};

// --- finance -------------------------------------------------------------------------------

export type Invoice = {
  id: string;
  client_id: string;
  proposal_id: string | null;
  number: string;
  description: string;
  amount: string;
  tax_rate: string;
  currency: string;
  status: 'draft' | 'issued' | 'paid' | 'cancelled';
  issued_on: string | null;
  due_on: string | null;
  paid_on: string | null;
  provider: string;
  external_id: string | null;
  document_url: string;
};

export type Expense = {
  id: string;
  description: string;
  category: string;
  supplier: string;
  amount: string;
  spent_on: string;
  recurrence: 'none' | 'monthly' | 'yearly';
};

export type FinanceOverview = {
  receivable: number;
  receivable_count: number;
  overdue: number;
  overdue_count: number;
  paid_this_month: number;
  spent_this_month: number;
  monthly_fixed_costs: number;
  drafts: number;
  can_manage: boolean;
  [key: string]: unknown;
};

// --- projects ------------------------------------------------------------------------------

export type TimeEntry = {
  id: string;
  user_id: string;
  minutes: number;
  spent_on: string;
  description: string;
  billable: boolean;
};

export type ProjectReport = {
  id: string;
  period_start: string;
  period_end: string;
  content: string;
  generated_by: string;
  created_at: string;
};

export type ProjectWork = {
  summary: {
    name: string;
    status: string;
    due_on: string | null;
    hours_total: number;
    hours_week: number;
    billable_hours_week: number;
    [key: string]: unknown;
  };
  time_entries: TimeEntry[];
  reports: ProjectReport[];
};

// --- support -------------------------------------------------------------------------------

export type Ticket = {
  id: string;
  number: number;
  client_id: string | null;
  channel: string;
  requester: string;
  subject: string;
  priority: 'urgent' | 'high' | 'normal' | 'low';
  status: 'new' | 'open' | 'waiting' | 'resolved' | 'closed';
  sla_due_at: string | null;
  first_response_at: string | null;
  resolved_at: string | null;
  suggested_reply: string;
  suggested_sources: string;
  created_at: string;
};

export type TicketMessage = {
  id: string;
  direction: 'inbound' | 'outbound' | 'internal';
  author: string;
  body: string;
  delivered: boolean;
  created_at: string;
};

export type TicketStats = {
  active: number;
  new: number;
  waiting: number;
  breached: number;
};

export const business = {
  // operations
  opsOverview: () =>
    apiCall<{
      monitors: Monitor[];
      incidents: Incident[];
      can_manage: boolean;
    }>('/ops/overview'),
  createMonitor: (value: Record<string, unknown>) =>
    apiSend<Monitor>('POST', '/ops/monitors', value),
  updateMonitor: (id: string, value: Record<string, unknown>) =>
    apiSend<Monitor>('PATCH', `/ops/monitors/${id}`, value),
  deleteMonitor: (id: string) => apiSend<void>('DELETE', `/ops/monitors/${id}`),
  checkMonitor: (id: string) =>
    apiSend<Monitor>('POST', `/ops/monitors/${id}/check`),
  monitorChecks: (id: string) =>
    apiCall<MonitorCheck[]>(`/ops/monitors/${id}/checks`),
  incidents: (includeResolved = false) =>
    apiCall<Incident[]>(`/ops/incidents?include_resolved=${includeResolved}`),
  // finance
  financeOverview: () => apiCall<FinanceOverview>('/finance/overview'),
  invoices: (state?: string) =>
    apiCall<Invoice[]>('/finance/invoices' + (state ? `?state=${state}` : '')),
  createInvoice: (value: Record<string, unknown>) =>
    apiSend<Invoice>('POST', '/finance/invoices', value),
  invoiceFromProposal: (proposal_id: string, due_days = 30) =>
    apiSend<Invoice>('POST', '/finance/invoices/from-proposal', {
      proposal_id,
      due_days,
    }),
  issueInvoice: (id: string) =>
    apiSend<Invoice>('POST', `/finance/invoices/${id}/issue`),
  invoicePaid: (id: string) =>
    apiSend<Invoice>('POST', `/finance/invoices/${id}/paid`, {}),
  cancelInvoice: (id: string) =>
    apiSend<Invoice>('POST', `/finance/invoices/${id}/cancel`),
  expenses: () => apiCall<Expense[]>('/finance/expenses'),
  addExpense: (value: Record<string, unknown>) =>
    apiSend<Expense>('POST', '/finance/expenses', value),
  deleteExpense: (id: string) =>
    apiSend<void>('DELETE', `/finance/expenses/${id}`),
  // projects
  projectWork: (id: string) => apiCall<ProjectWork>(`/project-work/${id}`),
  addTime: (id: string, value: Record<string, unknown>) =>
    apiSend<TimeEntry>('POST', `/project-work/${id}/time`, value),
  deleteTime: (entryId: string) =>
    apiSend<void>('DELETE', `/project-work/time/${entryId}`),
  projectReport: (id: string) =>
    apiSend<ProjectReport>('POST', `/project-work/${id}/reports`),
  projectAiReport: (id: string) =>
    apiSend<{ job_id: string }>('POST', `/project-work/${id}/reports/ai`),
  // support
  tickets: (state = 'active') =>
    apiCall<{ tickets: Ticket[]; stats: TicketStats }>(
      `/support/tickets?state=${state}`,
    ),
  createTicket: (value: Record<string, unknown>) =>
    apiSend<Ticket>('POST', '/support/tickets', value),
  ticket: (id: string) =>
    apiCall<Ticket & { messages: TicketMessage[] }>(`/support/tickets/${id}`),
  updateTicket: (id: string, value: Record<string, unknown>) =>
    apiSend<Ticket>('PATCH', `/support/tickets/${id}`, value),
  replyTicket: (id: string, body: string, internal = false) =>
    apiSend<TicketMessage>('POST', `/support/tickets/${id}/replies`, {
      body,
      internal,
    }),
  suggestReply: (id: string) =>
    apiSend<{ job_id: string }>('POST', `/support/tickets/${id}/suggest`),
};

// --- connectors ----------------------------------------------------------------------------

export type ConnectorProvider =
  | 'whatsapp'
  | 'invoicexpress'
  | 'moloni'
  | 'vendus'
  | 'wordpress'
  | 'google_drive'
  | 'onedrive'
  | 'dropbox';

export type ConnectorAccount = {
  id: string;
  provider: ConnectorProvider;
  name: string;
  mode: 'live' | 'simulation';
  base_url: string;
  settings: Record<string, unknown>;
  status: string;
  last_error: string | null;
  last_checked_at: string | null;
  created_at: string;
};

export type ConnectorList = {
  accounts: ConnectorAccount[];
  requirements: Record<string, { credentials: string[]; settings: string[] }>;
  can_manage: boolean;
  public_api_url: string;
  /** Where Meta reaches Kiko (the local tunnel address while it runs). */
  webhook_base_url?: string;
};

export type WhatsAppActivation = {
  business_account_id: string;
  display_phone_number: string | null;
  verified_name: string | null;
  quality_rating: string | null;
  name_status: string | null;
};

export type WhatsAppMessage = {
  id: string;
  direction: 'inbound' | 'outbound';
  contact_number: string;
  contact_name: string;
  body: string;
  status: string;
  simulated: boolean;
  created_at: string;
};

export type CloudFile = {
  id: string;
  name: string;
  folder: boolean;
  size: number;
  modified: string | null;
};

export type ActionItem = { title: string; owner?: string; due?: string };

export type Meeting = {
  id: string;
  client_id: string | null;
  title: string;
  held_at: string | null;
  duration_seconds: number | null;
  language: string;
  status: 'uploaded' | 'processing' | 'completed' | 'failed';
  transcript?: string;
  summary: string;
  decisions: string[];
  action_items: ActionItem[];
  error: string | null;
  created_at: string;
};

export const connectors = {
  list: () => apiCall<ConnectorList>('/connectors'),
  create: (value: Record<string, unknown>) =>
    apiSend<ConnectorAccount>('POST', '/connectors', value),
  update: (id: string, value: Record<string, unknown>) =>
    apiSend<ConnectorAccount>('PATCH', `/connectors/${id}`, value),
  remove: (id: string) => apiSend<void>('DELETE', `/connectors/${id}`),
  whatsappThreads: (id: string) =>
    apiCall<{ number: string; last_at: string | null; messages: number }[]>(
      `/connectors/${id}/whatsapp`,
    ),
  whatsappConversation: (id: string, number: string) =>
    apiCall<WhatsAppMessage[]>(
      `/connectors/${id}/whatsapp?number=${encodeURIComponent(number)}`,
    ),
  whatsappSend: (id: string, to: string, body: string) =>
    apiSend<WhatsAppMessage>('POST', `/connectors/${id}/whatsapp/send`, {
      to,
      body,
    }),
  whatsappActivate: (id: string, pin: string, businessAccountId?: string) =>
    apiSend<WhatsAppActivation>('POST', `/connectors/${id}/whatsapp/activate`, {
      pin,
      ...(businessAccountId ? { business_account_id: businessAccountId } : {}),
    }),
  whatsappSimulate: (id: string, to: string, body: string) =>
    apiSend<{ handled: number }>(
      'POST',
      `/connectors/${id}/whatsapp/simulate-inbound`,
      { to, body },
    ),
  files: (id: string, folder?: string) =>
    apiCall<CloudFile[]>(
      `/connectors/${id}/files` +
        (folder ? `?folder=${encodeURIComponent(folder)}` : ''),
    ),
  importFile: (id: string, file: CloudFile) =>
    apiSend<Record<string, unknown>>('POST', `/connectors/${id}/files/import`, {
      file_id: file.id,
      name: file.name,
    }),
  ocr: (file: File, sensitivity = 'internal') => {
    const form = new FormData();
    form.append('file', file, file.name);
    form.append('sensitivity', sensitivity);
    return apiUpload<{ job_id: string }>('/knowledge-ocr', form);
  },
  meetings: () => apiCall<Meeting[]>('/meetings'),
  meeting: (id: string) => apiCall<Meeting>(`/meetings/${id}`),
  uploadMeeting: (audio: File, title: string, clientId?: string) => {
    const form = new FormData();
    form.append('audio', audio, audio.name);
    form.append('title', title);
    if (clientId) form.append('client_id', clientId);
    form.append('language', 'pt');
    return apiUpload<{ meeting: Meeting; job_id: string }>('/meetings', form);
  },
  meetingTasks: (id: string, indexes: number[]) =>
    apiSend<{ command_ids: string[] }>('POST', `/meetings/${id}/tasks`, {
      indexes,
    }),
  deleteMeeting: (id: string) => apiSend<void>('DELETE', `/meetings/${id}`),
  microsoftStatus: () =>
    apiCall<{ enabled: boolean; tenant: string }>(
      '/integrations/microsoft/status',
    ),
  microsoftConnect: () =>
    apiSend<{ authorization_url: string }>(
      'POST',
      '/integrations/microsoft/connect',
    ),
};

// --- ecosystem -----------------------------------------------------------------------------

export type SsoClient = {
  id: string;
  name: string;
  client_id: string;
  redirect_uris: string[];
  active: boolean;
  created_at: string;
  client_secret?: string;
};

export type PlatformEvent = {
  id: string;
  event_type: string;
  source: string;
  summary: string;
  payload: Record<string, unknown>;
  occurred_at: string;
};

export type EventRule = {
  id: string;
  name: string;
  event_type: string;
  action: 'create_command' | 'notify';
  instruction: string;
  active: boolean;
  times_triggered: number;
  last_triggered_at: string | null;
};

export type Webhook = {
  id: string;
  name: string;
  url: string;
  event_types: string[];
  active: boolean;
  signing_secret?: string;
};

export type WebhookDelivery = {
  id: string;
  event_id: string;
  status: 'pending' | 'delivered' | 'failed';
  attempts: number;
  next_attempt_at: string | null;
  response_status: number | null;
  last_error: string | null;
  created_at: string;
};

export type Widget = {
  id: string;
  name: string;
  public_key: string;
  allowed_origins: string[];
  greeting: string;
  color: string;
  active: boolean;
  messages_received: number;
  snippet: string;
};

export type Branding = {
  id: string;
  client_id: string | null;
  display_name: string;
  logo_url: string;
  primary_color: string;
  accent_color: string;
  footer: string;
};

export type AgencyReport = {
  id: string;
  client_id: string;
  title: string;
  period_start: string;
  period_end: string;
  facts: Record<string, unknown>;
  created_at: string;
};

export const ecosystem = {
  ssoClients: () =>
    apiCall<{
      clients: SsoClient[];
      discovery: Record<string, unknown>;
      can_manage: boolean;
    }>('/sso/clients'),
  createSsoClient: (name: string, redirect_uris: string[]) =>
    apiSend<SsoClient>('POST', '/sso/clients', { name, redirect_uris }),
  rotateSsoSecret: (id: string) =>
    apiSend<SsoClient>('POST', `/sso/clients/${id}/rotate`),
  setSsoClient: (id: string, active: boolean) =>
    apiSend<SsoClient>('PATCH', `/sso/clients/${id}`, { active }),
  deleteSsoClient: (id: string) =>
    apiSend<void>('DELETE', `/sso/clients/${id}`),
  consent: (clientId: string, redirectUri: string) =>
    apiCall<{ name: string; client_id: string; email: string }>(
      `/sso/consent?client_id=${encodeURIComponent(clientId)}&redirect_uri=${encodeURIComponent(redirectUri)}`,
    ),
  authorize: (value: Record<string, string | null>) =>
    apiSend<{ redirect_to: string }>('POST', '/sso/consent', value),
  events: () =>
    apiCall<{
      events: PlatformEvent[];
      rules: EventRule[];
      webhooks: Webhook[];
      catalog: Record<string, string>;
      can_manage: boolean;
    }>('/events'),
  testEvent: (event_type: string) =>
    apiSend<PlatformEvent>('POST', '/events/test', { event_type }),
  createRule: (value: Record<string, unknown>) =>
    apiSend<EventRule>('POST', '/event-rules', value),
  setRule: (id: string, active: boolean) =>
    apiSend<EventRule>('PATCH', `/event-rules/${id}`, { active }),
  deleteRule: (id: string) => apiSend<void>('DELETE', `/event-rules/${id}`),
  createWebhook: (name: string, url: string, event_types: string[]) =>
    apiSend<Webhook>('POST', '/webhooks', { name, url, event_types }),
  setWebhook: (id: string, active: boolean) =>
    apiSend<Webhook>('PATCH', `/webhooks/${id}`, { active }),
  deleteWebhook: (id: string) => apiSend<void>('DELETE', `/webhooks/${id}`),
  deliveries: (id: string) =>
    apiCall<WebhookDelivery[]>(`/webhooks/${id}/deliveries`),
  widgets: () =>
    apiCall<{ widgets: Widget[]; can_manage: boolean }>('/widgets'),
  createWidget: (value: Record<string, unknown>) =>
    apiSend<Widget>('POST', '/widgets', value),
  updateWidget: (id: string, value: Record<string, unknown>) =>
    apiSend<Widget>('PATCH', `/widgets/${id}`, value),
  deleteWidget: (id: string) => apiSend<void>('DELETE', `/widgets/${id}`),
  agency: () =>
    apiCall<{
      brandings: Branding[];
      reports: AgencyReport[];
      can_manage: boolean;
    }>('/agency'),
  saveBranding: (value: Record<string, unknown>) =>
    apiSend<Branding>('PUT', '/agency/brandings', value),
  createReport: (value: Record<string, unknown>) =>
    apiSend<AgencyReport>('POST', '/agency/reports', value),
  reportHtml: (id: string) => apiText(`/agency/reports/${id}/html`),
  deleteReport: (id: string) =>
    apiSend<void>('DELETE', `/agency/reports/${id}`),
};

export const PROVIDER_LABELS: Record<ConnectorProvider, string> = {
  whatsapp: 'WhatsApp Business',
  invoicexpress: 'InvoiceXpress',
  moloni: 'Moloni',
  vendus: 'Vendus',
  wordpress: 'WordPress / WooCommerce',
  google_drive: 'Google Drive',
  onedrive: 'OneDrive',
  dropbox: 'Dropbox',
};

export const FIELD_LABELS: Record<string, string> = {
  access_token: 'Token de acesso',
  app_secret: 'App secret',
  verify_token: 'Token de verificação do webhook',
  phone_number_id: 'ID do número de telefone',
  api_key: 'Chave API',
  account_name: 'Nome da conta',
  client_id: 'Client ID',
  client_secret: 'Client secret',
  username: 'Utilizador',
  password: 'Palavra-passe',
  company_id: 'ID da empresa',
  document_set_id: 'Série de documentos',
  product_id: 'Produto/serviço base',
  application_password: 'Palavra-passe de aplicação',
};

export const MONITOR_KINDS: Record<Monitor['kind'], string> = {
  http: 'Site (HTTP)',
  ssl: 'Certificado SSL',
  domain: 'Domínio (renovação)',
  backup: 'Pasta de backups',
  nodera: 'Nodera (estado)',
};

export const MONITOR_STATUS: Record<Monitor['last_status'], string> = {
  up: 'Operacional',
  warning: 'Aviso',
  down: 'Em baixo',
  unknown: 'Por verificar',
};

export const INVOICE_STATUS: Record<Invoice['status'], string> = {
  draft: 'Rascunho',
  issued: 'Emitida',
  paid: 'Paga',
  cancelled: 'Anulada',
};

export const TICKET_STATUS: Record<Ticket['status'], string> = {
  new: 'Novo',
  open: 'Aberto',
  waiting: 'À espera do cliente',
  resolved: 'Resolvido',
  closed: 'Fechado',
};

export const TICKET_PRIORITY: Record<Ticket['priority'], string> = {
  urgent: 'Urgente',
  high: 'Alta',
  normal: 'Normal',
  low: 'Baixa',
};

export const CHANNEL_LABELS: Record<string, string> = {
  email: 'Email',
  whatsapp: 'WhatsApp',
  embedded: 'Widget do site',
  web: 'Web',
  phone: 'Telefone',
  manual: 'Manual',
};

export const MEETING_STATUS: Record<Meeting['status'], string> = {
  uploaded: 'Na fila',
  processing: 'A transcrever',
  completed: 'Ata pronta',
  failed: 'Falhou',
};

/**
 * Portuguese (pt-PT) labels for values the API sends as identifiers: statuses, roles, risk
 * levels, priorities, triggers, knowledge categories and event kinds. Unknown values fall
 * back to a readable form of the identifier.
 */
const LABELS: Record<string, string> = {
  // Workflow, task, run and execution states
  pending: 'Pendente',
  planning: 'A planear',
  in_progress: 'Em curso',
  ready: 'Pronta',
  running: 'A decorrer',
  waiting_approval: 'À espera de aprovação',
  completed: 'Concluído',
  succeeded: 'Concluído',
  failed: 'Falhou',
  cancelled: 'Cancelado',
  blocked: 'Bloqueado',
  queued: 'Em fila',
  dispatched: 'Enviado',
  retry_scheduled: 'Nova tentativa agendada',
  delivery_unknown: 'Entrega incerta',
  skipped: 'Ignorado',
  created: 'Criado',
  proposed: 'Proposto',
  draft: 'Rascunho',
  approved: 'Aprovado',
  rejected: 'Rejeitado',
  expired: 'Expirado',
  superseded: 'Substituído',
  archived: 'Arquivado',
  active: 'Ativo',
  inactive: 'Inativo',
  paused: 'Em pausa',
  suspended: 'Suspenso',
  planned: 'Planeado',
  on_hold: 'Em espera',
  scheduled: 'Agendado',
  published: 'Publicado',
  in_review: 'Em revisão',
  idea: 'Ideia',
  open: 'Aberto',
  won: 'Ganho',
  lost: 'Perdido',
  trialing: 'Em período experimental',
  past_due: 'Pagamento em atraso',
  unread: 'Por ler',
  read: 'Lida',
  connected: 'Ligado',
  not_connected: 'Por ligar',
  disconnected: 'Desligado',
  revoked: 'Revogado',
  degraded: 'Com problemas',
  disabled: 'Desativado',
  enabled: 'Ativo',
  confirmed: 'Confirmado',
  tentative: 'Provisório',
  // Agents
  supervisor: 'Supervisor',
  marketing: 'Marketing',
  sales: 'Vendas',
  support: 'Suporte',
  development: 'Desenvolvimento',
  // Workspace roles
  owner: 'Dono',
  admin: 'Administrador',
  manager: 'Gestor',
  member: 'Membro',
  viewer: 'Leitura',
  // Risk and priority
  green: 'Verde',
  yellow: 'Amarelo',
  red: 'Vermelho',
  low: 'Baixa',
  normal: 'Normal',
  high: 'Alta',
  urgent: 'Urgente',
  // Automation triggers
  manual: 'Manual',
  schedule: 'Agendamento',
  webhook: 'Webhook',
  crm_change: 'Alteração no CRM',
  email_received: 'Email recebido',
  calendar_event: 'Evento de calendário',
  task_state: 'Estado da tarefa',
  // Knowledge
  company_profile: 'Perfil da empresa',
  approved_knowledge: 'Conhecimento aprovado',
  service: 'Serviço',
  product: 'Produto',
  policy: 'Política',
  procedure: 'Procedimento',
  brand_guideline: 'Diretriz de marca',
  general: 'Geral',
  internal: 'Interno',
  confidential: 'Confidencial',
  public: 'Público',
  restricted: 'Restrito',
  // Notification and history events
  approval_required: 'Aprovação necessária',
  approval_requested: 'Aprovação pedida',
  approval_decided: 'Aprovação decidida',
  plan_approved: 'Plano aprovado',
  plan_ready: 'Plano pronto',
  execution_failed: 'Execução falhou',
  task_failed: 'Tarefa falhou',
  commented: 'Comentário',
  comment: 'Comentário',
  // Pixart ecosystem registry
  unsupported: 'Sem contrato verificado',
  requires_setup: 'Requer configuração',
  available: 'Disponível',
  unavailable: 'Indisponível',
  healthy: 'A responder',
  unreachable: 'Sem resposta',
  error: 'Com erro',
  // Pixart product connections
  'application.status_changed': 'Estado de aplicação alterado',
  // Automation guardrails
  depth_limit: 'Limite de encadeamento atingido',
  trigger_config_not_matched: 'O evento não corresponde ao gatilho',
  conditions_not_met: 'As condições não se verificaram',
  cooldown: 'Em intervalo de espera',
  execution_budget: 'Limite de execuções atingido',
};

export function label(value: string | null | undefined): string {
  if (!value) return '';
  const known = LABELS[value] ?? LABELS[value.toLowerCase()];
  if (known) return known;
  const readable = value.replaceAll('_', ' ');
  return readable.charAt(0).toUpperCase() + readable.slice(1);
}

/** Portuguese for the local-AI status messages the API reports on agent overviews. */
export function operationalMessage(message: string | null | undefined): string {
  if (!message) return '';
  const ready = /^Local model (.+) ready$/.exec(message);
  if (ready) return `Modelo local ${ready[1]} pronto`;
  const missing = /^Local model (.+) is not installed$/.exec(message);
  if (missing) return `O modelo local ${missing[1]} não está instalado`;
  if (message === 'Local AI runtime is not reachable')
    return 'A IA local não está a responder';
  if (message === 'Sandbox provider configured')
    return 'Fornecedor de testes configurado';
  if (message === 'Agent disabled for this workspace')
    return 'Agente desativado neste workspace';
  return message;
}

// Texts the server stored in English before it switched to Portuguese.
const SERVER_TEXT: Record<string, string> = {
  'Approval required': 'Aprovação necessária',
  'Execution failed': 'Execução falhou',
  'Automation failed': 'Automatização falhou',
  'Integration requires attention': 'Integração precisa de atenção',
  'Updated project details': 'Detalhes do projeto atualizados',
  'Dependency scheduler evaluation': 'Avaliação automática das dependências',
  'Execution worker started': 'Execução iniciada pelo worker',
  'All required actions completed': 'Todas as ações necessárias concluídas',
  'Plan approved': 'Plano aprovado',
  'Command cancelled': 'Comando cancelado',
};

const SERVER_PATTERNS: [RegExp, (match: RegExpExecArray) => string][] = [
  [
    /^Kiko requests permission: (.+)$/,
    (m) => `O Kiko pede autorização: ${m[1]}`,
  ],
  [
    /^Allow (\S+) for task '(.+?)'\.([\s\S]*)$/,
    (m) =>
      `Autorizar ${m[1]} na tarefa «${m[2]}».` +
      (m[3].includes('will execute with the recorded payload')
        ? ' A ação aprovada corre com os dados e o risco registados.'
        : m[3]),
  ],
  [/^Created project (.+)$/, (m) => `Projeto criado: ${m[1]}`],
  [
    /^Added project member (.+)$/,
    (m) => `Membro adicionado ao projeto: ${m[1]}`,
  ],
  [
    /^Removed project member (.+)$/,
    (m) => `Membro removido do projeto: ${m[1]}`,
  ],
  [/^Created milestone (.+)$/, (m) => `Marco criado: ${m[1]}`],
  [/^Updated milestone (.+)$/, (m) => `Marco atualizado: ${m[1]}`],
  [/^Linked task (.+)$/, (m) => `Tarefa ligada: ${m[1]}`],
  [/^Linked command (.+)$/, (m) => `Comando ligado: ${m[1]}`],
  [/^Unlinked task (.+)$/, (m) => `Tarefa desligada: ${m[1]}`],
  [/^Unlinked command (.+)$/, (m) => `Comando desligado: ${m[1]}`],
];

/** Portuguese for server-generated texts, including records stored in English earlier. */
export function serverText(text: string | null | undefined): string {
  if (!text) return '';
  if (SERVER_TEXT[text]) return SERVER_TEXT[text];
  for (const [pattern, render] of SERVER_PATTERNS) {
    const match = pattern.exec(text);
    if (match) return render(match);
  }
  return text;
}

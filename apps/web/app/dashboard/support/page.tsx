'use client';

import { useCallback, useState } from 'react';

import { DashboardNav } from '../../../components/dashboard-nav';
import {
  Alert,
  Kpis,
  Pill,
  queuedJob,
  useAction,
  useLoad,
} from '../../../components/kiko-os/ui';
import { when } from '../../../lib/api-call';
import {
  business,
  CHANNEL_LABELS,
  type Ticket,
  TICKET_PRIORITY,
  TICKET_STATUS,
} from '../../../lib/business-client';
import { useAuthenticatedUser } from '../../../lib/use-authenticated-user';
import { useAutopilotJob } from '../../../lib/use-autopilot-job';
import { canEdit, useWorkspaceAccess } from '../../../lib/workspace-access';

const PRIORITY_TONE: Record<Ticket['priority'], string> = {
  urgent: 'bad',
  high: 'warn',
  normal: 'info',
  low: 'info',
};

function overdue(ticket: Ticket): boolean {
  return Boolean(
    ticket.sla_due_at &&
    !ticket.first_response_at &&
    ['new', 'open', 'waiting'].includes(ticket.status) &&
    new Date(ticket.sla_due_at).getTime() < Date.now(),
  );
}

export default function SupportPage() {
  const { user, loading } = useAuthenticatedUser();
  const { role } = useWorkspaceAccess();
  const [state, setState] = useState('active');
  const [selected, setSelected] = useState<string | null>(null);
  const load = useCallback(() => business.tickets(state), [state]);
  const { data, error, setError, reload } = useLoad(load, Boolean(user));
  const { busy, run } = useAction(setError);
  const [creating, setCreating] = useState(false);
  const [form, setForm] = useState({
    subject: '',
    body: '',
    requester: '',
    priority: 'normal',
    channel: 'manual',
  });

  if (loading || !user)
    return <main className="loading-page">A carregar o suporte…</main>;
  const editable = canEdit(role);

  return (
    <main>
      <DashboardNav user={user} />
      <section className="section-heading">
        <div>
          <p className="eyebrow">Suporte omnicanal</p>
          <h1>Pedidos de clientes de email, WhatsApp, site e telefone</h1>
          <p>
            O Kiko sugere respostas com base no conhecimento aprovado e vigia os
            prazos de resposta (SLA). Enviar a resposta ao cliente passa pela
            aprovação normal.
          </p>
        </div>
        {editable && (
          <button type="button" onClick={() => setCreating(!creating)}>
            {creating ? 'Fechar' : 'Novo pedido'}
          </button>
        )}
      </section>
      <Alert message={error} />
      {data && (
        <Kpis
          items={[
            ['Ativos', data.stats.active],
            ['Novos', data.stats.new],
            ['À espera do cliente', data.stats.waiting],
            ['Fora do SLA', data.stats.breached],
          ]}
        />
      )}
      {creating && (
        <form
          className="workflow-form"
          onSubmit={(event) => {
            event.preventDefault();
            void run(async () => {
              const ticket = await business.createTicket(form);
              setForm({
                subject: '',
                body: '',
                requester: '',
                priority: 'normal',
                channel: 'manual',
              });
              setCreating(false);
              setSelected(ticket.id);
              await reload();
            }, 'O pedido não foi criado.');
          }}
        >
          <div className="kos-row">
            <label>
              Assunto
              <input
                required
                minLength={3}
                value={form.subject}
                onChange={(e) => setForm({ ...form, subject: e.target.value })}
              />
            </label>
            <label>
              Cliente (email ou telefone)
              <input
                value={form.requester}
                onChange={(e) =>
                  setForm({ ...form, requester: e.target.value })
                }
              />
            </label>
            <label>
              Prioridade
              <select
                value={form.priority}
                onChange={(e) => setForm({ ...form, priority: e.target.value })}
              >
                {Object.entries(TICKET_PRIORITY).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Canal
              <select
                value={form.channel}
                onChange={(e) => setForm({ ...form, channel: e.target.value })}
              >
                <option value="manual">Manual</option>
                <option value="phone">Telefone</option>
                <option value="email">Email</option>
                <option value="web">Web</option>
              </select>
            </label>
          </div>
          <label>
            Descrição
            <textarea
              required
              rows={4}
              value={form.body}
              onChange={(e) => setForm({ ...form, body: e.target.value })}
            />
          </label>
          <button disabled={busy}>Criar pedido</button>
        </form>
      )}
      <div className="kos-split">
        <section className="workflow-panel">
          <label>
            Mostrar
            <select value={state} onChange={(e) => setState(e.target.value)}>
              <option value="active">Ativos</option>
              <option value="new">Novos</option>
              <option value="waiting">À espera do cliente</option>
              <option value="resolved">Resolvidos</option>
              <option value="closed">Fechados</option>
            </select>
          </label>
          {data?.tickets.length === 0 && (
            <p className="empty-state">Sem pedidos.</p>
          )}
          <ul className="kos-list">
            {data?.tickets.map((ticket) => (
              <li key={ticket.id}>
                <button
                  type="button"
                  className="kos-link"
                  aria-current={selected === ticket.id}
                  onClick={() => setSelected(ticket.id)}
                >
                  <div className="kos-row">
                    <strong>#{ticket.number}</strong>
                    <Pill tone={PRIORITY_TONE[ticket.priority]}>
                      {TICKET_PRIORITY[ticket.priority]}
                    </Pill>
                    {overdue(ticket) && (
                      <Pill tone="bad">SLA ultrapassado</Pill>
                    )}
                  </div>
                  <div>{ticket.subject}</div>
                  <span className="kos-muted">
                    {TICKET_STATUS[ticket.status]} ·{' '}
                    {CHANNEL_LABELS[ticket.channel] || ticket.channel} ·{' '}
                    {when(ticket.created_at)}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </section>
        {selected ? (
          <TicketDetail
            key={selected}
            id={selected}
            editable={editable}
            onChanged={reload}
          />
        ) : (
          <section className="workflow-panel">
            <p className="empty-state">
              Escolhe um pedido para ver a conversa.
            </p>
          </section>
        )}
      </div>
    </main>
  );
}

function TicketDetail({
  id,
  editable,
  onChanged,
}: {
  id: string;
  editable: boolean;
  onChanged: () => Promise<void>;
}) {
  const load = useCallback(() => business.ticket(id), [id]);
  const { data, error, setError, reload } = useLoad(load);
  const { busy, run } = useAction(setError);
  const [reply, setReply] = useState('');
  const [internal, setInternal] = useState(false);
  const refresh = useCallback(async () => {
    await Promise.all([reload(), onChanged()]);
  }, [reload, onChanged]);
  const { busy: thinking, start, job } = useAutopilotJob(() => void refresh());

  if (!data)
    return (
      <section className="workflow-panel">
        <Alert message={error} />
      </section>
    );
  return (
    <section className="workflow-panel">
      <div className="kos-row">
        <h2 style={{ flex: 1 }}>
          #{data.number} · {data.subject}
        </h2>
        {editable && (
          <select
            aria-label="Estado"
            value={data.status}
            disabled={busy}
            onChange={(e) =>
              run(async () => {
                await business.updateTicket(id, { status: e.target.value });
                await refresh();
              }, 'Não foi possível atualizar.')
            }
          >
            {Object.entries(TICKET_STATUS).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        )}
      </div>
      <p className="kos-muted">
        {data.requester || 'Sem contacto'} ·{' '}
        {CHANNEL_LABELS[data.channel] || data.channel} · SLA{' '}
        {when(data.sla_due_at)}
        {data.first_response_at
          ? ` · 1.ª resposta ${when(data.first_response_at)}`
          : ''}
      </p>
      <Alert message={error} />
      <div className="kos-thread">
        {data.messages.map((m) => (
          <div key={m.id} className={`kos-bubble kos-bubble--${m.direction}`}>
            <span className="kos-muted">
              {m.author || (m.direction === 'inbound' ? 'Cliente' : 'Pixart')} ·{' '}
              {when(m.created_at)}
              {m.direction === 'outbound' && !m.delivered
                ? ' · à espera de aprovação/envio'
                : ''}
            </span>
            <div>{m.body}</div>
          </div>
        ))}
      </div>
      {editable && (
        <>
          <div className="kos-row">
            <button
              type="button"
              className="secondary-button"
              disabled={thinking || busy}
              onClick={() =>
                run(async () => {
                  const r = await business.suggestReply(id);
                  start(queuedJob(r.job_id));
                }, 'A sugestão não arrancou.')
              }
            >
              {thinking
                ? 'O Kiko está a escrever…'
                : 'Sugerir resposta (IA local)'}
            </button>
            {job?.status === 'failed' && (
              <span className="workflow-alert">
                A sugestão falhou: {job.error}
              </span>
            )}
            {data.suggested_reply && (
              <button
                type="button"
                className="secondary-button"
                onClick={() => setReply(data.suggested_reply)}
              >
                Usar sugestão
              </button>
            )}
          </div>
          {data.suggested_reply && (
            <details open={!reply}>
              <summary>Sugestão do Kiko</summary>
              <p className="kos-pre">{data.suggested_reply}</p>
              {data.suggested_sources && (
                <p className="kos-muted">Fontes: {data.suggested_sources}</p>
              )}
            </details>
          )}
          <form
            className="workflow-form"
            onSubmit={(event) => {
              event.preventDefault();
              void run(async () => {
                await business.replyTicket(id, reply, internal);
                setReply('');
                await refresh();
              }, 'A resposta não foi registada.');
            }}
          >
            <label>
              {internal ? 'Nota interna' : 'Resposta ao cliente'}
              <textarea
                required
                rows={4}
                value={reply}
                onChange={(e) => setReply(e.target.value)}
              />
            </label>
            <div className="kos-row">
              <label className="kos-row">
                <input
                  type="checkbox"
                  checked={internal}
                  onChange={(e) => setInternal(e.target.checked)}
                />{' '}
                Nota interna (não é enviada)
              </label>
              <button disabled={busy}>
                {internal ? 'Guardar nota' : 'Responder (vai para aprovação)'}
              </button>
            </div>
          </form>
        </>
      )}
    </section>
  );
}

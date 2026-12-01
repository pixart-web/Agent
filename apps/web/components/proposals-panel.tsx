'use client';

import { useCallback, useEffect, useState } from 'react';

import { failureMessage } from '../lib/api-messages';
import {
  type CommercialReport,
  productivity,
  type Proposal,
  PROPOSAL_STATUS,
} from '../lib/productivity-client';

const euro = (value: number | string, currency = 'EUR') =>
  Number(value).toLocaleString('pt-PT', { style: 'currency', currency });

const NEXT: Record<Proposal['status'], [Proposal['status'], string][]> = {
  draft: [['sent', 'Marcar como enviada']],
  sent: [
    ['accepted', 'Aceite'],
    ['rejected', 'Recusada'],
    ['expired', 'Expirou'],
  ],
  expired: [['sent', 'Reenviar']],
  accepted: [],
  rejected: [],
};

/** Proposals and follow-ups plus the commercial activity report. */
export function ProposalsPanel({
  clients,
  editable,
}: {
  clients: { id: string; name: string }[];
  editable: boolean;
}) {
  const [items, setItems] = useState<Proposal[]>([]);
  const [report, setReport] = useState<CommercialReport | null>(null);
  const [error, setError] = useState('');
  const [form, setForm] = useState({
    client_id: '',
    title: '',
    amount: '',
    follow_up: '',
  });

  const refresh = useCallback(async () => {
    try {
      const [values, summary] = await Promise.all([
        productivity.proposals(),
        productivity.report(30),
      ]);
      setItems(values);
      setReport(summary);
    } catch (failure) {
      setError(failureMessage(failure, 'Não foi possível carregar.'));
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const names = Object.fromEntries(clients.map((c) => [c.id, c.name]));

  return (
    <section className="workflow-panel">
      <p className="eyebrow">Acompanhamento comercial</p>
      <h2>Propostas e follow-up</h2>
      {error && <p className="workflow-alert">{error}</p>}
      {report && (
        <div className="autopilot-kpis" aria-label="Últimos 30 dias">
          <article>
            <p className="eyebrow">Pipeline aberto</p>
            <strong>{euro(report.open_pipeline_value)}</strong>
          </article>
          <article>
            <p className="eyebrow">Oportunidades ganhas</p>
            <strong>
              {report.opportunities_won} · {euro(report.won_value)}
            </strong>
          </article>
          <article>
            <p className="eyebrow">Taxa de sucesso</p>
            <strong>
              {report.win_rate === null ? '—' : `${report.win_rate}%`}
            </strong>
          </article>
          <article>
            <p className="eyebrow">Propostas aceites</p>
            <strong>
              {report.proposal_acceptance_rate === null
                ? '—'
                : `${report.proposal_acceptance_rate}%`}
            </strong>
          </article>
          <article>
            <p className="eyebrow">Follow-ups em atraso</p>
            <strong>{report.overdue_follow_ups}</strong>
          </article>
        </div>
      )}
      {editable && (
        <form
          className="workflow-form autopilot-inline"
          onSubmit={async (event) => {
            event.preventDefault();
            setError('');
            try {
              await productivity.createProposal({
                client_id: form.client_id,
                title: form.title,
                amount: Number(form.amount || 0).toFixed(2),
                follow_up_at: form.follow_up
                  ? new Date(form.follow_up).toISOString()
                  : null,
              });
              setForm({
                client_id: form.client_id,
                title: '',
                amount: '',
                follow_up: '',
              });
              await refresh();
            } catch (failure) {
              setError(failureMessage(failure, 'A proposta não foi criada.'));
            }
          }}
        >
          <label>
            Cliente
            <select
              required
              value={form.client_id}
              onChange={(event) =>
                setForm({ ...form, client_id: event.target.value })
              }
            >
              <option value="">Escolher…</option>
              {clients.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Proposta
            <input
              required
              value={form.title}
              onChange={(event) =>
                setForm({ ...form, title: event.target.value })
              }
            />
          </label>
          <label>
            Valor (€)
            <input
              type="number"
              min={0}
              step="0.01"
              required
              value={form.amount}
              onChange={(event) =>
                setForm({ ...form, amount: event.target.value })
              }
            />
          </label>
          <label>
            Follow-up
            <input
              type="datetime-local"
              value={form.follow_up}
              onChange={(event) =>
                setForm({ ...form, follow_up: event.target.value })
              }
            />
          </label>
          <button>Registar proposta</button>
        </form>
      )}
      {items.length > 0 && (
        <div
          className="table-scroll"
          role="region"
          aria-label="Propostas"
          tabIndex={0}
        >
          <table className="autopilot-table">
            <thead>
              <tr>
                <th>Proposta</th>
                <th>Cliente</th>
                <th>Valor</th>
                <th>Estado</th>
                <th>Follow-up</th>
                <th>Ações</th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr key={item.id}>
                  <td>{item.title}</td>
                  <td>{names[item.client_id] || '—'}</td>
                  <td>{euro(item.amount, item.currency)}</td>
                  <td>{PROPOSAL_STATUS[item.status]}</td>
                  <td>
                    {item.follow_up_at
                      ? new Date(item.follow_up_at).toLocaleString('pt-PT')
                      : '—'}
                  </td>
                  <td>
                    {editable &&
                      NEXT[item.status].map(([target, text]) => (
                        <button
                          type="button"
                          className={
                            target === 'sent' || target === 'accepted'
                              ? ''
                              : 'secondary-button'
                          }
                          key={target}
                          onClick={async () => {
                            setError('');
                            try {
                              await productivity.updateProposal(item.id, {
                                status: target,
                              });
                              await refresh();
                            } catch (failure) {
                              setError(
                                failureMessage(
                                  failure,
                                  'Não foi possível atualizar.',
                                ),
                              );
                            }
                          }}
                        >
                          {text}
                        </button>
                      ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {items.length === 0 && (
        <p className="empty-state">Ainda não há propostas registadas.</p>
      )}
    </section>
  );
}

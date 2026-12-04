'use client';

import { useCallback, useEffect, useState } from 'react';

import { DashboardNav } from '../../../components/dashboard-nav';
import {
  Alert,
  Kpis,
  Pill,
  TabPanel,
  Table,
  Tabs,
  useAction,
  useLoad,
} from '../../../components/kiko-os/ui';
import { day, euro } from '../../../lib/api-call';
import {
  business,
  type Invoice,
  INVOICE_STATUS,
} from '../../../lib/business-client';
import { productivity, type Proposal } from '../../../lib/productivity-client';
import { useAuthenticatedUser } from '../../../lib/use-authenticated-user';
import { listCrmClients } from '../../../lib/workflow-client';
import { canEdit, useWorkspaceAccess } from '../../../lib/workspace-access';

const TABS = [
  { id: 'invoices', label: 'Faturas' },
  { id: 'expenses', label: 'Despesas' },
] as const;
type Tab = (typeof TABS)[number]['id'];

const TONE: Record<Invoice['status'], string> = {
  draft: 'info',
  issued: 'warn',
  paid: 'good',
  cancelled: 'bad',
};

const PROVIDERS: Record<string, string> = {
  manual: 'Manual (sem certificação)',
  simulation: 'Simulação',
  invoicexpress: 'InvoiceXpress',
  moloni: 'Moloni',
  vendus: 'Vendus',
};

export default function FinancePage() {
  const { user, loading } = useAuthenticatedUser();
  const { role } = useWorkspaceAccess();
  const [tab, setTab] = useState<Tab>('invoices');
  const [clients, setClients] = useState<{ id: string; name: string }[]>([]);
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const load = useCallback(async () => {
    const [overview, invoices, expenses] = await Promise.all([
      business.financeOverview(),
      business.invoices(),
      business.expenses(),
    ]);
    return { overview, invoices, expenses };
  }, []);
  const { data, error, setError, reload } = useLoad(load, Boolean(user));
  const { busy, run, confirmRun } = useAction(setError);
  const today = new Date().toISOString().slice(0, 10);
  const [invoice, setInvoice] = useState({
    client_id: '',
    description: '',
    amount: '',
    tax_rate: '23',
    due_on: '',
    provider: 'simulation',
  });
  const [expense, setExpense] = useState({
    description: '',
    category: 'geral',
    supplier: '',
    amount: '',
    spent_on: today,
    recurrence: 'none',
  });

  useEffect(() => {
    if (!user) return;
    listCrmClients()
      .then((r) =>
        setClients(
          r.clients.map((c) => ({ id: c.id, name: c.organization.name })),
        ),
      )
      .catch(() => undefined);
    productivity
      .proposals()
      .then(setProposals)
      .catch(() => undefined);
  }, [user]);

  if (loading || !user)
    return <main className="loading-page">A carregar finanças…</main>;
  const editable = canEdit(role);
  const manage = Boolean(data?.overview.can_manage);
  const names = Object.fromEntries(clients.map((c) => [c.id, c.name]));
  const invoiced = new Set(
    (data?.invoices || []).map((i) => i.proposal_id).filter(Boolean),
  );
  const accepted = proposals.filter(
    (p) => p.status === 'accepted' && !invoiced.has(p.id),
  );
  const o = data?.overview;

  return (
    <main>
      <DashboardNav user={user} />
      <section className="section-heading">
        <div>
          <p className="eyebrow">Agente Financeiro</p>
          <h1>Faturação, recebimentos e custos</h1>
          <p>
            Faturas a partir de propostas aceites, emissão certificada via
            InvoiceXpress, Moloni ou Vendus (ou simulação local), lembretes de
            pagamento e previsão de tesouraria. Emitir e anular faturas exige um
            dono ou administrador.
          </p>
        </div>
      </section>
      <Alert message={error} />
      {o && (
        <Kpis
          items={[
            ['A receber', `${euro(o.receivable)} · ${o.receivable_count}`],
            ['Em atraso', `${euro(o.overdue)} · ${o.overdue_count}`],
            ['Recebido este mês', euro(o.paid_this_month)],
            ['Gasto este mês', euro(o.spent_this_month)],
            ['Custos fixos/mês', euro(o.monthly_fixed_costs)],
            ['Rascunhos', o.drafts],
          ]}
        />
      )}
      <Tabs tabs={TABS} value={tab} onChange={setTab} label="Finanças" />
      <TabPanel id={tab}>
        {tab === 'invoices' && (
          <section className="workflow-panel">
            {editable && accepted.length > 0 && (
              <div className="autopilot-notice">
                <strong>Propostas aceites por faturar</strong>
                <div className="kos-row">
                  {accepted.map((p) => (
                    <button
                      key={p.id}
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        run(async () => {
                          await business.invoiceFromProposal(p.id);
                          await reload();
                        }, 'A fatura não foi criada.')
                      }
                    >
                      Faturar «{p.title}» ({euro(p.amount)})
                    </button>
                  ))}
                </div>
              </div>
            )}
            {editable && (
              <form
                className="workflow-form autopilot-inline"
                onSubmit={(event) => {
                  event.preventDefault();
                  void run(async () => {
                    await business.createInvoice({
                      ...invoice,
                      amount: Number(invoice.amount).toFixed(2),
                      due_on: invoice.due_on || null,
                    });
                    setInvoice({ ...invoice, description: '', amount: '' });
                    await reload();
                  }, 'A fatura não foi criada.');
                }}
              >
                <label>
                  Cliente
                  <select
                    required
                    value={invoice.client_id}
                    onChange={(e) =>
                      setInvoice({ ...invoice, client_id: e.target.value })
                    }
                  >
                    <option value="">Escolher…</option>
                    {clients.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Descrição
                  <input
                    value={invoice.description}
                    onChange={(e) =>
                      setInvoice({ ...invoice, description: e.target.value })
                    }
                  />
                </label>
                <label>
                  Valor sem IVA (€)
                  <input
                    required
                    type="number"
                    min="0.01"
                    step="0.01"
                    value={invoice.amount}
                    onChange={(e) =>
                      setInvoice({ ...invoice, amount: e.target.value })
                    }
                  />
                </label>
                <label>
                  IVA (%)
                  <input
                    type="number"
                    min={0}
                    max={100}
                    value={invoice.tax_rate}
                    onChange={(e) =>
                      setInvoice({ ...invoice, tax_rate: e.target.value })
                    }
                  />
                </label>
                <label>
                  Vencimento
                  <input
                    type="date"
                    value={invoice.due_on}
                    onChange={(e) =>
                      setInvoice({ ...invoice, due_on: e.target.value })
                    }
                  />
                </label>
                <label>
                  Emitir via
                  <select
                    value={invoice.provider}
                    onChange={(e) =>
                      setInvoice({ ...invoice, provider: e.target.value })
                    }
                  >
                    {Object.entries(PROVIDERS).map(([k, v]) => (
                      <option key={k} value={k}>
                        {v}
                      </option>
                    ))}
                  </select>
                </label>
                <button disabled={busy}>Criar rascunho</button>
              </form>
            )}
            {data?.invoices.length === 0 && (
              <p className="empty-state">Ainda não há faturas.</p>
            )}
            {data && data.invoices.length > 0 && (
              <Table
                label="Faturas"
                head={[
                  'Número',
                  'Cliente',
                  'Descrição',
                  'Valor',
                  'Estado',
                  'Vencimento',
                  'Via',
                  'Ações',
                ]}
              >
                {data.invoices.map((item) => (
                  <tr key={item.id}>
                    <td>
                      {item.document_url ? (
                        <a
                          href={item.document_url}
                          target="_blank"
                          rel="noreferrer"
                        >
                          {item.number}
                        </a>
                      ) : (
                        item.number
                      )}
                    </td>
                    <td>{names[item.client_id] || '—'}</td>
                    <td>{item.description || '—'}</td>
                    <td>
                      {euro(item.amount)}{' '}
                      <span className="kos-muted">
                        + IVA {Number(item.tax_rate)}%
                      </span>
                    </td>
                    <td>
                      <Pill tone={TONE[item.status]}>
                        {INVOICE_STATUS[item.status]}
                      </Pill>
                    </td>
                    <td>{day(item.due_on)}</td>
                    <td>{PROVIDERS[item.provider] || item.provider}</td>
                    <td>
                      {manage && (
                        <div className="kos-row">
                          {item.status === 'draft' && (
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() =>
                                confirmRun(
                                  `Emitir a fatura ${item.number} via ${PROVIDERS[item.provider]}?`,
                                  async () => {
                                    await business.issueInvoice(item.id);
                                    await reload();
                                  },
                                  'A fatura não foi emitida.',
                                )
                              }
                            >
                              Emitir
                            </button>
                          )}
                          {item.status === 'issued' && (
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() =>
                                run(async () => {
                                  await business.invoicePaid(item.id);
                                  await reload();
                                }, 'Não foi possível marcar como paga.')
                              }
                            >
                              Marcar paga
                            </button>
                          )}
                          {(item.status === 'draft' ||
                            item.status === 'issued') && (
                            <button
                              type="button"
                              className="secondary-button"
                              disabled={busy}
                              onClick={() =>
                                confirmRun(
                                  `Anular a fatura ${item.number}?`,
                                  async () => {
                                    await business.cancelInvoice(item.id);
                                    await reload();
                                  },
                                  'Não foi possível anular.',
                                )
                              }
                            >
                              Anular
                            </button>
                          )}
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </Table>
            )}
          </section>
        )}
        {tab === 'expenses' && (
          <section className="workflow-panel">
            {editable && (
              <form
                className="workflow-form autopilot-inline"
                onSubmit={(event) => {
                  event.preventDefault();
                  void run(async () => {
                    await business.addExpense({
                      ...expense,
                      amount: Number(expense.amount).toFixed(2),
                    });
                    setExpense({
                      ...expense,
                      description: '',
                      supplier: '',
                      amount: '',
                    });
                    await reload();
                  }, 'A despesa não foi registada.');
                }}
              >
                <label>
                  Descrição
                  <input
                    required
                    minLength={2}
                    value={expense.description}
                    onChange={(e) =>
                      setExpense({ ...expense, description: e.target.value })
                    }
                  />
                </label>
                <label>
                  Fornecedor
                  <input
                    value={expense.supplier}
                    onChange={(e) =>
                      setExpense({ ...expense, supplier: e.target.value })
                    }
                  />
                </label>
                <label>
                  Categoria
                  <input
                    value={expense.category}
                    onChange={(e) =>
                      setExpense({ ...expense, category: e.target.value })
                    }
                  />
                </label>
                <label>
                  Valor (€)
                  <input
                    required
                    type="number"
                    min="0.01"
                    step="0.01"
                    value={expense.amount}
                    onChange={(e) =>
                      setExpense({ ...expense, amount: e.target.value })
                    }
                  />
                </label>
                <label>
                  Data
                  <input
                    required
                    type="date"
                    value={expense.spent_on}
                    onChange={(e) =>
                      setExpense({ ...expense, spent_on: e.target.value })
                    }
                  />
                </label>
                <label>
                  Repete
                  <select
                    value={expense.recurrence}
                    onChange={(e) =>
                      setExpense({ ...expense, recurrence: e.target.value })
                    }
                  >
                    <option value="none">Não</option>
                    <option value="monthly">Mensal</option>
                    <option value="yearly">Anual</option>
                  </select>
                </label>
                <button disabled={busy}>Registar despesa</button>
              </form>
            )}
            {data?.expenses.length === 0 && (
              <p className="empty-state">Ainda não há despesas registadas.</p>
            )}
            {data && data.expenses.length > 0 && (
              <Table
                label="Despesas"
                head={[
                  'Data',
                  'Descrição',
                  'Fornecedor',
                  'Categoria',
                  'Valor',
                  'Repete',
                  '',
                ]}
              >
                {data.expenses.map((item) => (
                  <tr key={item.id}>
                    <td>{day(item.spent_on)}</td>
                    <td>{item.description}</td>
                    <td>{item.supplier || '—'}</td>
                    <td>{item.category}</td>
                    <td>{euro(item.amount)}</td>
                    <td>
                      {
                        { none: '—', monthly: 'Mensal', yearly: 'Anual' }[
                          item.recurrence
                        ]
                      }
                    </td>
                    <td>
                      {editable && (
                        <button
                          type="button"
                          className="secondary-button"
                          disabled={busy}
                          onClick={() =>
                            run(async () => {
                              await business.deleteExpense(item.id);
                              await reload();
                            }, 'Não foi possível apagar.')
                          }
                        >
                          Apagar
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </Table>
            )}
          </section>
        )}
      </TabPanel>
    </main>
  );
}

'use client';

import { useCallback, useEffect, useState } from 'react';

import { DashboardNav } from '../../../components/dashboard-nav';
import {
  Alert,
  Pill,
  SecretOnce,
  TabPanel,
  Table,
  Tabs,
  useAction,
  useLoad,
} from '../../../components/kiko-os/ui';
import { day, when } from '../../../lib/api-call';
import { ecosystem, type WebhookDelivery } from '../../../lib/business-client';
import { useAuthenticatedUser } from '../../../lib/use-authenticated-user';
import { listCrmClients } from '../../../lib/workflow-client';

const TABS = [
  { id: 'sso', label: 'Login Pixart (SSO)' },
  { id: 'events', label: 'Eventos e regras' },
  { id: 'webhooks', label: 'Webhooks' },
  { id: 'widget', label: 'Widget de suporte' },
  { id: 'agency', label: 'Relatórios de agência' },
] as const;
type Tab = (typeof TABS)[number]['id'];

const lines = (value: string) =>
  value
    .split(/[\n,]/)
    .map((v) => v.trim())
    .filter(Boolean);

export default function EcosystemPage() {
  const { user, loading } = useAuthenticatedUser();
  const [tab, setTab] = useState<Tab>('sso');
  if (loading || !user)
    return <main className="loading-page">A carregar o ecossistema…</main>;
  return (
    <main>
      <DashboardNav user={user} />
      <section className="section-heading">
        <div>
          <p className="eyebrow">Ecossistema Pixart OS</p>
          <h1>O Kiko no centro das apps da Pixart</h1>
          <p>
            Login único para as apps Pixart, eventos partilhados com regras e
            webhooks assinados, widget de suporte para sites de clientes e
            relatórios com a marca de cada cliente.
          </p>
        </div>
      </section>
      <Tabs tabs={TABS} value={tab} onChange={setTab} label="Ecossistema" />
      <TabPanel id={tab}>
        {tab === 'sso' && <Sso />}
        {tab === 'events' && <Events />}
        {tab === 'webhooks' && <Webhooks />}
        {tab === 'widget' && <Widgets />}
        {tab === 'agency' && <Agency />}
      </TabPanel>
    </main>
  );
}

function Sso() {
  const load = useCallback(() => ecosystem.ssoClients(), []);
  const { data, error, setError, reload } = useLoad(load);
  const { busy, run, confirmRun } = useAction(setError);
  const [form, setForm] = useState({ name: '', redirect_uris: '' });
  const [secret, setSecret] = useState('');
  const discovery = data?.discovery || {};
  return (
    <section className="workflow-panel">
      <p>
        As apps Pixart (Nodera, Care4Plan, Web Content Flow…) podem usar a conta
        Kiko para entrar, via OpenID Connect com PKCE. Configura a app com o
        endereço de descoberta abaixo e o client ID/secret gerado aqui.
      </p>
      <p className="kos-muted">
        Descoberta:{' '}
        <code>
          {String(discovery.issuer || '')}/.well-known/openid-configuration
        </code>
      </p>
      <Alert message={error} />
      {secret && (
        <SecretOnce
          title="Client secret"
          value={secret}
          onClose={() => setSecret('')}
        />
      )}
      {data?.can_manage && (
        <form
          className="workflow-form autopilot-inline"
          onSubmit={(event) => {
            event.preventDefault();
            void run(async () => {
              const created = await ecosystem.createSsoClient(
                form.name,
                lines(form.redirect_uris),
              );
              setSecret(created.client_secret || '');
              setForm({ name: '', redirect_uris: '' });
              await reload();
            }, 'A app não foi registada.');
          }}
        >
          <label>
            App
            <input
              required
              minLength={2}
              value={form.name}
              placeholder="Nodera"
              onChange={(e) => setForm({ ...form, name: e.target.value })}
            />
          </label>
          <label>
            Endereços de retorno (um por linha)
            <textarea
              required
              rows={2}
              value={form.redirect_uris}
              placeholder="https://nodera.pixart.pt/auth/callback"
              onChange={(e) =>
                setForm({ ...form, redirect_uris: e.target.value })
              }
            />
          </label>
          <button disabled={busy}>Registar app</button>
        </form>
      )}
      {data?.clients.length === 0 && (
        <p className="empty-state">Nenhuma app registada.</p>
      )}
      {data && data.clients.length > 0 && (
        <Table
          label="Apps SSO"
          head={['App', 'Client ID', 'Retorno', 'Estado', 'Ações']}
        >
          {data.clients.map((c) => (
            <tr key={c.id}>
              <td>{c.name}</td>
              <td>
                <code>{c.client_id}</code>
              </td>
              <td>{c.redirect_uris.join(', ')}</td>
              <td>
                <Pill tone={c.active ? 'good' : 'warn'}>
                  {c.active ? 'Ativa' : 'Suspensa'}
                </Pill>
              </td>
              <td>
                {data.can_manage && (
                  <div className="kos-row">
                    <button
                      type="button"
                      className="secondary-button"
                      disabled={busy}
                      onClick={() =>
                        confirmRun(
                          'Gerar um novo secret? O atual deixa de funcionar.',
                          async () => {
                            const r = await ecosystem.rotateSsoSecret(c.id);
                            setSecret(r.client_secret || '');
                          },
                          'Não foi possível rodar o secret.',
                        )
                      }
                    >
                      Novo secret
                    </button>
                    <button
                      type="button"
                      className="secondary-button"
                      disabled={busy}
                      onClick={() =>
                        run(async () => {
                          await ecosystem.setSsoClient(c.id, !c.active);
                          await reload();
                        }, 'Não foi possível atualizar.')
                      }
                    >
                      {c.active ? 'Suspender' : 'Ativar'}
                    </button>
                    <button
                      type="button"
                      className="secondary-button"
                      disabled={busy}
                      onClick={() =>
                        confirmRun(
                          `Remover a app «${c.name}»?`,
                          async () => {
                            await ecosystem.deleteSsoClient(c.id);
                            await reload();
                          },
                          'Não foi possível remover.',
                        )
                      }
                    >
                      Remover
                    </button>
                  </div>
                )}
              </td>
            </tr>
          ))}
        </Table>
      )}
    </section>
  );
}

function Events() {
  const load = useCallback(() => ecosystem.events(), []);
  const { data, error, setError, reload } = useLoad(load);
  const { busy, run, confirmRun } = useAction(setError);
  const [form, setForm] = useState({
    name: '',
    event_type: 'invoice.paid',
    action: 'notify',
    instruction: '',
  });
  const [test, setTest] = useState('ticket.created');
  const catalog = data?.catalog || {};
  return (
    <section className="workflow-panel">
      <p>
        Quando algo acontece no Kiko ou numa app Pixart ligada, o Kiko pode
        avisar a equipa ou criar um pedido automaticamente (que segue as
        aprovações normais). Usa <code>*</code> no fim para apanhar vários tipos
        (ex.: <code>pixart.nodera.*</code>).
      </p>
      <Alert message={error} />
      {data?.can_manage && (
        <form
          className="workflow-form autopilot-inline"
          onSubmit={(event) => {
            event.preventDefault();
            void run(async () => {
              await ecosystem.createRule(form);
              setForm({ ...form, name: '', instruction: '' });
              await reload();
            }, 'A regra não foi criada.');
          }}
        >
          <label>
            Regra
            <input
              required
              minLength={2}
              value={form.name}
              placeholder="Agradecer pagamentos"
              onChange={(e) => setForm({ ...form, name: e.target.value })}
            />
          </label>
          <label>
            Quando
            <input
              required
              list="event-catalog"
              value={form.event_type}
              onChange={(e) => setForm({ ...form, event_type: e.target.value })}
            />
            <datalist id="event-catalog">
              {Object.entries(catalog).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </datalist>
          </label>
          <label>
            Fazer
            <select
              value={form.action}
              onChange={(e) => setForm({ ...form, action: e.target.value })}
            >
              <option value="notify">Avisar a equipa</option>
              <option value="create_command">Criar pedido ao Kiko</option>
            </select>
          </label>
          {form.action === 'create_command' && (
            <label>
              Instrução
              <input
                required
                value={form.instruction}
                placeholder="Envia um email de agradecimento ao cliente"
                onChange={(e) =>
                  setForm({ ...form, instruction: e.target.value })
                }
              />
            </label>
          )}
          <button disabled={busy}>Criar regra</button>
        </form>
      )}
      {data && data.rules.length > 0 && (
        <Table
          label="Regras"
          head={['Regra', 'Quando', 'Ação', 'Disparos', 'Estado', '']}
        >
          {data.rules.map((r) => (
            <tr key={r.id}>
              <td>
                {r.name}
                {r.instruction && (
                  <div className="kos-muted">{r.instruction}</div>
                )}
              </td>
              <td>
                <code>{r.event_type}</code>
              </td>
              <td>{r.action === 'notify' ? 'Avisar' : 'Criar pedido'}</td>
              <td>
                {r.times_triggered}
                {r.last_triggered_at ? ` · ${when(r.last_triggered_at)}` : ''}
              </td>
              <td>
                <Pill tone={r.active ? 'good' : 'warn'}>
                  {r.active ? 'Ativa' : 'Pausada'}
                </Pill>
              </td>
              <td>
                {data.can_manage && (
                  <div className="kos-row">
                    <button
                      type="button"
                      className="secondary-button"
                      disabled={busy}
                      onClick={() =>
                        run(async () => {
                          await ecosystem.setRule(r.id, !r.active);
                          await reload();
                        }, 'Não foi possível atualizar.')
                      }
                    >
                      {r.active ? 'Pausar' : 'Ativar'}
                    </button>
                    <button
                      type="button"
                      className="secondary-button"
                      disabled={busy}
                      onClick={() =>
                        run(async () => {
                          await ecosystem.deleteRule(r.id);
                          await reload();
                        }, 'Não foi possível apagar.')
                      }
                    >
                      Apagar
                    </button>
                  </div>
                )}
              </td>
            </tr>
          ))}
        </Table>
      )}
      <h2>Eventos recentes</h2>
      {data?.can_manage && (
        <div className="kos-row">
          <select
            aria-label="Evento de teste"
            value={test}
            onChange={(e) => setTest(e.target.value)}
          >
            {Object.entries(catalog).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
          <button
            type="button"
            className="secondary-button"
            disabled={busy}
            onClick={() =>
              run(async () => {
                await ecosystem.testEvent(test);
                await reload();
              }, 'O evento de teste falhou.')
            }
          >
            Disparar evento de teste
          </button>
        </div>
      )}
      {data?.events.length === 0 && (
        <p className="empty-state">Ainda sem eventos.</p>
      )}
      {data && data.events.length > 0 && (
        <Table label="Eventos" head={['Quando', 'Tipo', 'Origem', 'Resumo']}>
          {data.events.map((e) => (
            <tr key={e.id}>
              <td>{when(e.occurred_at)}</td>
              <td>
                <code>{e.event_type}</code>
              </td>
              <td>{e.source}</td>
              <td>{e.summary || catalog[e.event_type] || '—'}</td>
            </tr>
          ))}
        </Table>
      )}
    </section>
  );
}

function Webhooks() {
  const load = useCallback(() => ecosystem.events(), []);
  const { data, error, setError, reload } = useLoad(load);
  const { busy, run, confirmRun } = useAction(setError);
  const [form, setForm] = useState({
    name: '',
    url: '',
    event_types: 'invoice.paid',
  });
  const [secret, setSecret] = useState('');
  const [deliveries, setDeliveries] = useState<{
    id: string;
    items: WebhookDelivery[];
  } | null>(null);
  return (
    <section className="workflow-panel">
      <p>
        Envia eventos para outras apps (HTTPS). Cada pedido leva o cabeçalho{' '}
        <code>X-Kiko-Signature</code> (HMAC-SHA256 de «timestamp.corpo» com o
        segredo). Falhas são repetidas com espera crescente.
      </p>
      <Alert message={error} />
      {secret && (
        <SecretOnce
          title="Segredo de assinatura"
          value={secret}
          onClose={() => setSecret('')}
        />
      )}
      {data?.can_manage && (
        <form
          className="workflow-form autopilot-inline"
          onSubmit={(event) => {
            event.preventDefault();
            void run(async () => {
              const created = await ecosystem.createWebhook(
                form.name,
                form.url,
                lines(form.event_types),
              );
              setSecret(created.signing_secret || '');
              setForm({ name: '', url: '', event_types: 'invoice.paid' });
              await reload();
            }, 'O webhook não foi criado.');
          }}
        >
          <label>
            Nome
            <input
              required
              minLength={2}
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
            />
          </label>
          <label>
            URL
            <input
              required
              type="url"
              value={form.url}
              placeholder="https://app.pixart.pt/hooks/kiko"
              onChange={(e) => setForm({ ...form, url: e.target.value })}
            />
          </label>
          <label>
            Eventos (separados por vírgula)
            <input
              required
              value={form.event_types}
              onChange={(e) =>
                setForm({ ...form, event_types: e.target.value })
              }
            />
          </label>
          <button disabled={busy}>Criar webhook</button>
        </form>
      )}
      {data?.webhooks.length === 0 && (
        <p className="empty-state">Sem webhooks.</p>
      )}
      {data && data.webhooks.length > 0 && (
        <Table label="Webhooks" head={['Nome', 'URL', 'Eventos', 'Estado', '']}>
          {data.webhooks.map((w) => (
            <tr key={w.id}>
              <td>{w.name}</td>
              <td>{w.url}</td>
              <td>{w.event_types.join(', ')}</td>
              <td>
                <Pill tone={w.active ? 'good' : 'warn'}>
                  {w.active ? 'Ativo' : 'Pausado'}
                </Pill>
              </td>
              <td>
                <div className="kos-row">
                  <button
                    type="button"
                    className="secondary-button"
                    onClick={() =>
                      run(
                        async () =>
                          setDeliveries({
                            id: w.id,
                            items: await ecosystem.deliveries(w.id),
                          }),
                        'Sem entregas.',
                      )
                    }
                  >
                    Entregas
                  </button>
                  {data.can_manage && (
                    <>
                      <button
                        type="button"
                        className="secondary-button"
                        disabled={busy}
                        onClick={() =>
                          run(async () => {
                            await ecosystem.setWebhook(w.id, !w.active);
                            await reload();
                          }, 'Não foi possível atualizar.')
                        }
                      >
                        {w.active ? 'Pausar' : 'Ativar'}
                      </button>
                      <button
                        type="button"
                        className="secondary-button"
                        disabled={busy}
                        onClick={() =>
                          confirmRun(
                            `Apagar o webhook «${w.name}»?`,
                            async () => {
                              await ecosystem.deleteWebhook(w.id);
                              await reload();
                            },
                            'Não foi possível apagar.',
                          )
                        }
                      >
                        Apagar
                      </button>
                    </>
                  )}
                </div>
              </td>
            </tr>
          ))}
        </Table>
      )}
      {deliveries && (
        <>
          <h3>Entregas</h3>
          {deliveries.items.length === 0 && (
            <p className="empty-state">Ainda sem entregas.</p>
          )}
          {deliveries.items.length > 0 && (
            <Table
              label="Entregas"
              head={[
                'Criada',
                'Estado',
                'Tentativas',
                'Resposta',
                'Erro',
                'Próxima',
              ]}
            >
              {deliveries.items.map((d) => (
                <tr key={d.id}>
                  <td>{when(d.created_at)}</td>
                  <td>
                    <Pill
                      tone={
                        d.status === 'delivered'
                          ? 'good'
                          : d.status === 'failed'
                            ? 'bad'
                            : 'info'
                      }
                    >
                      {
                        {
                          pending: 'Pendente',
                          delivered: 'Entregue',
                          failed: 'Falhou',
                        }[d.status]
                      }
                    </Pill>
                  </td>
                  <td>{d.attempts}</td>
                  <td>{d.response_status ?? '—'}</td>
                  <td>{d.last_error || '—'}</td>
                  <td>{when(d.next_attempt_at)}</td>
                </tr>
              ))}
            </Table>
          )}
        </>
      )}
    </section>
  );
}

function Widgets() {
  const load = useCallback(() => ecosystem.widgets(), []);
  const { data, error, setError, reload } = useLoad(load);
  const { busy, run, confirmRun } = useAction(setError);
  const [form, setForm] = useState({
    name: '',
    allowed_origins: '',
    greeting: 'Olá! Em que podemos ajudar?',
    color: '#1f6feb',
  });
  return (
    <section className="workflow-panel">
      <p>
        Um pequeno botão de contacto para o site de um cliente. As mensagens
        chegam ao Suporte como pedidos (canal «Widget do site»). Só funciona nos
        domínios autorizados.
      </p>
      <Alert message={error} />
      {data?.can_manage && (
        <form
          className="workflow-form autopilot-inline"
          onSubmit={(event) => {
            event.preventDefault();
            void run(async () => {
              await ecosystem.createWidget({
                ...form,
                allowed_origins: lines(form.allowed_origins),
              });
              setForm({ ...form, name: '', allowed_origins: '' });
              await reload();
            }, 'O widget não foi criado.');
          }}
        >
          <label>
            Nome
            <input
              required
              minLength={2}
              value={form.name}
              placeholder="Site ACME"
              onChange={(e) => setForm({ ...form, name: e.target.value })}
            />
          </label>
          <label>
            Domínios autorizados
            <input
              required
              value={form.allowed_origins}
              placeholder="https://www.acme.pt"
              onChange={(e) =>
                setForm({ ...form, allowed_origins: e.target.value })
              }
            />
          </label>
          <label>
            Saudação
            <input
              value={form.greeting}
              onChange={(e) => setForm({ ...form, greeting: e.target.value })}
            />
          </label>
          <label>
            Cor
            <input
              type="color"
              value={form.color}
              onChange={(e) => setForm({ ...form, color: e.target.value })}
            />
          </label>
          <button disabled={busy}>Criar widget</button>
        </form>
      )}
      {data?.widgets.length === 0 && (
        <p className="empty-state">Sem widgets.</p>
      )}
      <div className="kos-cards">
        {data?.widgets.map((w) => (
          <article key={w.id} className="kos-card">
            <div className="kos-row">
              <span
                style={{
                  width: 14,
                  height: 14,
                  borderRadius: 7,
                  background: w.color,
                  display: 'inline-block',
                }}
              />
              <h3 style={{ flex: 1 }}>{w.name}</h3>
              <Pill tone={w.active ? 'good' : 'warn'}>
                {w.active ? 'Ativo' : 'Pausado'}
              </Pill>
            </div>
            <p className="kos-muted">
              {w.allowed_origins.join(', ')} · {w.messages_received} mensagens
            </p>
            <label>
              Código para colar no site
              <textarea
                readOnly
                rows={3}
                value={w.snippet}
                onFocus={(e) => e.target.select()}
              />
            </label>
            {data.can_manage && (
              <div className="kos-row">
                <button
                  type="button"
                  className="secondary-button"
                  disabled={busy}
                  onClick={() =>
                    run(async () => {
                      await ecosystem.updateWidget(w.id, { active: !w.active });
                      await reload();
                    }, 'Não foi possível atualizar.')
                  }
                >
                  {w.active ? 'Pausar' : 'Ativar'}
                </button>
                <button
                  type="button"
                  className="secondary-button"
                  disabled={busy}
                  onClick={() =>
                    confirmRun(
                      `Apagar o widget «${w.name}»? O código deixa de funcionar no site.`,
                      async () => {
                        await ecosystem.deleteWidget(w.id);
                        await reload();
                      },
                      'Não foi possível apagar.',
                    )
                  }
                >
                  Apagar
                </button>
              </div>
            )}
          </article>
        ))}
      </div>
    </section>
  );
}

function Agency() {
  const load = useCallback(() => ecosystem.agency(), []);
  const { data, error, setError, reload } = useLoad(load);
  const { busy, run, confirmRun } = useAction(setError);
  const [clients, setClients] = useState<{ id: string; name: string }[]>([]);
  const firstOfMonth = new Date(
    new Date().getFullYear(),
    new Date().getMonth() - 1,
    1,
  );
  const lastOfMonth = new Date(
    new Date().getFullYear(),
    new Date().getMonth(),
    0,
  );
  const iso = (d: Date) =>
    `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  const [report, setReport] = useState({
    client_id: '',
    period_start: iso(firstOfMonth),
    period_end: iso(lastOfMonth),
    notes: '',
  });
  const [brand, setBrand] = useState({
    client_id: '',
    display_name: 'Pixart',
    logo_url: '',
    primary_color: '#111827',
    accent_color: '#2563eb',
    footer: '',
  });
  const [preview, setPreview] = useState('');

  useEffect(() => {
    listCrmClients()
      .then((r) =>
        setClients(
          r.clients.map((c) => ({ id: c.id, name: c.organization.name })),
        ),
      )
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    const existing = data?.brandings.find(
      (b) => (b.client_id || '') === brand.client_id,
    );
    if (existing)
      setBrand({
        client_id: brand.client_id,
        display_name: existing.display_name,
        logo_url: existing.logo_url,
        primary_color: existing.primary_color,
        accent_color: existing.accent_color,
        footer: existing.footer,
      });
    // Only when the selected client or the saved brandings change.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [brand.client_id, data?.brandings]);

  const names = Object.fromEntries(clients.map((c) => [c.id, c.name]));
  return (
    <section className="workflow-panel">
      <p>
        Relatórios mensais para clientes com a marca da Pixart (ou do próprio
        cliente, em white-label): horas, projetos, faturas, suporte e reuniões
        do período.
      </p>
      <Alert message={error} />
      {data?.can_manage && (
        <form
          className="workflow-form autopilot-inline"
          onSubmit={(event) => {
            event.preventDefault();
            void run(async () => {
              await ecosystem.saveBranding({
                ...brand,
                client_id: brand.client_id || null,
              });
              await reload();
            }, 'A marca não foi guardada.');
          }}
        >
          <label>
            Marca para
            <select
              value={brand.client_id}
              onChange={(e) =>
                setBrand({ ...brand, client_id: e.target.value })
              }
            >
              <option value="">Pixart (por omissão)</option>
              {clients.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Nome mostrado
            <input
              required
              value={brand.display_name}
              onChange={(e) =>
                setBrand({ ...brand, display_name: e.target.value })
              }
            />
          </label>
          <label>
            Logótipo (URL https)
            <input
              type="url"
              value={brand.logo_url}
              onChange={(e) => setBrand({ ...brand, logo_url: e.target.value })}
            />
          </label>
          <label>
            Cor principal
            <input
              type="color"
              value={brand.primary_color}
              onChange={(e) =>
                setBrand({ ...brand, primary_color: e.target.value })
              }
            />
          </label>
          <label>
            Cor de destaque
            <input
              type="color"
              value={brand.accent_color}
              onChange={(e) =>
                setBrand({ ...brand, accent_color: e.target.value })
              }
            />
          </label>
          <label>
            Rodapé
            <input
              value={brand.footer}
              onChange={(e) => setBrand({ ...brand, footer: e.target.value })}
            />
          </label>
          <button disabled={busy}>Guardar marca</button>
        </form>
      )}
      <form
        className="workflow-form autopilot-inline"
        onSubmit={(event) => {
          event.preventDefault();
          void run(async () => {
            const created = await ecosystem.createReport(report);
            setPreview(await ecosystem.reportHtml(created.id));
            await reload();
          }, 'O relatório não foi criado.');
        }}
      >
        <label>
          Cliente
          <select
            required
            value={report.client_id}
            onChange={(e) =>
              setReport({ ...report, client_id: e.target.value })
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
          De
          <input
            type="date"
            required
            value={report.period_start}
            onChange={(e) =>
              setReport({ ...report, period_start: e.target.value })
            }
          />
        </label>
        <label>
          Até
          <input
            type="date"
            required
            value={report.period_end}
            onChange={(e) =>
              setReport({ ...report, period_end: e.target.value })
            }
          />
        </label>
        <label>
          Notas para o cliente
          <input
            value={report.notes}
            onChange={(e) => setReport({ ...report, notes: e.target.value })}
          />
        </label>
        <button disabled={busy}>Gerar relatório</button>
      </form>
      {data && data.reports.length > 0 && (
        <Table
          label="Relatórios"
          head={['Relatório', 'Cliente', 'Período', 'Criado', '']}
        >
          {data.reports.map((r) => (
            <tr key={r.id}>
              <td>{r.title}</td>
              <td>{names[r.client_id] || '—'}</td>
              <td>
                {day(r.period_start)} – {day(r.period_end)}
              </td>
              <td>{when(r.created_at)}</td>
              <td>
                <div className="kos-row">
                  <button
                    type="button"
                    className="secondary-button"
                    onClick={() =>
                      run(
                        async () =>
                          setPreview(await ecosystem.reportHtml(r.id)),
                        'Não foi possível abrir.',
                      )
                    }
                  >
                    Ver
                  </button>
                  {data.can_manage && (
                    <button
                      type="button"
                      className="secondary-button"
                      disabled={busy}
                      onClick={() =>
                        run(async () => {
                          await ecosystem.deleteReport(r.id);
                          await reload();
                        }, 'Não foi possível apagar.')
                      }
                    >
                      Apagar
                    </button>
                  )}
                </div>
              </td>
            </tr>
          ))}
        </Table>
      )}
      {preview && (
        <>
          <div className="kos-row">
            <h3 style={{ flex: 1 }}>Pré-visualização</h3>
            <button
              type="button"
              onClick={() => {
                const frame = document.getElementById(
                  'agency-report',
                ) as HTMLIFrameElement | null;
                frame?.contentWindow?.print();
              }}
            >
              Imprimir / PDF
            </button>
            <button
              type="button"
              className="secondary-button"
              onClick={() => setPreview('')}
            >
              Fechar
            </button>
          </div>
          <iframe
            id="agency-report"
            title="Relatório"
            className="kos-report-frame"
            sandbox="allow-modals allow-same-origin"
            srcDoc={preview}
          />
        </>
      )}
    </section>
  );
}

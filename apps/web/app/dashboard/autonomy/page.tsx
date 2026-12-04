'use client';

import Link from 'next/link';
import { useCallback, useState } from 'react';

import { DashboardNav } from '../../../components/dashboard-nav';
import {
  Alert,
  Kpis,
  Pill,
  queuedJob,
  TabPanel,
  Tabs,
  useAction,
  useLoad,
} from '../../../components/kiko-os/ui';
import { VoiceButton } from '../../../components/kiko-os/voice-button';
import { when, day } from '../../../lib/api-call';
import {
  type Goal,
  GOAL_STATUS,
  kiko,
  type KikoOverview,
  type Policy,
  PRIORITY,
  STEP_STATUS,
  SUGGESTION_STATUS,
} from '../../../lib/autonomy-client';
import { useAuthenticatedUser } from '../../../lib/use-authenticated-user';
import { serverText } from '../../../lib/labels';
import { useAutopilotJob } from '../../../lib/use-autopilot-job';
import { canEdit, useWorkspaceAccess } from '../../../lib/workspace-access';

const TABS = [
  { id: 'suggestions', label: 'Sugestões' },
  { id: 'goals', label: 'Objetivos' },
  { id: 'trust', label: 'Confiança' },
  { id: 'memory', label: 'Memória' },
  { id: 'handoffs', label: 'Passagens entre agentes' },
  { id: 'timeline', label: 'Linha do tempo' },
] as const;
type Tab = (typeof TABS)[number]['id'];

const TONE: Record<string, string> = {
  pending: 'info',
  accepted: 'good',
  auto_executed: 'good',
  dismissed: 'warn',
  failed: 'bad',
  expired: 'warn',
};

export default function AutonomyPage() {
  const { user, loading } = useAuthenticatedUser();
  const { role } = useWorkspaceAccess();
  const [tab, setTab] = useState<Tab>('suggestions');
  const load = useCallback(() => kiko.overview(), []);
  const { data, error, setError, reload } = useLoad(load, Boolean(user));

  if (loading || !user)
    return (
      <main className="loading-page">A carregar a autonomia do Kiko…</main>
    );

  const editable = canEdit(role);
  return (
    <main>
      <DashboardNav user={user} />
      <section className="section-heading">
        <div>
          <p className="eyebrow">Kiko autónomo</p>
          <h1>O Kiko trabalha por objetivos e propõe o próximo passo</h1>
          <p>
            Sugestões proativas, objetivos com plano, confiança progressiva e
            memória das tuas preferências. Ações de risco continuam a precisar
            de aprovação humana.
          </p>
        </div>
      </section>
      {editable && <VoiceButton />}
      <Alert message={error} />
      {data && (
        <Kpis
          items={[
            ['Sugestões por decidir', data.suggestions.length],
            ['Objetivos ativos', data.goals.length],
            [
              'Passos em curso',
              data.goals
                .flatMap((g) => g.steps)
                .filter((s) => s.status === 'in_progress').length,
            ],
          ]}
        />
      )}
      <Tabs tabs={TABS} value={tab} onChange={setTab} label="Autonomia" />
      <TabPanel id={tab}>
        {data && tab === 'suggestions' && (
          <Suggestions
            overview={data}
            editable={editable}
            onChanged={reload}
            onError={setError}
          />
        )}
        {data && tab === 'goals' && (
          <Goals
            overview={data}
            editable={editable}
            onChanged={reload}
            onError={setError}
          />
        )}
        {data && tab === 'trust' && (
          <Trust overview={data} onError={setError} />
        )}
        {data && tab === 'memory' && (
          <Memory overview={data} editable={editable} onError={setError} />
        )}
        {data && tab === 'handoffs' && <Handoffs overview={data} />}
        {tab === 'timeline' && <Timeline />}
      </TabPanel>
    </main>
  );
}

type PanelProps = {
  overview: KikoOverview;
  editable: boolean;
  onChanged: () => Promise<void>;
  onError: (message: string) => void;
};

function Suggestions({ overview, editable, onChanged, onError }: PanelProps) {
  const [state, setState] = useState('pending');
  const [notes, setNotes] = useState<Record<string, string>>({});
  const load = useCallback(() => kiko.suggestions(state), [state]);
  const list = useLoad(load);
  const { busy, run } = useAction(onError);
  const refresh = async () => {
    await Promise.all([list.reload(), onChanged()]);
  };

  return (
    <section className="workflow-panel">
      <div className="kos-row">
        <label>
          Mostrar
          <select value={state} onChange={(e) => setState(e.target.value)}>
            <option value="pending">Por decidir</option>
            <option value="all">Todas</option>
            <option value="auto_executed">Feitas automaticamente</option>
            <option value="accepted">Aceites</option>
            <option value="dismissed">Recusadas</option>
          </select>
        </label>
        {editable && (
          <button
            type="button"
            className="secondary-button"
            disabled={busy}
            onClick={() =>
              run(async () => {
                const result = await kiko.scan();
                await refresh();
                onError(
                  result.new_suggestions
                    ? ''
                    : 'Análise feita: não há novas sugestões neste momento.',
                );
              }, 'A análise falhou.')
            }
          >
            Procurar oportunidades agora
          </button>
        )}
      </div>
      <Alert message={list.error} />
      {list.data?.length === 0 && (
        <p className="empty-state">
          Nada por decidir. O Kiko analisa o workspace a cada 15 minutos
          (follow-ups, emails sem resposta, faturas em atraso, incidentes…).
        </p>
      )}
      <div className="kos-cards">
        {list.data?.map((item) => (
          <article className="kos-card" key={item.id}>
            <div className="kos-row">
              <Pill tone={TONE[item.status] || 'info'}>
                {SUGGESTION_STATUS[item.status] || item.status}
              </Pill>
              <span className="kos-muted">
                {overview.kinds[item.kind] || item.kind} · prioridade{' '}
                {PRIORITY[item.priority] || item.priority}
              </span>
            </div>
            <h3>{item.title}</h3>
            <p className="kos-pre">{item.rationale}</p>
            {item.href && <Link href={item.href}>Abrir o registo</Link>}
            {item.result && typeof item.result.command_id === 'string' && (
              <Link href={`/dashboard/commands/${item.result.command_id}`}>
                Ver o pedido criado
              </Link>
            )}
            <span className="kos-muted">{when(item.created_at)}</span>
            {editable && item.status === 'pending' && (
              <>
                <input
                  aria-label="Nota (opcional)"
                  placeholder="Nota (opcional) — o Kiko aprende com ela"
                  value={notes[item.id] || ''}
                  onChange={(e) =>
                    setNotes({ ...notes, [item.id]: e.target.value })
                  }
                />
                <div className="kos-row">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() =>
                      run(async () => {
                        await kiko.decide(item.id, true, notes[item.id] || '');
                        await refresh();
                      }, 'Não foi possível aceitar.')
                    }
                  >
                    Aceitar
                  </button>
                  <button
                    type="button"
                    className="secondary-button"
                    disabled={busy}
                    onClick={() =>
                      run(async () => {
                        await kiko.decide(item.id, false, notes[item.id] || '');
                        await refresh();
                      }, 'Não foi possível recusar.')
                    }
                  >
                    Recusar
                  </button>
                </div>
              </>
            )}
          </article>
        ))}
      </div>
    </section>
  );
}

const num = (value: string | null) =>
  value === null ? '—' : Number(value).toLocaleString('pt-PT');

function progress(goal: Goal): number | null {
  if (goal.target === null || goal.current === null) return null;
  const base = Number(goal.baseline ?? 0);
  const span = Number(goal.target) - base;
  if (!span) return null;
  return Math.max(
    0,
    Math.min(100, Math.round(((Number(goal.current) - base) / span) * 100)),
  );
}

function Goals({ overview, editable, onChanged, onError }: PanelProps) {
  const load = useCallback(() => kiko.goals(), []);
  const list = useLoad(load);
  const { busy, run } = useAction(onError);
  const refresh = useCallback(async () => {
    await Promise.all([list.reload(), onChanged()]);
  }, [list, onChanged]);
  const { busy: planning, start } = useAutopilotJob(() => void refresh());
  const [form, setForm] = useState({
    title: '',
    objective: '',
    metric: '',
    unit: '',
    baseline: '',
    target: '',
    due_on: '',
  });
  const [checkIns, setCheckIns] = useState<Record<string, string>>({});

  return (
    <section className="workflow-panel">
      {editable && (
        <form
          className="workflow-form"
          onSubmit={(event) => {
            event.preventDefault();
            void run(async () => {
              const created = await kiko.createGoal({
                title: form.title,
                objective: form.objective,
                metric: form.metric,
                unit: form.unit,
                baseline: form.baseline || null,
                target: form.target || null,
                due_on: form.due_on || null,
              });
              start(queuedJob(created.job_id));
              setForm({
                title: '',
                objective: '',
                metric: '',
                unit: '',
                baseline: '',
                target: '',
                due_on: '',
              });
              await refresh();
            }, 'O objetivo não foi criado.');
          }}
        >
          <h2>Novo objetivo</h2>
          <label>
            Objetivo
            <input
              required
              minLength={3}
              value={form.title}
              placeholder="Conseguir 5 novos clientes de manutenção este trimestre"
              onChange={(e) => setForm({ ...form, title: e.target.value })}
            />
          </label>
          <label>
            Contexto para o Kiko
            <textarea
              required
              minLength={10}
              rows={3}
              value={form.objective}
              placeholder="Quem são os clientes ideais, que serviços queremos vender, restrições…"
              onChange={(e) => setForm({ ...form, objective: e.target.value })}
            />
          </label>
          <div className="kos-row">
            <label>
              Métrica
              <input
                value={form.metric}
                placeholder="clientes novos"
                onChange={(e) => setForm({ ...form, metric: e.target.value })}
              />
            </label>
            <label>
              Unidade
              <input
                value={form.unit}
                maxLength={32}
                placeholder="clientes"
                onChange={(e) => setForm({ ...form, unit: e.target.value })}
              />
            </label>
            <label>
              Ponto de partida
              <input
                type="number"
                step="any"
                value={form.baseline}
                onChange={(e) => setForm({ ...form, baseline: e.target.value })}
              />
            </label>
            <label>
              Meta
              <input
                type="number"
                step="any"
                value={form.target}
                onChange={(e) => setForm({ ...form, target: e.target.value })}
              />
            </label>
            <label>
              Prazo
              <input
                type="date"
                value={form.due_on}
                onChange={(e) => setForm({ ...form, due_on: e.target.value })}
              />
            </label>
          </div>
          <button disabled={busy || planning}>
            {planning
              ? 'O Kiko está a planear…'
              : 'Criar e pedir plano ao Kiko'}
          </button>
        </form>
      )}
      <Alert message={list.error} />
      {list.data?.length === 0 && (
        <p className="empty-state">
          Ainda não há objetivos. Define um e o Kiko propõe um plano por passos.
        </p>
      )}
      <div className="kos-cards">
        {list.data?.map((goal) => {
          const pct = progress(goal);
          return (
            <article className="kos-card" key={goal.id}>
              <div className="kos-row">
                <Pill tone={goal.status === 'active' ? 'good' : 'info'}>
                  {GOAL_STATUS[goal.status] || goal.status}
                </Pill>
                {goal.due_on && (
                  <span className="kos-muted">até {day(goal.due_on)}</span>
                )}
              </div>
              <h3>{goal.title}</h3>
              {goal.metric && (
                <p className="kos-muted">
                  {goal.metric}: {num(goal.current ?? goal.baseline)} /{' '}
                  {num(goal.target)} {goal.unit}
                </p>
              )}
              {pct !== null && (
                <div
                  className="kos-progress"
                  role="progressbar"
                  aria-valuenow={pct}
                  aria-valuemin={0}
                  aria-valuemax={100}
                >
                  <span style={{ width: `${pct}%` }} />
                </div>
              )}
              {goal.plan_summary && (
                <p className="kos-pre">{goal.plan_summary}</p>
              )}
              {goal.last_review && (
                <details>
                  <summary>
                    Última revisão ({when(goal.last_reviewed_at)})
                  </summary>
                  <p className="kos-pre">{goal.last_review}</p>
                </details>
              )}
              {goal.steps.length > 0 && (
                <ol className="kos-list">
                  {goal.steps.map((step) => (
                    <li key={step.id}>
                      <div className="kos-row">
                        <strong>{step.title}</strong>
                        <Pill
                          tone={
                            step.status === 'done'
                              ? 'good'
                              : step.status === 'failed'
                                ? 'bad'
                                : 'info'
                          }
                        >
                          {STEP_STATUS[step.status] || step.status}
                        </Pill>
                        <span className="kos-muted">
                          {overview.agents[step.agent_id] || step.agent_id}
                        </span>
                      </div>
                      {step.command_id ? (
                        <Link href={`/dashboard/commands/${step.command_id}`}>
                          Ver pedido
                        </Link>
                      ) : (
                        editable &&
                        step.status === 'planned' && (
                          <button
                            type="button"
                            className="secondary-button"
                            disabled={busy}
                            onClick={() =>
                              run(async () => {
                                await kiko.startStep(step.id);
                                await refresh();
                              }, 'O passo não arrancou.')
                            }
                          >
                            Começar este passo
                          </button>
                        )
                      )}
                    </li>
                  ))}
                </ol>
              )}
              {editable && ['active', 'planning'].includes(goal.status) && (
                <div className="kos-row">
                  {goal.metric && (
                    <>
                      <input
                        type="number"
                        step="any"
                        aria-label="Valor atual"
                        placeholder="Valor atual"
                        value={checkIns[goal.id] || ''}
                        onChange={(e) =>
                          setCheckIns({
                            ...checkIns,
                            [goal.id]: e.target.value,
                          })
                        }
                      />
                      <button
                        type="button"
                        className="secondary-button"
                        disabled={busy || !checkIns[goal.id]}
                        onClick={() =>
                          run(async () => {
                            await kiko.checkIn(goal.id, checkIns[goal.id], '');
                            setCheckIns({ ...checkIns, [goal.id]: '' });
                            await refresh();
                          }, 'O progresso não foi registado.')
                        }
                      >
                        Registar progresso
                      </button>
                    </>
                  )}
                  <button
                    type="button"
                    className="secondary-button"
                    disabled={busy || planning}
                    onClick={() =>
                      run(async () => {
                        const job = await kiko.reviewGoal(goal.id);
                        start(queuedJob(job.job_id));
                      }, 'A revisão não arrancou.')
                    }
                  >
                    Rever agora
                  </button>
                  <button
                    type="button"
                    className="secondary-button"
                    disabled={busy}
                    onClick={() =>
                      run(async () => {
                        await kiko.updateGoal(goal.id, {
                          status:
                            goal.status === 'paused' ? 'active' : 'paused',
                        });
                        await refresh();
                      }, 'Não foi possível atualizar.')
                    }
                  >
                    Pausar
                  </button>
                </div>
              )}
              {editable && goal.status === 'paused' && (
                <button
                  type="button"
                  onClick={() =>
                    run(async () => {
                      await kiko.updateGoal(goal.id, { status: 'active' });
                      await refresh();
                    }, 'Não foi possível retomar.')
                  }
                >
                  Retomar
                </button>
              )}
            </article>
          );
        })}
      </div>
    </section>
  );
}

function Trust({
  overview,
  onError,
}: {
  overview: KikoOverview;
  onError: (m: string) => void;
}) {
  const load = useCallback(() => kiko.policies(), []);
  const list = useLoad(load);
  const { busy, run } = useAction(onError);
  const byKind = Object.fromEntries(
    (list.data || []).map((p) => [p.action_kind, p]),
  );
  const kinds = [
    ...overview.auto_allowed,
    ...(list.data || [])
      .map((p) => p.action_kind)
      .filter((k) => !overview.auto_allowed.includes(k)),
  ];

  async function save(
    kind: string,
    current: Policy | undefined,
    patch: Partial<Policy>,
  ) {
    const value = {
      mode: current?.mode ?? 'ask',
      max_per_day: current?.max_per_day ?? 10,
      active_from_hour: current?.active_from_hour ?? 8,
      active_to_hour: current?.active_to_hour ?? 20,
      max_amount: current?.max_amount ?? null,
      ...patch,
    } as Omit<Policy, 'id' | 'action_kind'>;
    await run(async () => {
      await kiko.setPolicy(kind, value);
      await list.reload();
    }, 'A política não foi guardada.');
  }

  return (
    <section className="workflow-panel">
      <p>
        Cada tipo de ação começa em <strong>Perguntar</strong>. Quando aceitas
        várias sugestões do mesmo tipo, o Kiko propõe passar a{' '}
        <strong>Automático</strong> — dentro do horário e do limite diário que
        definires. Envio de emails, eventos de calendário e ações vermelhas
        pedem sempre aprovação.
      </p>
      {!overview.can_manage && (
        <p className="autopilot-notice">
          Só donos e administradores podem mudar a confiança.
        </p>
      )}
      <Alert message={list.error} />
      <fieldset
        disabled={!overview.can_manage || busy}
        className="kos-fieldset"
      >
        {list.data && (
          <table className="autopilot-table">
            <thead>
              <tr>
                <th>Tipo de ação</th>
                <th>Modo</th>
                <th>Máx./dia</th>
                <th>Horário</th>
                <th>Valor máx. (€)</th>
              </tr>
            </thead>
            <tbody>
              {kinds.map((kind) => {
                const policy = byKind[kind];
                return (
                  <tr key={kind}>
                    <td>
                      {overview.kinds[kind] ||
                        kind.replace(/^tool:/, 'Ferramenta ')}
                    </td>
                    <td>
                      <select
                        aria-label={`Modo para ${kind}`}
                        value={policy?.mode ?? 'ask'}
                        onChange={(e) =>
                          save(kind, policy, {
                            mode: e.target.value as Policy['mode'],
                          })
                        }
                      >
                        <option value="ask">Perguntar</option>
                        <option value="auto">Automático</option>
                      </select>
                    </td>
                    <td>
                      <input
                        type="number"
                        min={1}
                        max={200}
                        aria-label="Máximo por dia"
                        defaultValue={policy?.max_per_day ?? 10}
                        onBlur={(e) =>
                          Number(e.target.value) !==
                            (policy?.max_per_day ?? 10) &&
                          save(kind, policy, {
                            max_per_day: Number(e.target.value),
                          })
                        }
                      />
                    </td>
                    <td>
                      <div className="kos-row">
                        <input
                          type="number"
                          min={0}
                          max={23}
                          aria-label="Desde as"
                          defaultValue={policy?.active_from_hour ?? 8}
                          onBlur={(e) =>
                            Number(e.target.value) !==
                              (policy?.active_from_hour ?? 8) &&
                            save(kind, policy, {
                              active_from_hour: Number(e.target.value),
                            })
                          }
                        />
                        <span>–</span>
                        <input
                          type="number"
                          min={1}
                          max={24}
                          aria-label="Até às"
                          defaultValue={policy?.active_to_hour ?? 20}
                          onBlur={(e) =>
                            Number(e.target.value) !==
                              (policy?.active_to_hour ?? 20) &&
                            save(kind, policy, {
                              active_to_hour: Number(e.target.value),
                            })
                          }
                        />
                      </div>
                    </td>
                    <td>
                      <input
                        type="number"
                        min={0}
                        step="0.01"
                        aria-label="Valor máximo"
                        placeholder="sem limite"
                        defaultValue={policy?.max_amount ?? ''}
                        onBlur={(e) => {
                          const next = e.target.value || null;
                          if (next !== (policy?.max_amount ?? null))
                            void save(kind, policy, { max_amount: next });
                        }}
                      />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </fieldset>
    </section>
  );
}

function Memory({
  overview,
  editable,
  onError,
}: {
  overview: KikoOverview;
  editable: boolean;
  onError: (m: string) => void;
}) {
  const load = useCallback(() => kiko.preferences(), []);
  const list = useLoad(load);
  const { busy, run } = useAction(onError);
  const [form, setForm] = useState({
    category: 'writing_style',
    subject: '',
    content: '',
  });

  return (
    <section className="workflow-panel">
      <p>
        O que o Kiko sabe sobre como a Pixart trabalha. É usado em todos os
        agentes (rascunhos de email, propostas, respostas de suporte). Também
        aprende com as notas que deixas ao recusar sugestões ou aprovações.
      </p>
      {editable && (
        <form
          className="workflow-form autopilot-inline"
          onSubmit={(event) => {
            event.preventDefault();
            void run(async () => {
              await kiko.addPreference(
                form.category,
                form.content,
                form.subject,
              );
              setForm({ ...form, subject: '', content: '' });
              await list.reload();
            }, 'A preferência não foi guardada.');
          }}
        >
          <label>
            Tipo
            <select
              value={form.category}
              onChange={(e) => setForm({ ...form, category: e.target.value })}
            >
              {Object.entries(overview.categories).map(([key, text]) => (
                <option key={key} value={key}>
                  {text}
                </option>
              ))}
            </select>
          </label>
          <label>
            Sobre (opcional)
            <input
              value={form.subject}
              placeholder="ex.: cliente ACME"
              onChange={(e) => setForm({ ...form, subject: e.target.value })}
            />
          </label>
          <label>
            O que o Kiko deve lembrar
            <input
              required
              minLength={5}
              value={form.content}
              placeholder="Tratamos os clientes por tu e assinamos «Equipa Pixart»."
              onChange={(e) => setForm({ ...form, content: e.target.value })}
            />
          </label>
          <button disabled={busy}>Guardar</button>
        </form>
      )}
      <Alert message={list.error} />
      {list.data?.length === 0 && (
        <p className="empty-state">Ainda sem memórias guardadas.</p>
      )}
      {list.data && list.data.length > 0 && (
        <table className="autopilot-table">
          <thead>
            <tr>
              <th>Tipo</th>
              <th>Sobre</th>
              <th>Memória</th>
              <th>Origem</th>
              <th>Usos</th>
              <th>Ações</th>
            </tr>
          </thead>
          <tbody>
            {list.data.map((item) => (
              <tr key={item.id} style={{ opacity: item.active ? 1 : 0.55 }}>
                <td>{overview.categories[item.category] || item.category}</td>
                <td>{item.subject || '—'}</td>
                <td>{item.content}</td>
                <td>
                  {item.source}
                  {item.user_id ? ' · pessoal' : ''}
                </td>
                <td>{item.uses}</td>
                <td>
                  {editable && (
                    <div className="kos-row">
                      <button
                        type="button"
                        className="secondary-button"
                        disabled={busy}
                        onClick={() =>
                          run(async () => {
                            await kiko.updatePreference(item.id, {
                              active: !item.active,
                            });
                            await list.reload();
                          }, 'Não foi possível atualizar.')
                        }
                      >
                        {item.active ? 'Desativar' : 'Ativar'}
                      </button>
                      <button
                        type="button"
                        className="secondary-button"
                        disabled={busy}
                        onClick={() =>
                          run(async () => {
                            await kiko.deletePreference(item.id);
                            await list.reload();
                          }, 'Não foi possível apagar.')
                        }
                      >
                        Esquecer
                      </button>
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

function Handoffs({ overview }: { overview: KikoOverview }) {
  const load = useCallback(() => kiko.handoffs(), []);
  const list = useLoad(load);
  return (
    <section className="workflow-panel">
      <p>
        Quando um agente termina a sua parte, passa o trabalho ao seguinte — por
        exemplo, Vendas ganha uma oportunidade e Projetos prepara o arranque;
        Suporte deteta um bug e Desenvolvimento recebe o pedido.
      </p>
      <Alert message={list.error} />
      {list.data?.length === 0 && (
        <p className="empty-state">Ainda não houve passagens entre agentes.</p>
      )}
      {list.data && list.data.length > 0 && (
        <table className="autopilot-table">
          <thead>
            <tr>
              <th>Quando</th>
              <th>De → para</th>
              <th>Motivo</th>
              <th>Resumo</th>
              <th>Pedido</th>
            </tr>
          </thead>
          <tbody>
            {list.data.map((item) => (
              <tr key={item.id}>
                <td>{when(item.created_at)}</td>
                <td>
                  {overview.agents[item.source_agent] || item.source_agent} →{' '}
                  {overview.agents[item.target_agent] || item.target_agent}
                </td>
                <td>{item.trigger}</td>
                <td>{item.summary}</td>
                <td>
                  {item.command_id ? (
                    <Link href={`/dashboard/commands/${item.command_id}`}>
                      Abrir
                    </Link>
                  ) : (
                    '—'
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

const KIND_LABEL: Record<string, string> = {
  suggestion: 'Sugestão',
  auto: 'Automático',
  handoff: 'Passagem',
  approval: 'Aprovação',
  execution: 'Execução',
  event: 'Evento',
};

function Timeline() {
  const [days, setDays] = useState(7);
  const load = useCallback(() => kiko.timeline(days), [days]);
  const list = useLoad(load);
  return (
    <section className="workflow-panel">
      <div className="kos-row">
        <p style={{ flex: 1 }}>
          Tudo o que o Kiko fez ou propôs, com o porquê e o resultado (incluindo
          a verificação depois de cada execução).
        </p>
        <label>
          Período
          <select
            value={days}
            onChange={(e) => setDays(Number(e.target.value))}
          >
            <option value={1}>Hoje</option>
            <option value={7}>7 dias</option>
            <option value={30}>30 dias</option>
          </select>
        </label>
      </div>
      <Alert message={list.error} />
      {list.data?.length === 0 && (
        <p className="empty-state">Sem atividade neste período.</p>
      )}
      <ol className="kos-timeline">
        {list.data?.map((entry, index) => (
          <li key={`${entry.at}-${index}`} data-kind={entry.kind}>
            <span className="kos-muted">
              {when(entry.at)} · {KIND_LABEL[entry.kind] || entry.kind}
            </span>
            <strong>
              {entry.href ? (
                <Link href={entry.href}>{serverText(entry.title)}</Link>
              ) : (
                serverText(entry.title)
              )}
            </strong>
            {entry.why && (
              <span className="kos-pre">Porquê: {serverText(entry.why)}</span>
            )}
            {entry.outcome && <span>Resultado: {entry.outcome}</span>}
          </li>
        ))}
      </ol>
    </section>
  );
}

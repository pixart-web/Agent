'use client';

import { useCallback, useState } from 'react';

import { DashboardNav } from '../../../components/dashboard-nav';
import {
  Alert,
  Kpis,
  Pill,
  Table,
  useAction,
  useLoad,
} from '../../../components/kiko-os/ui';
import { day, when } from '../../../lib/api-call';
import {
  business,
  type Monitor,
  type MonitorCheck,
  MONITOR_KINDS,
  MONITOR_STATUS,
} from '../../../lib/business-client';
import { useAuthenticatedUser } from '../../../lib/use-authenticated-user';

const TONE: Record<Monitor['last_status'], string> = {
  up: 'good',
  warning: 'warn',
  down: 'bad',
  unknown: 'info',
};

const HINT: Record<Monitor['kind'], string> = {
  http: 'https://www.cliente.pt',
  ssl: 'cliente.pt',
  domain: 'cliente.pt',
  backup: '/Volumes/Backups/nodera',
  nodera: 'https://nodera.pixart.pt/health',
};

export default function OpsPage() {
  const { user, loading } = useAuthenticatedUser();
  const load = useCallback(() => business.opsOverview(), []);
  const { data, error, setError, reload } = useLoad(load, Boolean(user));
  const { busy, run, confirmRun } = useAction(setError);
  const [history, setHistory] = useState<{
    id: string;
    checks: MonitorCheck[];
  } | null>(null);
  const [form, setForm] = useState({
    name: '',
    kind: 'http' as Monitor['kind'],
    target: '',
    interval_minutes: 15,
    warn_days: 21,
    expires_on: '',
  });

  if (loading || !user)
    return <main className="loading-page">A carregar operações…</main>;
  const monitors = data?.monitors || [];
  const names = Object.fromEntries(monitors.map((m) => [m.id, m.name]));

  return (
    <main>
      <DashboardNav user={user} />
      <section className="section-heading">
        <div>
          <p className="eyebrow">Agente de Operações</p>
          <h1>Sites, certificados, domínios e backups sob vigilância</h1>
          <p>
            O Kiko verifica cada monitor no intervalo definido, abre um
            incidente quando algo falha e fecha-o quando volta ao normal. Os
            incidentes aparecem nas sugestões e podem gerar alertas por
            WhatsApp.
          </p>
        </div>
      </section>
      <Alert message={error} />
      <Kpis
        items={[
          ['Monitores', monitors.length],
          [
            'Operacionais',
            monitors.filter((m) => m.last_status === 'up').length,
          ],
          [
            'Com aviso',
            monitors.filter((m) => m.last_status === 'warning').length,
          ],
          ['Incidentes abertos', data?.incidents.length ?? 0],
        ]}
      />
      {data && data.incidents.length > 0 && (
        <section className="workflow-panel">
          <h2>Incidentes abertos</h2>
          <Table
            label="Incidentes"
            head={['Gravidade', 'Monitor', 'Incidente', 'Desde']}
          >
            {data.incidents.map((item) => (
              <tr key={item.id}>
                <td>
                  <Pill tone={item.severity === 'critical' ? 'bad' : 'warn'}>
                    {item.severity === 'critical' ? 'Crítico' : 'Aviso'}
                  </Pill>
                </td>
                <td>{names[item.monitor_id] || '—'}</td>
                <td>
                  <strong>{item.title}</strong>
                  <br />
                  <span className="kos-muted">{item.detail}</span>
                </td>
                <td>{when(item.opened_at)}</td>
              </tr>
            ))}
          </Table>
        </section>
      )}
      {data?.can_manage && (
        <form
          className="workflow-form autopilot-inline"
          onSubmit={(event) => {
            event.preventDefault();
            void run(async () => {
              await business.createMonitor({
                ...form,
                expires_on:
                  form.kind === 'domain' && form.expires_on
                    ? form.expires_on
                    : null,
              });
              setForm({ ...form, name: '', target: '', expires_on: '' });
              await reload();
            }, 'O monitor não foi criado.');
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
            Tipo
            <select
              value={form.kind}
              onChange={(e) =>
                setForm({ ...form, kind: e.target.value as Monitor['kind'] })
              }
            >
              {Object.entries(MONITOR_KINDS).map(([key, text]) => (
                <option key={key} value={key}>
                  {text}
                </option>
              ))}
            </select>
          </label>
          <label>
            {form.kind === 'backup' ? 'Pasta' : 'Endereço'}
            <input
              required
              value={form.target}
              placeholder={HINT[form.kind]}
              onChange={(e) => setForm({ ...form, target: e.target.value })}
            />
          </label>
          <label>
            Intervalo (min)
            <input
              type="number"
              min={5}
              max={1440}
              value={form.interval_minutes}
              onChange={(e) =>
                setForm({ ...form, interval_minutes: Number(e.target.value) })
              }
            />
          </label>
          {(form.kind === 'ssl' || form.kind === 'domain') && (
            <label>
              Avisar (dias antes)
              <input
                type="number"
                min={1}
                max={120}
                value={form.warn_days}
                onChange={(e) =>
                  setForm({ ...form, warn_days: Number(e.target.value) })
                }
              />
            </label>
          )}
          {form.kind === 'domain' && (
            <label>
              Expira em
              <input
                type="date"
                value={form.expires_on}
                onChange={(e) =>
                  setForm({ ...form, expires_on: e.target.value })
                }
              />
            </label>
          )}
          <button disabled={busy}>Adicionar monitor</button>
        </form>
      )}
      <section className="workflow-panel">
        <h2>Monitores</h2>
        {monitors.length === 0 && (
          <p className="empty-state">
            Ainda não há monitores. Começa pelos sites dos clientes e pela pasta
            de backups.
          </p>
        )}
        {monitors.length > 0 && (
          <Table
            label="Monitores"
            head={[
              'Estado',
              'Monitor',
              'Alvo',
              'Detalhe',
              'Última verificação',
              'Ações',
            ]}
          >
            {monitors.map((item) => (
              <tr key={item.id} style={{ opacity: item.enabled ? 1 : 0.55 }}>
                <td>
                  <Pill tone={TONE[item.last_status]}>
                    {MONITOR_STATUS[item.last_status]}
                  </Pill>
                </td>
                <td>
                  <strong>{item.name}</strong>
                  <br />
                  <span className="kos-muted">
                    {MONITOR_KINDS[item.kind]} · {item.interval_minutes} min
                    {item.expires_on ? ` · expira ${day(item.expires_on)}` : ''}
                  </span>
                </td>
                <td>{item.target}</td>
                <td>{item.last_detail || '—'}</td>
                <td>{when(item.last_checked_at)}</td>
                <td>
                  <div className="kos-row">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        run(async () => {
                          await business.checkMonitor(item.id);
                          await reload();
                        }, 'A verificação falhou.')
                      }
                    >
                      Verificar agora
                    </button>
                    <button
                      type="button"
                      className="secondary-button"
                      onClick={() =>
                        run(
                          async () =>
                            setHistory({
                              id: item.id,
                              checks: await business.monitorChecks(item.id),
                            }),
                          'Sem histórico.',
                        )
                      }
                    >
                      Histórico
                    </button>
                    {data?.can_manage && (
                      <>
                        <button
                          type="button"
                          className="secondary-button"
                          disabled={busy}
                          onClick={() =>
                            run(async () => {
                              await business.updateMonitor(item.id, {
                                enabled: !item.enabled,
                              });
                              await reload();
                            }, 'Não foi possível atualizar.')
                          }
                        >
                          {item.enabled ? 'Pausar' : 'Retomar'}
                        </button>
                        <button
                          type="button"
                          className="secondary-button"
                          disabled={busy}
                          onClick={() =>
                            confirmRun(
                              `Apagar o monitor «${item.name}»?`,
                              async () => {
                                await business.deleteMonitor(item.id);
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
      </section>
      {history && (
        <section className="workflow-panel">
          <div className="kos-row">
            <h2 style={{ flex: 1 }}>Histórico — {names[history.id]}</h2>
            <button
              type="button"
              className="secondary-button"
              onClick={() => setHistory(null)}
            >
              Fechar
            </button>
          </div>
          <Table
            label="Verificações"
            head={['Quando', 'Estado', 'Latência', 'Detalhe']}
          >
            {history.checks.map((check) => (
              <tr key={check.id}>
                <td>{when(check.checked_at)}</td>
                <td>
                  <Pill
                    tone={
                      TONE[check.status as Monitor['last_status']] || 'info'
                    }
                  >
                    {MONITOR_STATUS[check.status as Monitor['last_status']] ||
                      check.status}
                  </Pill>
                </td>
                <td>
                  {check.latency_ms !== null ? `${check.latency_ms} ms` : '—'}
                </td>
                <td>{check.detail}</td>
              </tr>
            ))}
          </Table>
        </section>
      )}
    </main>
  );
}

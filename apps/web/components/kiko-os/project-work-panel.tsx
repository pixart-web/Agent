'use client';

import { useCallback, useState } from 'react';

import { day } from '../../lib/api-call';
import { business } from '../../lib/business-client';
import { useAutopilotJob } from '../../lib/use-autopilot-job';
import { Alert, Kpis, queuedJob, Table, useAction, useLoad } from './ui';

/** Agente de Projetos: time tracking and weekly client reports for one project. */
export function ProjectWorkPanel({
  projectId,
  editable,
}: {
  projectId: string;
  editable: boolean;
}) {
  const load = useCallback(() => business.projectWork(projectId), [projectId]);
  const { data, error, setError, reload } = useLoad(load);
  const { busy, run } = useAction(setError);
  const { busy: writing, start, job } = useAutopilotJob(() => void reload());
  const today = new Date().toISOString().slice(0, 10);
  const [entry, setEntry] = useState({
    hours: '1',
    spent_on: today,
    description: '',
    billable: true,
  });

  return (
    <section className="workflow-panel" aria-labelledby="project-work">
      <h2 id="project-work">Horas e relatórios</h2>
      <Alert message={error} />
      {data && (
        <Kpis
          items={[
            ['Horas esta semana', data.summary.hours_week],
            ['Faturáveis esta semana', data.summary.billable_hours_week],
            ['Horas no total', data.summary.hours_total],
          ]}
        />
      )}
      {editable && (
        <form
          className="workflow-form autopilot-inline"
          onSubmit={(event) => {
            event.preventDefault();
            void run(async () => {
              await business.addTime(projectId, {
                minutes: Math.round(Number(entry.hours) * 60),
                spent_on: entry.spent_on,
                description: entry.description,
                billable: entry.billable,
              });
              setEntry({ ...entry, description: '' });
              await reload();
            }, 'As horas não foram registadas.');
          }}
        >
          <label>
            Horas
            <input
              type="number"
              min="0.1"
              max="24"
              step="0.25"
              required
              value={entry.hours}
              onChange={(e) => setEntry({ ...entry, hours: e.target.value })}
            />
          </label>
          <label>
            Dia
            <input
              type="date"
              required
              value={entry.spent_on}
              onChange={(e) => setEntry({ ...entry, spent_on: e.target.value })}
            />
          </label>
          <label>
            O que foi feito
            <input
              value={entry.description}
              onChange={(e) =>
                setEntry({ ...entry, description: e.target.value })
              }
            />
          </label>
          <label className="kos-row">
            <input
              type="checkbox"
              checked={entry.billable}
              onChange={(e) =>
                setEntry({ ...entry, billable: e.target.checked })
              }
            />{' '}
            Faturável
          </label>
          <button disabled={busy}>Registar horas</button>
        </form>
      )}
      {data && data.time_entries.length > 0 && (
        <Table
          label="Registos de horas"
          head={['Dia', 'Horas', 'Descrição', 'Faturável', '']}
        >
          {data.time_entries.slice(0, 30).map((t) => (
            <tr key={t.id}>
              <td>{day(t.spent_on)}</td>
              <td>{(t.minutes / 60).toFixed(2).replace('.', ',')}</td>
              <td>{t.description || '—'}</td>
              <td>{t.billable ? 'Sim' : 'Não'}</td>
              <td>
                {editable && (
                  <button
                    type="button"
                    className="secondary-button"
                    disabled={busy}
                    onClick={() =>
                      run(async () => {
                        await business.deleteTime(t.id);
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
      {editable && (
        <div className="kos-row">
          <button
            type="button"
            className="secondary-button"
            disabled={busy}
            onClick={() =>
              run(async () => {
                await business.projectReport(projectId);
                await reload();
              }, 'O relatório não foi criado.')
            }
          >
            Relatório da semana (modelo)
          </button>
          <button
            type="button"
            disabled={busy || writing}
            onClick={() =>
              run(async () => {
                const r = await business.projectAiReport(projectId);
                start(queuedJob(r.job_id));
              }, 'O relatório não arrancou.')
            }
          >
            {writing
              ? 'O Kiko está a escrever…'
              : 'Relatório da semana (IA local)'}
          </button>
        </div>
      )}
      {job?.status === 'failed' && (
        <p className="workflow-alert">O relatório falhou: {job.error}</p>
      )}
      {data?.reports.map((r) => (
        <details key={r.id}>
          <summary>
            Semana {day(r.period_start)} – {day(r.period_end)} ·{' '}
            {r.generated_by === 'template' ? 'modelo' : 'IA local'}
          </summary>
          <p className="kos-pre">{r.content}</p>
          <button
            type="button"
            className="secondary-button"
            onClick={() => void navigator.clipboard.writeText(r.content)}
          >
            Copiar
          </button>
        </details>
      ))}
    </section>
  );
}

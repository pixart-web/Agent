'use client';

import { useCallback, useEffect, useState } from 'react';

import { failureMessage } from '../../lib/api-messages';
import {
  autopilot,
  type Brand,
  CHANNELS,
  FORMATS,
  type Job,
  type Performance,
  type Totals,
} from '../../lib/autopilot-client';
import { useAutopilotJob } from '../../lib/use-autopilot-job';
import type { Access } from './brands-panel';

const number = (value: number) => Math.round(value).toLocaleString('pt-PT');
const percent = (value: number | null) =>
  value === null ? '—' : `${value.toLocaleString('pt-PT')}%`;
const euro = (value: number | null) =>
  value === null
    ? '—'
    : value.toLocaleString('pt-PT', { style: 'currency', currency: 'EUR' });

const KPIS: {
  key: keyof Totals;
  label: string;
  format: (v: never) => string;
}[] = [
  { key: 'reach', label: 'Alcance', format: number as never },
  { key: 'impressions', label: 'Impressões', format: number as never },
  { key: 'engagement', label: 'Interações', format: number as never },
  { key: 'clicks', label: 'Cliques', format: number as never },
  { key: 'conversions', label: 'Conversões', format: number as never },
  { key: 'spend', label: 'Investimento', format: euro as never },
  {
    key: 'engagement_rate',
    label: 'Taxa de interação',
    format: percent as never,
  },
  { key: 'ctr', label: 'CTR', format: percent as never },
  { key: 'cpc', label: 'Custo por clique', format: euro as never },
];

type Recommendation = {
  title: string;
  detail: string;
  priority: 'high' | 'medium' | 'low';
};

const PRIORITY = { high: 'Alta', medium: 'Média', low: 'Baixa' };

export function PerformancePanel({
  brand,
  access,
}: {
  brand: Brand;
  access: Access;
}) {
  const [data, setData] = useState<Performance | null>(null);
  const [error, setError] = useState('');

  const refresh = useCallback(async () => {
    try {
      setData(await autopilot.performance(brand.id));
    } catch (failure) {
      setError(failureMessage(failure, 'Não foi possível carregar.'));
    }
  }, [brand.id]);

  const recommendationJob = useAutopilotJob();
  const reportJob = useAutopilotJob();

  useEffect(() => {
    void refresh();
  }, [refresh]);

  async function start(kind: 'recommendations' | 'report') {
    setError('');
    try {
      const job =
        kind === 'recommendations'
          ? await autopilot.recommendations(brand.id)
          : await autopilot.report(brand.id);
      (kind === 'recommendations' ? recommendationJob : reportJob).start(job);
    } catch (failure) {
      setError(failureMessage(failure, 'Não foi possível pedir a análise.'));
    }
  }

  const recommendations = recommendationJob.job ?? undefined;
  const report = reportJob.job ?? undefined;
  const recs = (recommendations?.result?.recommendations ||
    []) as Recommendation[];
  const narrative = report?.result?.narrative as
    | {
        executive_summary: string;
        highlights: string[];
        concerns: string[];
        next_steps: string[];
      }
    | undefined;
  const busy = (job?: Job) =>
    job?.status === 'queued' || job?.status === 'running';

  return (
    <>
      {error && <p className="workflow-alert">{error}</p>}
      {data?.simulated && (
        <p className="autopilot-notice" role="note">
          <strong>Resultados simulados.</strong> Estes números vêm da simulação
          local e servem para testar o fluxo. Não são resultados reais.
        </p>
      )}
      <section className="workflow-panel">
        <div className="workflow-panel__heading">
          <div>
            <p className="eyebrow">
              Performance Intelligence · últimos 30 dias
            </p>
            <h2>Desempenho de {brand.name}</h2>
          </div>
          {data && (
            <p className="autopilot-meta">
              {data.published_posts} publicações · {data.failed_posts} falhadas
              · {data.active_ads} anúncios ativos
            </p>
          )}
        </div>
        <div className="autopilot-kpis">
          {KPIS.map((kpi) => (
            <article key={kpi.key}>
              <p className="eyebrow">{kpi.label}</p>
              <strong>
                {data
                  ? (kpi.format as (v: unknown) => string)(data.totals[kpi.key])
                  : '—'}
              </strong>
            </article>
          ))}
        </div>
      </section>
      <section className="workflow-panel">
        <h2>Comparação de campanhas</h2>
        {data && data.campaigns.length > 0 && (
          <div
            className="table-scroll"
            role="region"
            aria-label="Comparação de campanhas"
            tabIndex={0}
          >
            <table className="autopilot-table">
              <thead>
                <tr>
                  <th>Campanha</th>
                  <th>Tipo</th>
                  <th>Alcance</th>
                  <th>Interações</th>
                  <th>Cliques</th>
                  <th>CTR</th>
                  <th>Investimento</th>
                  <th>Custo/conversão</th>
                </tr>
              </thead>
              <tbody>
                {data?.campaigns.map((item) => (
                  <tr key={item.campaign_id}>
                    <td>{item.name}</td>
                    <td>{item.kind === 'paid' ? 'Paga' : 'Orgânica'}</td>
                    <td>{number(item.totals.reach)}</td>
                    <td>{number(item.totals.engagement)}</td>
                    <td>{number(item.totals.clicks)}</td>
                    <td>{percent(item.totals.ctr)}</td>
                    <td>{euro(item.totals.spend || null)}</td>
                    <td>{euro(item.totals.cost_per_conversion)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {data && data.campaigns.length === 0 && (
          <p className="empty-state">
            Ainda não há resultados medidos. Aparecem depois das primeiras
            publicações.
          </p>
        )}
      </section>
      <section className="workflow-panel">
        <h2>Conteúdos com melhor desempenho</h2>
        <ol className="autopilot-list">
          {data?.top_content.map((item) => (
            <li key={item.content_id}>
              <strong>{item.title}</strong> ·{' '}
              {CHANNELS[item.channel] || item.channel} ·{' '}
              {FORMATS[item.format] || item.format} ·{' '}
              {number(item.totals.reach)} de alcance ·{' '}
              {percent(item.totals.engagement_rate)} de interação
            </li>
          ))}
        </ol>
        {data && data.top_content.length === 0 && (
          <p className="empty-state">Sem dados suficientes.</p>
        )}
      </section>
      {access.edit && (
        <section className="workflow-panel">
          <div className="workflow-panel__heading">
            <div>
              <p className="eyebrow">IA local</p>
              <h2>Recomendações e relatório</h2>
            </div>
            <div className="autopilot-actions">
              <button
                type="button"
                disabled={busy(recommendations)}
                onClick={() => void start('recommendations')}
              >
                {busy(recommendations) ? 'A analisar…' : 'Pedir recomendações'}
              </button>
              <button
                type="button"
                className="secondary-button"
                disabled={busy(report)}
                onClick={() => void start('report')}
              >
                {busy(report) ? 'A escrever…' : 'Gerar relatório'}
              </button>
            </div>
          </div>
          {(recommendations?.status === 'failed' ||
            report?.status === 'failed') && (
            <p className="workflow-alert">
              A análise falhou:{' '}
              {recommendations?.error || report?.error || 'erro desconhecido'}
            </p>
          )}
          {recommendations?.status === 'completed' && (
            <>
              <p>{String(recommendations.result?.summary || '')}</p>
              <ul className="autopilot-list">
                {recs.map((item, index) => (
                  <li key={index}>
                    <strong>
                      {item.title} (prioridade {PRIORITY[item.priority]})
                    </strong>
                    <br />
                    {item.detail}
                  </li>
                ))}
              </ul>
            </>
          )}
          {narrative && (
            <article className="autopilot-report">
              <h3>Relatório</h3>
              <p>{narrative.executive_summary}</p>
              {[
                ['Destaques', narrative.highlights],
                ['Pontos de atenção', narrative.concerns],
                ['Próximos passos', narrative.next_steps],
              ].map(([title, items]) =>
                (items as string[]).length ? (
                  <div key={title as string}>
                    <h4>{title as string}</h4>
                    <ul>
                      {(items as string[]).map((item, index) => (
                        <li key={index}>{item}</li>
                      ))}
                    </ul>
                  </div>
                ) : null,
              )}
            </article>
          )}
        </section>
      )}
    </>
  );
}

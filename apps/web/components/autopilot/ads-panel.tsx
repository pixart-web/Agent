'use client';

import { useCallback, useEffect, useState } from 'react';

import { failureMessage } from '../../lib/api-messages';
import {
  AD_STATUS,
  type AdCampaign,
  autopilot,
  type Brand,
  OBJECTIVES,
} from '../../lib/autopilot-client';
import { confirmAction } from '../../lib/confirm';
import type { Access } from './brands-panel';

const money = (value: string | number, currency = 'EUR') =>
  Number(value).toLocaleString('pt-PT', { style: 'currency', currency });

export function AdsPanel({ brand, access }: { brand: Brand; access: Access }) {
  const [ads, setAds] = useState<AdCampaign[]>([]);
  const [error, setError] = useState('');
  const [budget, setBudget] = useState<{
    id: string;
    value: string;
    note: string;
  } | null>(null);
  const [form, setForm] = useState({
    name: '',
    objective: 'traffic',
    daily_budget: '10',
    total_budget: '100',
    locations: 'PT',
    age_min: 18,
    age_max: 65,
    interests: '',
    headline: '',
    primary_text: '',
    destination_url: '',
    rationale: '',
  });

  const refresh = useCallback(async () => {
    try {
      const values = await autopilot.ads();
      setAds(values.filter((item) => item.brand_id === brand.id));
    } catch (failure) {
      setError(failureMessage(failure, 'Não foi possível carregar.'));
    }
  }, [brand.id]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  async function act(ad: AdCampaign, action: string, message?: string) {
    if (message && !(await confirmAction(message))) return;
    setError('');
    try {
      await autopilot.decideAd(ad.id, action);
      await refresh();
    } catch (failure) {
      setError(failureMessage(failure, 'A decisão não foi registada.'));
    }
  }

  return (
    <>
      <p className="autopilot-notice" role="note">
        <strong>Ações com impacto financeiro precisam de aprovação.</strong> O
        Kiko e os membros preparam propostas. Só um responsável aprova, ativa,
        pausa ou altera orçamentos, e cada decisão fica na auditoria.
      </p>
      {error && <p className="workflow-alert">{error}</p>}
      {access.edit && (
        <section className="workflow-panel">
          <p className="eyebrow">Ads Manager</p>
          <h2>Nova proposta de campanha</h2>
          <form
            className="workflow-form autopilot-form"
            onSubmit={async (event) => {
              event.preventDefault();
              setError('');
              try {
                await autopilot.createAd({
                  brand_id: brand.id,
                  name: form.name,
                  objective: form.objective,
                  daily_budget: Number(form.daily_budget).toFixed(2),
                  total_budget: Number(form.total_budget || 0).toFixed(2),
                  audience: {
                    locations: form.locations
                      .split(/[\s,]+/)
                      .filter(Boolean)
                      .map((item) => item.toUpperCase()),
                    age_min: form.age_min,
                    age_max: form.age_max,
                    interests: form.interests
                      .split(',')
                      .map((item) => item.trim())
                      .filter(Boolean),
                  },
                  creatives: form.headline
                    ? [
                        {
                          headline: form.headline,
                          primary_text: form.primary_text || form.headline,
                          destination_url: form.destination_url || null,
                        },
                      ]
                    : [],
                  rationale: form.rationale,
                });
                setForm({ ...form, name: '', headline: '', primary_text: '' });
                await refresh();
              } catch (failure) {
                setError(
                  failureMessage(failure, 'Não foi possível criar a proposta.'),
                );
              }
            }}
          >
            <label>
              Nome
              <input
                required
                value={form.name}
                onChange={(event) =>
                  setForm({ ...form, name: event.target.value })
                }
              />
            </label>
            <label>
              Objetivo
              <select
                value={form.objective}
                onChange={(event) =>
                  setForm({ ...form, objective: event.target.value })
                }
              >
                {Object.entries(OBJECTIVES).map(([value, text]) => (
                  <option key={value} value={value}>
                    {text}
                  </option>
                ))}
              </select>
            </label>
            <div className="autopilot-inline">
              <label>
                Orçamento diário (€)
                <input
                  type="number"
                  min={0}
                  step="0.01"
                  required
                  value={form.daily_budget}
                  onChange={(event) =>
                    setForm({ ...form, daily_budget: event.target.value })
                  }
                />
              </label>
              <label>
                Orçamento total (€, 0 = sem limite)
                <input
                  type="number"
                  min={0}
                  step="0.01"
                  value={form.total_budget}
                  onChange={(event) =>
                    setForm({ ...form, total_budget: event.target.value })
                  }
                />
              </label>
            </div>
            <div className="autopilot-inline">
              <label>
                Países (códigos)
                <input
                  value={form.locations}
                  onChange={(event) =>
                    setForm({ ...form, locations: event.target.value })
                  }
                />
              </label>
              <label>
                Idade mínima
                <input
                  type="number"
                  min={13}
                  max={65}
                  value={form.age_min}
                  onChange={(event) =>
                    setForm({ ...form, age_min: Number(event.target.value) })
                  }
                />
              </label>
              <label>
                Idade máxima
                <input
                  type="number"
                  min={13}
                  max={65}
                  value={form.age_max}
                  onChange={(event) =>
                    setForm({ ...form, age_max: Number(event.target.value) })
                  }
                />
              </label>
            </div>
            <label>
              Interesses (separados por vírgula)
              <input
                value={form.interests}
                onChange={(event) =>
                  setForm({ ...form, interests: event.target.value })
                }
              />
            </label>
            <label>
              Título do anúncio
              <input
                maxLength={120}
                value={form.headline}
                onChange={(event) =>
                  setForm({ ...form, headline: event.target.value })
                }
              />
            </label>
            <label>
              Texto principal
              <textarea
                maxLength={2000}
                value={form.primary_text}
                onChange={(event) =>
                  setForm({ ...form, primary_text: event.target.value })
                }
              />
            </label>
            <label>
              Endereço de destino
              <input
                type="url"
                value={form.destination_url}
                onChange={(event) =>
                  setForm({ ...form, destination_url: event.target.value })
                }
              />
            </label>
            <label>
              Justificação
              <textarea
                value={form.rationale}
                onChange={(event) =>
                  setForm({ ...form, rationale: event.target.value })
                }
              />
            </label>
            <button>Guardar proposta</button>
          </form>
        </section>
      )}
      <section className="workflow-panel">
        <h2>Campanhas pagas</h2>
        <div className="autopilot-cards">
          {ads.map((ad) => (
            <article className="agent-card autopilot-card" key={ad.id}>
              <p className="eyebrow">
                {AD_STATUS[ad.status]} · {OBJECTIVES[ad.objective]}
                {ad.provider === 'simulation' && ' · simulação'}
              </p>
              <h3>{ad.name}</h3>
              <p>
                {money(ad.daily_budget, ad.currency)}/dia
                {Number(ad.total_budget) > 0 &&
                  ` · limite ${money(ad.total_budget, ad.currency)}`}{' '}
                · gasto {money(ad.spend, ad.currency)}
              </p>
              <p className="autopilot-meta">
                {(ad.audience.locations || []).join(', ')} ·{' '}
                {ad.audience.age_min}–{ad.audience.age_max} anos
                {ad.audience.interests?.length
                  ? ` · ${ad.audience.interests.join(', ')}`
                  : ''}
              </p>
              {ad.creatives[0] && (
                <blockquote>
                  <strong>{ad.creatives[0].headline}</strong>
                  <br />
                  {ad.creatives[0].primary_text}
                </blockquote>
              )}
              {ad.decision_note && (
                <p className="autopilot-meta">Nota: {ad.decision_note}</p>
              )}
              <div className="autopilot-actions">
                {access.edit &&
                  (ad.status === 'draft' || ad.status === 'rejected') && (
                    <button type="button" onClick={() => act(ad, 'submit')}>
                      Pedir aprovação
                    </button>
                  )}
                {access.manage && ad.status === 'pending_approval' && (
                  <>
                    <button
                      type="button"
                      onClick={() =>
                        act(
                          ad,
                          'approve',
                          `Aprovar "${ad.name}" com ${money(ad.daily_budget, ad.currency)}/dia? Fica criada em pausa.`,
                        )
                      }
                    >
                      Aprovar
                    </button>
                    <button
                      type="button"
                      className="secondary-button"
                      onClick={() => act(ad, 'reject')}
                    >
                      Rejeitar
                    </button>
                  </>
                )}
                {access.manage &&
                  (ad.status === 'approved' || ad.status === 'paused') && (
                    <button
                      type="button"
                      onClick={() =>
                        act(
                          ad,
                          'activate',
                          `Ativar "${ad.name}"? Começa a gastar ${money(ad.daily_budget, ad.currency)} por dia.`,
                        )
                      }
                    >
                      Ativar
                    </button>
                  )}
                {access.manage && ad.status === 'active' && (
                  <button
                    type="button"
                    className="secondary-button"
                    onClick={() => act(ad, 'pause')}
                  >
                    Pausar
                  </button>
                )}
                {access.manage &&
                  ['approved', 'active', 'paused'].includes(ad.status) &&
                  budget?.id !== ad.id && (
                    <button
                      type="button"
                      className="secondary-button"
                      onClick={() =>
                        setBudget({
                          id: ad.id,
                          value: ad.daily_budget,
                          note: '',
                        })
                      }
                    >
                      Alterar orçamento
                    </button>
                  )}
              </div>
              {budget?.id === ad.id && (
                <form
                  className="workflow-form autopilot-inline"
                  onSubmit={async (event) => {
                    event.preventDefault();
                    setError('');
                    try {
                      await autopilot.changeBudget(
                        ad.id,
                        Number(budget.value).toFixed(2),
                        budget.note,
                      );
                      setBudget(null);
                      await refresh();
                    } catch (failure) {
                      setError(
                        failureMessage(
                          failure,
                          'O orçamento não foi alterado.',
                        ),
                      );
                    }
                  }}
                >
                  <label>
                    Novo orçamento diário (€)
                    <input
                      type="number"
                      min={0}
                      step="0.01"
                      required
                      value={budget.value}
                      onChange={(event) =>
                        setBudget({ ...budget, value: event.target.value })
                      }
                    />
                  </label>
                  <label>
                    Motivo
                    <input
                      required
                      minLength={3}
                      value={budget.note}
                      onChange={(event) =>
                        setBudget({ ...budget, note: event.target.value })
                      }
                    />
                  </label>
                  <button>Confirmar orçamento</button>
                  <button
                    type="button"
                    className="secondary-button"
                    onClick={() => setBudget(null)}
                  >
                    Cancelar
                  </button>
                </form>
              )}
            </article>
          ))}
        </div>
        {ads.length === 0 && (
          <p className="empty-state">Nenhuma campanha paga para esta marca.</p>
        )}
      </section>
    </>
  );
}

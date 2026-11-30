'use client';

import { useCallback, useEffect, useState } from 'react';

import { failureMessage } from '../../lib/api-messages';
import {
  autopilot,
  type AutopilotStatus,
  type Brand,
  POST_STATUS,
  type SocialAccount,
  type SocialPost,
  type StudioContent,
} from '../../lib/autopilot-client';
import { confirmAction } from '../../lib/confirm';
import type { Access } from './brands-panel';

function localInput(date: Date) {
  const pad = (value: number) => String(value).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

export function PublisherPanel({
  brand,
  access,
  status,
}: {
  brand: Brand;
  access: Access;
  status: AutopilotStatus | null;
}) {
  const [accounts, setAccounts] = useState<SocialAccount[]>([]);
  const [posts, setPosts] = useState<SocialPost[]>([]);
  const [approved, setApproved] = useState<StudioContent[]>([]);
  const [error, setError] = useState('');
  const [account, setAccount] = useState({
    platform: 'facebook',
    display_name: '',
    external_id: '',
    provider: 'simulation',
    access_token: '',
  });
  const [schedule, setSchedule] = useState(() => ({
    content_id: '',
    accounts: [] as string[],
    when: localInput(new Date(new Date().getTime() + 60 * 60 * 1000)),
    media: '',
  }));

  const refresh = useCallback(async () => {
    try {
      const [accountValues, postValues, contentValues] = await Promise.all([
        autopilot.accounts(brand.id),
        autopilot.posts(),
        autopilot.content(brand.id, 'approved'),
      ]);
      setAccounts(accountValues);
      const ids = new Set(accountValues.map((item) => item.id));
      setPosts(postValues.filter((item) => ids.has(item.social_account_id)));
      setApproved(contentValues);
    } catch (failure) {
      setError(failureMessage(failure, 'Não foi possível carregar.'));
    }
  }, [brand.id]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  async function run(task: () => Promise<unknown>, fallback: string) {
    setError('');
    try {
      await task();
      await refresh();
    } catch (failure) {
      setError(failureMessage(failure, fallback));
    }
  }

  const pending = posts.filter((item) => item.status === 'pending_approval');
  const connected = accounts.filter((item) => item.status === 'connected');

  return (
    <>
      {error && <p className="workflow-alert">{error}</p>}
      <section className="workflow-panel">
        <p className="eyebrow">Social Publisher</p>
        <h2>Contas de {brand.name}</h2>
        <ul className="autopilot-list">
          {accounts.map((item) => (
            <li key={item.id}>
              <strong>{item.display_name}</strong> ·{' '}
              {item.platform === 'facebook' ? 'Página Facebook' : 'Instagram'} ·{' '}
              {item.provider === 'simulation'
                ? 'simulação local'
                : 'Meta (real)'}{' '}
              · {item.status === 'connected' ? 'ligada' : item.status}
              {item.last_error && ` · ${item.last_error}`}
              {access.manage && item.status === 'connected' && (
                <button
                  type="button"
                  className="secondary-button"
                  onClick={async () => {
                    if (
                      await confirmAction(
                        `Desligar ${item.display_name}? As publicações por publicar são canceladas.`,
                      )
                    )
                      await run(
                        () => autopilot.disconnect(item.id),
                        'Não foi possível desligar.',
                      );
                  }}
                >
                  Desligar
                </button>
              )}
            </li>
          ))}
        </ul>
        {accounts.length === 0 && (
          <p className="empty-state">Nenhuma conta ligada a esta marca.</p>
        )}
        {access.manage && (
          <form
            className="workflow-form autopilot-inline"
            onSubmit={async (event) => {
              event.preventDefault();
              await run(
                () =>
                  autopilot.connect({
                    brand_id: brand.id,
                    platform: account.platform,
                    display_name: account.display_name,
                    external_id: account.external_id,
                    provider: account.provider,
                    access_token:
                      account.provider === 'meta'
                        ? account.access_token
                        : undefined,
                  }),
                'Não foi possível ligar a conta.',
              );
              setAccount({
                ...account,
                display_name: '',
                external_id: '',
                access_token: '',
              });
            }}
          >
            <label>
              Rede
              <select
                value={account.platform}
                onChange={(event) =>
                  setAccount({ ...account, platform: event.target.value })
                }
              >
                <option value="facebook">Página de Facebook</option>
                <option value="instagram">Instagram profissional</option>
              </select>
            </label>
            <label>
              Nome
              <input
                required
                value={account.display_name}
                onChange={(event) =>
                  setAccount({ ...account, display_name: event.target.value })
                }
              />
            </label>
            <label>
              ID da página ou conta
              <input
                required
                pattern="[A-Za-z0-9_.\-]+"
                value={account.external_id}
                onChange={(event) =>
                  setAccount({ ...account, external_id: event.target.value })
                }
              />
            </label>
            <label>
              Ligação
              <select
                value={account.provider}
                onChange={(event) =>
                  setAccount({ ...account, provider: event.target.value })
                }
              >
                <option value="simulation">Simulação local</option>
                {status?.meta_integration_enabled && (
                  <option value="meta">Meta (real)</option>
                )}
              </select>
            </label>
            {account.provider === 'meta' && (
              <label>
                Token de acesso da página
                <input
                  required
                  type="password"
                  autoComplete="off"
                  value={account.access_token}
                  onChange={(event) =>
                    setAccount({ ...account, access_token: event.target.value })
                  }
                />
              </label>
            )}
            <button>Ligar conta</button>
          </form>
        )}
      </section>
      {access.edit && (
        <section className="workflow-panel">
          <h2>Agendar uma publicação</h2>
          <p>
            Só conteúdos aprovados podem ser agendados. Cada publicação fica à
            espera da aprovação de um responsável e só sai à hora marcada.
          </p>
          <form
            className="workflow-form autopilot-form"
            onSubmit={async (event) => {
              event.preventDefault();
              await run(
                () =>
                  autopilot.schedule({
                    content_id: schedule.content_id,
                    social_account_ids: schedule.accounts,
                    scheduled_for: new Date(schedule.when).toISOString(),
                    media_urls: schedule.media
                      .split(/\s+/)
                      .map((item) => item.trim())
                      .filter(Boolean),
                  }),
                'Não foi possível agendar.',
              );
            }}
          >
            <label>
              Conteúdo aprovado
              <select
                required
                value={schedule.content_id}
                onChange={(event) =>
                  setSchedule({ ...schedule, content_id: event.target.value })
                }
              >
                <option value="">Escolher…</option>
                {approved.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.title}
                  </option>
                ))}
              </select>
            </label>
            <fieldset className="autopilot-choices">
              <legend>Contas</legend>
              {connected.map((item) => (
                <label key={item.id}>
                  <input
                    type="checkbox"
                    checked={schedule.accounts.includes(item.id)}
                    onChange={() =>
                      setSchedule({
                        ...schedule,
                        accounts: schedule.accounts.includes(item.id)
                          ? schedule.accounts.filter((id) => id !== item.id)
                          : [...schedule.accounts, item.id],
                      })
                    }
                  />
                  {item.display_name}
                </label>
              ))}
            </fieldset>
            <label>
              Data e hora
              <input
                type="datetime-local"
                required
                value={schedule.when}
                onChange={(event) =>
                  setSchedule({ ...schedule, when: event.target.value })
                }
              />
            </label>
            <label>
              Imagens ou vídeos (endereços https, obrigatório no Instagram)
              <input
                value={schedule.media}
                placeholder="https://…/imagem.jpg"
                onChange={(event) =>
                  setSchedule({ ...schedule, media: event.target.value })
                }
              />
            </label>
            <button
              disabled={!schedule.content_id || schedule.accounts.length === 0}
            >
              Pedir publicação
            </button>
          </form>
          {approved.length === 0 && (
            <p className="autopilot-meta">
              Não há conteúdos aprovados desta marca. Aprove-os no Estúdio.
            </p>
          )}
        </section>
      )}
      <section className="workflow-panel">
        <div className="workflow-panel__heading">
          <div>
            <p className="eyebrow">Fila e histórico</p>
            <h2>Publicações</h2>
          </div>
          {access.manage && pending.length > 0 && (
            <div className="autopilot-actions">
              <button
                type="button"
                onClick={async () => {
                  if (
                    await confirmAction(
                      `Aprovar ${pending.length} publicação(ões)? Saem automaticamente à hora marcada.`,
                    )
                  )
                    await run(
                      () =>
                        autopilot.decidePosts(
                          pending.map((item) => item.id),
                          'approve',
                        ),
                      'A aprovação falhou.',
                    );
                }}
              >
                Aprovar todas ({pending.length})
              </button>
            </div>
          )}
        </div>
        {posts.length > 0 && (
          <div
            className="table-scroll"
            role="region"
            aria-label="Publicações"
            tabIndex={0}
          >
            <table className="autopilot-table">
              <thead>
                <tr>
                  <th>Conteúdo</th>
                  <th>Conta</th>
                  <th>Hora</th>
                  <th>Estado</th>
                  <th>Ações</th>
                </tr>
              </thead>
              <tbody>
                {posts.map((item) => (
                  <tr key={item.id}>
                    <td>{item.content_title}</td>
                    <td>
                      {item.account_name}
                      {item.provider === 'simulation' && ' (simulação)'}
                    </td>
                    <td>
                      {new Date(item.scheduled_for).toLocaleString('pt-PT')}
                    </td>
                    <td>
                      {POST_STATUS[item.status]}
                      {item.error_message && (
                        <span className="autopilot-error">
                          {' '}
                          · {item.error_message}
                        </span>
                      )}
                      {item.permalink?.startsWith('https://') && (
                        <>
                          {' '}
                          ·{' '}
                          <a
                            href={item.permalink}
                            target="_blank"
                            rel="noreferrer"
                          >
                            ver
                          </a>
                        </>
                      )}
                    </td>
                    <td>
                      {access.manage && item.status === 'pending_approval' && (
                        <>
                          <button
                            type="button"
                            onClick={() =>
                              run(
                                () =>
                                  autopilot.decidePosts([item.id], 'approve'),
                                'A aprovação falhou.',
                              )
                            }
                          >
                            Aprovar
                          </button>
                          <button
                            type="button"
                            className="secondary-button"
                            onClick={() =>
                              run(
                                () =>
                                  autopilot.decidePosts([item.id], 'reject'),
                                'Não foi possível rejeitar.',
                              )
                            }
                          >
                            Rejeitar
                          </button>
                        </>
                      )}
                      {access.manage && item.status === 'approved' && (
                        <button
                          type="button"
                          className="secondary-button"
                          onClick={() =>
                            run(
                              () => autopilot.decidePosts([item.id], 'cancel'),
                              'Não foi possível cancelar.',
                            )
                          }
                        >
                          Cancelar
                        </button>
                      )}
                      {access.manage && item.status === 'failed' && (
                        <button
                          type="button"
                          onClick={() =>
                            run(
                              () => autopilot.decidePosts([item.id], 'retry'),
                              'Não foi possível repetir.',
                            )
                          }
                        >
                          Tentar de novo
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {posts.length === 0 && (
          <p className="empty-state">Ainda não há publicações.</p>
        )}
      </section>
    </>
  );
}

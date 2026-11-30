'use client';

import { useCallback, useEffect, useState } from 'react';

import { failureMessage } from '../../lib/api-messages';
import {
  autopilot,
  type Brand,
  CHANNELS,
  FORMATS,
  type Job,
  type StudioContent,
} from '../../lib/autopilot-client';
import { label } from '../../lib/labels';
import { useAutopilotJob } from '../../lib/use-autopilot-job';
import type { Access } from './brands-panel';
import { ContentImages } from './content-images';

const STATUS_FILTERS = [
  ['', 'Todos'],
  ['draft', 'Rascunhos'],
  ['review', 'Em revisão'],
  ['approved', 'Aprovados'],
  ['scheduled', 'Agendados'],
  ['published', 'Publicados'],
] as const;

export function StudioPanel({
  brand,
  access,
}: {
  brand: Brand;
  access: Access;
}) {
  const [brief, setBrief] = useState('');
  const [mode, setMode] = useState<'posts' | 'editorial_calendar'>('posts');
  const [channels, setChannels] = useState<string[]>(['instagram']);
  const [formats, setFormats] = useState<string[]>(['post']);
  const [variants, setVariants] = useState(1);
  const [pieces, setPieces] = useState(3);
  const [days, setDays] = useState(14);
  const [content, setContent] = useState<StudioContent[]>([]);
  const [filter, setFilter] = useState('');
  const [selected, setSelected] = useState<string[]>([]);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const refresh = useCallback(async () => {
    try {
      setContent(await autopilot.content(brand.id, filter || undefined));
    } catch (failure) {
      setError(failureMessage(failure, 'Não foi possível carregar.'));
    }
  }, [brand.id, filter]);

  useEffect(() => {
    void refresh();
    setSelected([]);
  }, [refresh]);

  const { job, start, busy } = useAutopilotJob(
    useCallback(
      (value: Job) => {
        if (value.status === 'completed') void refresh();
      },
      [refresh],
    ),
  );

  function toggle(list: string[], value: string) {
    return list.includes(value)
      ? list.filter((item) => item !== value)
      : [...list, value];
  }

  async function decide(decision: 'approve' | 'return_to_draft') {
    setError('');
    try {
      const result = await autopilot.approve(selected, decision);
      const count = result.approved.length + result.returned.length;
      setNotice(
        decision === 'approve'
          ? `${count} conteúdo(s) aprovado(s).`
          : `${count} conteúdo(s) devolvido(s) para rascunho.`,
      );
      setSelected([]);
      await refresh();
    } catch (failure) {
      setError(failureMessage(failure, 'A decisão não foi registada.'));
    }
  }

  const summary =
    job?.status === 'completed'
      ? String(job.result?.strategy_summary || '')
      : '';

  return (
    <>
      {access.edit && (
        <section className="workflow-panel">
          <p className="eyebrow">Content Studio · IA local</p>
          <h2>Criar conteúdos para {brand.name}</h2>
          <form
            className="workflow-form autopilot-form"
            onSubmit={async (event) => {
              event.preventDefault();
              setError('');
              setNotice('');
              try {
                const started = await autopilot.generate({
                  brand_id: brand.id,
                  brief,
                  mode,
                  channels,
                  formats,
                  variants,
                  pieces,
                  days,
                });
                start(started);
              } catch (failure) {
                setError(
                  failureMessage(failure, 'Não foi possível pedir conteúdos.'),
                );
              }
            }}
          >
            <label>
              Pedido (o que comunicar, a quem e com que objetivo)
              <textarea
                required
                minLength={10}
                maxLength={4000}
                value={brief}
                placeholder="Ex.: lançar a nova coleção de primavera para clientes em Lisboa, com foco em visitas à loja."
                onChange={(event) => setBrief(event.target.value)}
              />
            </label>
            <fieldset className="autopilot-choices">
              <legend>Tipo de pedido</legend>
              <label>
                <input
                  type="radio"
                  checked={mode === 'posts'}
                  onChange={() => setMode('posts')}
                />
                Publicações (com variantes)
              </label>
              <label>
                <input
                  type="radio"
                  checked={mode === 'editorial_calendar'}
                  onChange={() => setMode('editorial_calendar')}
                />
                Calendário editorial
              </label>
            </fieldset>
            <fieldset className="autopilot-choices">
              <legend>Canais</legend>
              {Object.entries(CHANNELS).map(([value, text]) => (
                <label key={value}>
                  <input
                    type="checkbox"
                    checked={channels.includes(value)}
                    onChange={() => setChannels(toggle(channels, value))}
                  />
                  {text}
                </label>
              ))}
            </fieldset>
            <fieldset className="autopilot-choices">
              <legend>Formatos</legend>
              {Object.entries(FORMATS).map(([value, text]) => (
                <label key={value}>
                  <input
                    type="checkbox"
                    checked={formats.includes(value)}
                    onChange={() => setFormats(toggle(formats, value))}
                  />
                  {text}
                </label>
              ))}
            </fieldset>
            <div className="autopilot-inline">
              <label>
                Peças
                <input
                  type="number"
                  min={1}
                  max={12}
                  value={pieces}
                  onChange={(event) => setPieces(Number(event.target.value))}
                />
              </label>
              {mode === 'posts' ? (
                <label>
                  Variantes por peça
                  <input
                    type="number"
                    min={1}
                    max={3}
                    value={variants}
                    onChange={(event) =>
                      setVariants(Number(event.target.value))
                    }
                  />
                </label>
              ) : (
                <label>
                  Dias
                  <input
                    type="number"
                    min={1}
                    max={60}
                    value={days}
                    onChange={(event) => setDays(Number(event.target.value))}
                  />
                </label>
              )}
            </div>
            <button
              disabled={busy || channels.length === 0 || formats.length === 0}
            >
              {busy ? 'A criar…' : 'Criar com o Kiko'}
            </button>
          </form>
          {busy && (
            <p role="status" className="autopilot-meta">
              O modelo local está a escrever. Pode demorar um ou dois minutos;
              pode sair desta página.
            </p>
          )}
          {job?.status === 'failed' && (
            <p className="workflow-alert">
              A geração falhou: {job.error || 'erro desconhecido'}
            </p>
          )}
          {summary && (
            <p className="autopilot-notice">
              <strong>Estratégia:</strong> {summary}
            </p>
          )}
        </section>
      )}
      <section className="workflow-panel">
        <div className="workflow-panel__heading">
          <div>
            <p className="eyebrow">Revisão</p>
            <h2>Conteúdos</h2>
          </div>
          <label>
            Estado
            <select
              value={filter}
              onChange={(event) => setFilter(event.target.value)}
            >
              {STATUS_FILTERS.map(([value, text]) => (
                <option key={value} value={value}>
                  {text}
                </option>
              ))}
            </select>
          </label>
        </div>
        {error && <p className="workflow-alert">{error}</p>}
        {notice && (
          <p role="status" className="autopilot-meta">
            {notice}
          </p>
        )}
        {access.manage && selected.length > 0 && (
          <div className="autopilot-actions">
            <button type="button" onClick={() => void decide('approve')}>
              Aprovar {selected.length}
            </button>
            <button
              type="button"
              className="secondary-button"
              onClick={() => void decide('return_to_draft')}
            >
              Devolver para rascunho
            </button>
          </div>
        )}
        {!access.manage && content.length > 0 && (
          <p className="autopilot-meta">
            A aprovação de conteúdos é feita por um gestor ou administrador.
          </p>
        )}
        <div className="autopilot-cards">
          {content.map((item) => (
            <article className="agent-card autopilot-card" key={item.id}>
              <header>
                {access.manage && (
                  <input
                    type="checkbox"
                    aria-label={`Selecionar ${item.title}`}
                    checked={selected.includes(item.id)}
                    onChange={() => setSelected(toggle(selected, item.id))}
                  />
                )}
                <p className="eyebrow">
                  {CHANNELS[item.channel] || item.channel} ·{' '}
                  {FORMATS[item.format] || item.format} ·{' '}
                  {label(item.lifecycle_status)}
                </p>
              </header>
              <h3>{item.title}</h3>
              <p className="autopilot-body">{item.body}</p>
              {item.slides.length > 0 && (
                <ol className="autopilot-slides">
                  {item.slides.map((slide, index) => (
                    <li key={index}>{slide}</li>
                  ))}
                </ol>
              )}
              {item.call_to_action && (
                <p>
                  <strong>Chamada para ação:</strong> {item.call_to_action}
                </p>
              )}
              {item.hashtags.length > 0 && (
                <p className="autopilot-tags">{item.hashtags.join(' ')}</p>
              )}
              {item.media_brief && (
                <details>
                  <summary>Indicações para a imagem ou vídeo</summary>
                  <p>{item.media_brief}</p>
                </details>
              )}
              {['post', 'carousel', 'story', 'reel', 'ad'].includes(
                item.format,
              ) && <ContentImages contentId={item.id} editable={access.edit} />}
              {item.scheduled_for && (
                <p className="autopilot-meta">
                  Data sugerida:{' '}
                  {new Date(item.scheduled_for).toLocaleString('pt-PT')}
                </p>
              )}
            </article>
          ))}
        </div>
        {content.length === 0 && (
          <p className="empty-state">Nenhum conteúdo nesta vista.</p>
        )}
      </section>
    </>
  );
}

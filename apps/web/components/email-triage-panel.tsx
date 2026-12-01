'use client';

import { useRouter } from 'next/navigation';
import { useCallback, useEffect, useState } from 'react';

import { failureMessage } from '../lib/api-messages';
import {
  CATEGORY,
  IMPORTANCE,
  productivity,
  type Triage,
} from '../lib/productivity-client';
import { useAutopilotJob } from '../lib/use-autopilot-job';

/** Email triage by the local model: summary, importance, request type and replies due. */
export function EmailTriagePanel({
  accountId,
  editable,
}: {
  accountId: string;
  editable: boolean;
}) {
  const router = useRouter();
  const [items, setItems] = useState<Triage[]>([]);
  const [onlyReplies, setOnlyReplies] = useState(true);
  const [error, setError] = useState('');

  const refresh = useCallback(async () => {
    try {
      setItems(await productivity.triaged(onlyReplies ? true : undefined));
    } catch (failure) {
      setError(failureMessage(failure, 'Não foi possível carregar a triagem.'));
    }
  }, [onlyReplies]);

  const { job, start, busy } = useAutopilotJob(
    useCallback(() => void refresh(), [refresh]),
  );

  useEffect(() => {
    void refresh();
  }, [refresh]);

  return (
    <section className="workflow-panel">
      <div className="workflow-panel__heading">
        <div>
          <p className="eyebrow">Triagem com IA local</p>
          <h2>O que precisa de resposta</h2>
        </div>
        <div className="autopilot-actions">
          <label className="autopilot-check">
            <input
              type="checkbox"
              checked={onlyReplies}
              onChange={(event) => setOnlyReplies(event.target.checked)}
            />
            Só os que pedem resposta
          </label>
          {editable && accountId && (
            <button
              type="button"
              disabled={busy}
              onClick={async () => {
                setError('');
                try {
                  start(await productivity.triage(accountId));
                } catch (failure) {
                  setError(failureMessage(failure, 'A triagem não começou.'));
                }
              }}
            >
              {busy ? 'A analisar…' : 'Analisar a caixa de entrada'}
            </button>
          )}
        </div>
      </div>
      {busy && (
        <p role="status" className="autopilot-meta">
          O modelo local está a ler as mensagens recentes. Os emails nunca saem
          deste computador.
        </p>
      )}
      {job?.status === 'failed' && (
        <p className="workflow-alert">A triagem falhou: {job.error}</p>
      )}
      {error && <p className="workflow-alert">{error}</p>}
      <div className="autopilot-cards">
        {items.map((item) => (
          <article className="agent-card autopilot-card" key={item.id}>
            <p className="eyebrow">
              Importância {IMPORTANCE[item.importance]} ·{' '}
              {CATEGORY[item.category] || item.category}
              {item.needs_reply ? ' · pede resposta' : ''}
            </p>
            <h3>{item.subject || '(sem assunto)'}</h3>
            <p className="autopilot-meta">{item.sender}</p>
            <p>{item.summary}</p>
            <p>
              <strong>Sugestão:</strong> {item.suggested_action}
            </p>
            {editable && (
              <div className="autopilot-actions">
                <button
                  type="button"
                  onClick={async () => {
                    try {
                      const created = await productivity.commandFromEmail(
                        item.id,
                      );
                      router.push(`/dashboard/commands/${created.command_id}`);
                    } catch (failure) {
                      setError(
                        failureMessage(failure, 'A tarefa não foi criada.'),
                      );
                    }
                  }}
                >
                  Criar tarefa para o Kiko
                </button>
                <button
                  type="button"
                  className="secondary-button"
                  onClick={async () => {
                    await productivity.handled(item.id);
                    await refresh();
                  }}
                >
                  Marcar como tratado
                </button>
              </div>
            )}
          </article>
        ))}
      </div>
      {items.length === 0 && (
        <p className="empty-state">
          Nada por tratar. Use “Analisar a caixa de entrada” para ler os emails
          mais recentes.
        </p>
      )}
    </section>
  );
}

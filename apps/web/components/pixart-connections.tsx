'use client';

import React, { FormEvent, useCallback, useEffect, useState } from 'react';

import { failureMessage } from '../lib/api-messages';
import {
  checkPixartConnection,
  createPixartConnection,
  deletePixartConnection,
  listPixartConnections,
  rotatePixartConnection,
  type PixartApp,
  type PixartConnection,
  type PixartConnectionSecret,
} from '../lib/platform-admin-client';

const STATUS: Record<PixartConnection['status'], [string, string]> = {
  connected: ['Ligado', 'completed'],
  requires_setup: ['Por configurar', 'yellow'],
  unavailable: ['Indisponível', 'failed'],
};

// Products with a connector built from a verified API contract, and the scopes it uses.
const CONNECTOR_SCOPES: Record<string, string[]> = {
  nodera: ['applications.read'],
};

function SecretNotice({
  secret,
  onDone,
}: {
  secret: PixartConnectionSecret;
  onDone: () => void;
}) {
  return (
    <div
      className="mfa-recovery"
      role="region"
      aria-label="Segredo dos eventos"
    >
      <p>
        Configura no produto o envio de eventos para{' '}
        <code>{secret.webhook_url_path}</code> com este segredo. Ele não volta a
        ser mostrado.
      </p>
      <code className="mfa-secret">{secret.webhook_secret}</code>
      <div className="mfa-actions">
        <button className="primary-button" type="button" onClick={onDone}>
          Já guardei o segredo
        </button>
      </div>
    </div>
  );
}

/** Integrations: this workspace's connections to Pixart products (real states only). */
export function PixartConnections({
  apps,
  canManage,
}: {
  apps: PixartApp[];
  canManage: boolean;
}) {
  const [connections, setConnections] = useState<PixartConnection[]>([]);
  const [appId, setAppId] = useState('');
  const [credential, setCredential] = useState('');
  const [externalRef, setExternalRef] = useState('');
  const [secret, setSecret] = useState<PixartConnectionSecret | null>(null);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);

  const load = useCallback(
    () => listPixartConnections().then(setConnections),
    [],
  );

  useEffect(() => {
    void load().catch((failure) =>
      setMessage(
        failureMessage(failure, 'Não foi possível carregar as ligações.'),
      ),
    );
  }, [load]);

  async function run(action: () => Promise<void>, fallback: string) {
    setBusy(true);
    setMessage('');
    try {
      await action();
    } catch (failure) {
      setMessage(failureMessage(failure, fallback));
    } finally {
      setBusy(false);
    }
  }

  const connectable = apps.filter(
    (app) =>
      CONNECTOR_SCOPES[app.key] &&
      !connections.some((item) => item.application_key === app.key),
  );

  function connect(event: FormEvent) {
    event.preventDefault();
    const app = apps.find((item) => item.id === appId);
    if (!app) return;
    void run(async () => {
      setSecret(
        await createPixartConnection(app.id, {
          credential: credential.trim(),
          scopes: CONNECTOR_SCOPES[app.key],
          external_ref: externalRef.trim() || null,
        }),
      );
      setCredential('');
      setExternalRef('');
      setAppId('');
      await load();
    }, 'Não foi possível criar a ligação.');
  }

  return (
    <section
      className="workflow-panel pixart-connections"
      aria-labelledby="pixart-connections-title"
    >
      <div className="workflow-panel__heading">
        <h2 id="pixart-connections-title">Ligações deste workspace</h2>
      </div>
      {secret ? (
        <SecretNotice secret={secret} onDone={() => setSecret(null)} />
      ) : null}
      {connections.length === 0 ? (
        <p className="empty-state">
          Este workspace ainda não está ligado a nenhum produto Pixart.
        </p>
      ) : (
        <ul className="pixart-app-list">
          {connections.map((connection) => {
            const [text, badge] = STATUS[connection.status];
            return (
              <li key={connection.id} className="pixart-connection">
                <div className="pixart-connection__head">
                  <strong>{connection.application_name}</strong>
                  <span className={`workflow-badge workflow-badge--${badge}`}>
                    {text}
                  </span>
                </div>
                <p className="form-hint">
                  Permissões: {connection.scopes.join(', ')} ·{' '}
                  {connection.last_checked_at
                    ? `verificado a ${new Date(connection.last_checked_at).toLocaleString('pt-PT')}`
                    : 'ainda não verificado'}
                </p>
                {connection.capabilities.length > 0 ? (
                  <p className="form-hint">
                    Ações autorizadas:{' '}
                    {connection.capabilities
                      .map(
                        (item) =>
                          `${item.description}${item.writes ? ' (escrita)' : ''}`,
                      )
                      .join('; ')}
                  </p>
                ) : null}
                {connection.last_error ? (
                  <p className="workflow-alert">
                    Último erro: {connection.last_error}
                  </p>
                ) : null}
                <p className="form-hint">
                  Eventos recebidos: {connection.events_total}
                  {connection.recent_events[0]
                    ? ` · último: ${connection.recent_events[0].event_type}`
                    : ''}
                </p>
                {canManage ? (
                  <div className="mfa-actions">
                    <button
                      className="secondary-button"
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        void run(async () => {
                          setConnections(
                            await checkPixartConnection(connection.id),
                          );
                        }, 'Não foi possível verificar a ligação.')
                      }
                    >
                      Verificar ligação
                    </button>
                    <button
                      className="secondary-button"
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        void run(async () => {
                          setSecret(
                            await rotatePixartConnection(connection.id, null),
                          );
                          await load();
                        }, 'Não foi possível rodar o segredo.')
                      }
                    >
                      Rodar segredo dos eventos
                    </button>
                    <button
                      className="danger-button"
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        void run(async () => {
                          await deletePixartConnection(connection.id);
                          await load();
                        }, 'Não foi possível remover a ligação.')
                      }
                    >
                      Remover ligação
                    </button>
                  </div>
                ) : null}
              </li>
            );
          })}
        </ul>
      )}
      {canManage && connectable.length > 0 ? (
        <form className="workflow-form pixart-app-form" onSubmit={connect}>
          <label>
            Produto
            <select
              value={appId}
              onChange={(event) => setAppId(event.target.value)}
              required
            >
              <option value="">Escolhe um produto</option>
              {connectable.map((app) => (
                <option key={app.id} value={app.id}>
                  {app.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Token de serviço emitido pelo produto
            <input
              type="password"
              autoComplete="off"
              required
              minLength={8}
              value={credential}
              onChange={(event) => setCredential(event.target.value)}
            />
          </label>
          <label>
            Organização no produto (opcional)
            <input
              value={externalRef}
              onChange={(event) => setExternalRef(event.target.value)}
            />
          </label>
          <button
            className="primary-button"
            type="submit"
            disabled={busy || !appId}
          >
            Ligar produto
          </button>
        </form>
      ) : null}
      {message ? (
        <p className="form-message" role="status">
          {message}
        </p>
      ) : null}
    </section>
  );
}

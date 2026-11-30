'use client';

import React, { useCallback, useEffect, useState } from 'react';

import { failureMessage } from '../lib/api-messages';
import { label } from '../lib/labels';
import {
  getWorkspaceSecurity,
  listSecurityEvents,
  resetMemberMfa,
  SECURITY_EVENT_LABELS,
  updateWorkspaceSecurity,
  type ComplianceStatus,
  type SecurityEvent,
  type WorkspaceSecurity,
} from '../lib/workspace-security-client';

const STATUS_TEXT: Record<ComplianceStatus, string> = {
  not_required: 'Não exigida',
  compliant: 'Ativa',
  grace: 'Em período de graça',
  blocked: 'Bloqueado até ativar',
};

const STATUS_BADGE: Record<ComplianceStatus, string> = {
  not_required: 'pending',
  compliant: 'completed',
  grace: 'yellow',
  blocked: 'failed',
};

const GRACE_OPTIONS = [0, 1, 3, 7, 14, 30];

function formatDate(value: string | null): string {
  return value ? new Date(value).toLocaleDateString('pt-PT') : '—';
}

/** Workspace security: two-factor policy, member compliance, recovery and events. */
export function WorkspaceSecurityPanel() {
  const [security, setSecurity] = useState<WorkspaceSecurity | null>(null);
  const [events, setEvents] = useState<SecurityEvent[]>([]);
  const [required, setRequired] = useState(false);
  const [grace, setGrace] = useState(7);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    const loaded = await getWorkspaceSecurity();
    setSecurity(loaded);
    setRequired(loaded.mfa_required);
    setGrace(loaded.mfa_grace_days);
    if (loaded.can_manage) setEvents(await listSecurityEvents());
  }, []);

  useEffect(() => {
    void load().catch((failure) =>
      setMessage(
        failureMessage(
          failure,
          'Não foi possível carregar a segurança do workspace.',
        ),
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

  if (!security) {
    return message ? <p className="workflow-alert">{message}</p> : null;
  }

  return (
    <section
      className="workflow-panel workspace-security"
      aria-labelledby="workspace-security-title"
    >
      <div className="workflow-panel__heading">
        <h2 id="workspace-security-title">Segurança do workspace</h2>
        <span
          className={`workflow-badge workflow-badge--${security.mfa_required ? 'completed' : 'pending'}`}
        >
          {security.mfa_required
            ? 'Verificação obrigatória'
            : 'Verificação opcional'}
        </span>
      </div>

      {security.my_status === 'grace' ? (
        <p className="workflow-alert" role="status">
          {security.workspace_name} exige verificação em dois passos. Ativa-a
          até {formatDate(security.my_deadline)} para continuares a trabalhar
          neste workspace.
        </p>
      ) : null}
      {security.my_status === 'blocked' ? (
        <p className="workflow-alert" role="alert">
          {security.workspace_name} exige verificação em dois passos. Ativa-a em
          «Verificação em dois passos», nesta página, para voltares a trabalhar
          neste workspace.
        </p>
      ) : null}

      {security.can_manage ? (
        <form
          className="workspace-security__policy"
          onSubmit={(event) => {
            event.preventDefault();
            void run(async () => {
              await updateWorkspaceSecurity({
                mfa_required: required,
                mfa_grace_days: grace,
              });
              await load();
              setMessage('Política de segurança guardada.');
            }, 'Não foi possível guardar a política.');
          }}
        >
          <label className="workspace-security__toggle">
            <input
              type="checkbox"
              checked={required}
              onChange={(event) => setRequired(event.target.checked)}
            />
            Exigir verificação em dois passos a todos os membros
          </label>
          <label>
            Período de graça para quem ainda não ativou
            <select
              value={grace}
              onChange={(event) => setGrace(Number(event.target.value))}
            >
              {GRACE_OPTIONS.map((days) => (
                <option key={days} value={days}>
                  {days === 0
                    ? 'Sem período de graça'
                    : days === 1
                      ? '1 dia'
                      : `${days} dias`}
                </option>
              ))}
            </select>
          </label>
          <p className="form-hint">
            Quem não ativar a verificação até ao fim do prazo deixa de poder
            trabalhar neste workspace (a conta e os outros workspaces não são
            afetados). Para a exigir, tens de a ter ativa na tua conta.
          </p>
          <button className="primary-button" type="submit" disabled={busy}>
            Guardar política
          </button>
        </form>
      ) : (
        <p className="form-hint">
          A tua verificação neste workspace:{' '}
          {STATUS_TEXT[security.my_status].toLowerCase()}.
        </p>
      )}

      {security.can_manage && security.members ? (
        <>
          <h3>
            Membros com verificação ativa: {security.compliant_members} de{' '}
            {security.total_members}
          </h3>
          <div
            className="workspace-security__table"
            role="region"
            aria-label="Estado de verificação dos membros"
            tabIndex={0}
          >
            <table>
              <thead>
                <tr>
                  <th scope="col">Membro</th>
                  <th scope="col">Função</th>
                  <th scope="col">Estado</th>
                  <th scope="col">Prazo</th>
                  <th scope="col">
                    <span className="sr-only">Ações</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {security.members.map((member) => (
                  <tr key={member.member_id}>
                    <td>
                      <strong>{member.full_name}</strong>
                      <br />
                      <span className="form-hint">{member.email}</span>
                    </td>
                    <td>{label(member.role)}</td>
                    <td>
                      <span
                        className={`workflow-badge workflow-badge--${STATUS_BADGE[member.status]}`}
                      >
                        {STATUS_TEXT[member.status]}
                      </span>
                    </td>
                    <td>
                      {member.status === 'grace'
                        ? formatDate(member.deadline)
                        : '—'}
                    </td>
                    <td>
                      {member.mfa_enabled && member.role !== 'owner' ? (
                        <button
                          className="secondary-button"
                          type="button"
                          disabled={busy}
                          onClick={() =>
                            void run(async () => {
                              await resetMemberMfa(
                                security.workspace_id,
                                member.member_id,
                              );
                              await load();
                              setMessage(
                                `Verificação de ${member.full_name} reposta. A pessoa tem de voltar a entrar e ativá-la de novo.`,
                              );
                            }, 'Não foi possível repor a verificação.')
                          }
                        >
                          Repor verificação
                        </button>
                      ) : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="form-hint">
            Repõe a verificação só depois de confirmares a identidade da pessoa
            por outro meio (por exemplo, em pessoa ou por telefone). As sessões
            dela terminam de imediato.
          </p>

          <h3>Eventos de segurança</h3>
          {events.length === 0 ? (
            <p className="empty-state">Ainda não há eventos de segurança.</p>
          ) : (
            <ul className="workspace-security__events">
              {events.map((event) => (
                <li key={event.id}>
                  <time dateTime={event.created_at}>
                    {new Date(event.created_at).toLocaleString('pt-PT')}
                  </time>
                  <span>
                    {SECURITY_EVENT_LABELS[event.event_type] ??
                      event.event_type}
                  </span>
                  <span className="form-hint">
                    {[event.actor_email, event.target_email]
                      .filter(
                        (value, index, all) =>
                          value && all.indexOf(value) === index,
                      )
                      .join(' → ')}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </>
      ) : null}

      {message ? (
        <p className="form-message" role="status">
          {message}
        </p>
      ) : null}
    </section>
  );
}

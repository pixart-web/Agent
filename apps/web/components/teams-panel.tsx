'use client';

import { useCallback, useEffect, useState } from 'react';

import { failureMessage } from '../lib/api-messages';
import { confirmAction } from '../lib/confirm';
import { productivity, type Team } from '../lib/productivity-client';

type Member = { user_id: string; email: string; full_name: string };

/** Teams inside the workspace (Vendas, Marketing…); managed by owners, admins and managers. */
export function TeamsPanel({
  members,
  canManage,
}: {
  members: Member[];
  canManage: boolean;
}) {
  const [teams, setTeams] = useState<Team[]>([]);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [error, setError] = useState('');

  const refresh = useCallback(async () => {
    try {
      setTeams(await productivity.teams());
    } catch (failure) {
      setError(
        failureMessage(failure, 'Não foi possível carregar as equipas.'),
      );
    }
  }, []);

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

  return (
    <section className="workflow-panel">
      <p className="eyebrow">Organização</p>
      <h2>Equipas</h2>
      <p>
        Agrupe os membros do workspace por área, por exemplo Vendas, Marketing
        ou Desenvolvimento.
      </p>
      {error && <p className="workflow-alert">{error}</p>}
      <div className="autopilot-cards">
        {teams.map((team) => {
          const outside = members.filter(
            (member) => !team.members.some((m) => m.user_id === member.user_id),
          );
          return (
            <article className="agent-card autopilot-card" key={team.id}>
              <h3>{team.name}</h3>
              {team.description && <p>{team.description}</p>}
              <ul className="autopilot-list">
                {team.members.map((member) => (
                  <li key={member.user_id}>
                    {member.full_name || member.email}
                    {team.lead_user_id === member.user_id && ' (responsável)'}
                    {canManage && (
                      <button
                        type="button"
                        className="secondary-button"
                        onClick={() =>
                          run(
                            () =>
                              productivity.removeTeamMember(
                                team.id,
                                member.user_id,
                              ),
                            'Não foi possível retirar.',
                          )
                        }
                      >
                        Retirar
                      </button>
                    )}
                  </li>
                ))}
              </ul>
              {team.members.length === 0 && (
                <p className="autopilot-meta">Sem membros.</p>
              )}
              {canManage && outside.length > 0 && (
                <label>
                  Acrescentar membro
                  <select
                    value=""
                    onChange={(event) =>
                      event.target.value &&
                      run(
                        () =>
                          productivity.addTeamMember(
                            team.id,
                            event.target.value,
                          ),
                        'Não foi possível acrescentar.',
                      )
                    }
                  >
                    <option value="">Escolher…</option>
                    {outside.map((member) => (
                      <option key={member.user_id} value={member.user_id}>
                        {member.full_name || member.email}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              {canManage && (
                <button
                  type="button"
                  className="secondary-button"
                  onClick={async () => {
                    if (await confirmAction(`Apagar a equipa ${team.name}?`))
                      await run(
                        () => productivity.deleteTeam(team.id),
                        'Não foi possível apagar.',
                      );
                  }}
                >
                  Apagar equipa
                </button>
              )}
            </article>
          );
        })}
      </div>
      {teams.length === 0 && (
        <p className="empty-state">Ainda não há equipas.</p>
      )}
      {canManage && (
        <form
          className="workflow-form autopilot-inline"
          onSubmit={async (event) => {
            event.preventDefault();
            await run(
              () => productivity.createTeam(name, description),
              'A equipa não foi criada.',
            );
            setName('');
            setDescription('');
          }}
        >
          <label>
            Nome da equipa
            <input
              required
              maxLength={120}
              value={name}
              onChange={(event) => setName(event.target.value)}
            />
          </label>
          <label>
            Descrição
            <input
              value={description}
              onChange={(event) => setDescription(event.target.value)}
            />
          </label>
          <button>Criar equipa</button>
        </form>
      )}
    </section>
  );
}

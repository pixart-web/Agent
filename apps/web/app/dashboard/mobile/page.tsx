'use client';

import Link from 'next/link';
import { useCallback, useState } from 'react';

import {
  Alert,
  Pill,
  useAction,
  useLoad,
} from '../../../components/kiko-os/ui';
import { when } from '../../../lib/api-call';
import { kiko } from '../../../lib/autonomy-client';
import { serverText } from '../../../lib/labels';
import { useAuthenticatedUser } from '../../../lib/use-authenticated-user';
import {
  approveAction,
  listApprovals,
  rejectAction,
} from '../../../lib/workflow-client';
import { canEdit, useWorkspaceAccess } from '../../../lib/workspace-access';

const RISK: Record<string, [string, string]> = {
  green: ['good', 'Risco baixo'],
  yellow: ['warn', 'Risco médio'],
  red: ['bad', 'Risco alto'],
};

/**
 * Phone-sized inbox: pending approvals and Kiko suggestions with large buttons. It can be
 * added to the phone's home screen (web app manifest) when the Kiko web is reachable there.
 */
export default function MobileInboxPage() {
  const { user, loading } = useAuthenticatedUser();
  const { role } = useWorkspaceAccess();
  const load = useCallback(async () => {
    const [approvals, suggestions] = await Promise.all([
      listApprovals({ status: 'pending' }),
      kiko.suggestions('pending'),
    ]);
    return { approvals, suggestions };
  }, []);
  const { data, error, setError, reload } = useLoad(load, Boolean(user));
  const { busy, run } = useAction(setError);
  const [confirm, setConfirm] = useState<Record<string, boolean>>({});

  if (loading || !user)
    return <main className="loading-page">A carregar…</main>;
  const editable = canEdit(role);
  const empty =
    data && data.approvals.length === 0 && data.suggestions.length === 0;

  return (
    <main className="kos-mobile">
      <header className="kos-row">
        <h1 style={{ flex: 1, margin: 0 }}>Kiko · Decisões</h1>
        <button
          type="button"
          className="secondary-button"
          disabled={busy}
          onClick={() => void reload()}
        >
          Atualizar
        </button>
      </header>
      <Alert message={error} />
      {empty && <p className="empty-state">Nada à tua espera. 🎉</p>}
      {data?.approvals.map((a) => {
        const [tone, text] = RISK[a.risk_level] || ['info', a.risk_level];
        return (
          <article key={a.id} className="kos-card">
            <div className="kos-row">
              <Pill tone={tone}>{text}</Pill>
              <span className="kos-muted">{when(a.requested_at)}</span>
            </div>
            <h3>{serverText(a.title)}</h3>
            <p className="kos-pre">{serverText(a.description).slice(0, 600)}</p>
            {editable && (
              <>
                {a.risk_level === 'red' && (
                  <label className="kos-row">
                    <input
                      type="checkbox"
                      checked={Boolean(confirm[a.id])}
                      onChange={(e) =>
                        setConfirm({ ...confirm, [a.id]: e.target.checked })
                      }
                    />
                    Confirmo que revi esta ação de risco alto
                  </label>
                )}
                <div className="kos-row">
                  <button
                    type="button"
                    disabled={
                      busy || (a.risk_level === 'red' && !confirm[a.id])
                    }
                    onClick={() =>
                      run(async () => {
                        await approveAction(a.id, Boolean(confirm[a.id]));
                        await reload();
                      }, 'A aprovação falhou.')
                    }
                  >
                    Aprovar
                  </button>
                  <button
                    type="button"
                    className="secondary-button"
                    disabled={busy}
                    onClick={() =>
                      run(async () => {
                        await rejectAction(a.id, 'Recusado no telemóvel');
                        await reload();
                      }, 'A recusa falhou.')
                    }
                  >
                    Recusar
                  </button>
                </div>
              </>
            )}
          </article>
        );
      })}
      {data?.suggestions.map((s) => (
        <article key={s.id} className="kos-card">
          <div className="kos-row">
            <Pill tone="info">Sugestão</Pill>
            <span className="kos-muted">{when(s.created_at)}</span>
          </div>
          <h3>{s.title}</h3>
          <p className="kos-pre">{s.rationale.slice(0, 400)}</p>
          {editable && (
            <div className="kos-row">
              <button
                type="button"
                disabled={busy}
                onClick={() =>
                  run(async () => {
                    await kiko.decide(s.id, true);
                    await reload();
                  }, 'Não foi possível aceitar.')
                }
              >
                Aceitar
              </button>
              <button
                type="button"
                className="secondary-button"
                disabled={busy}
                onClick={() =>
                  run(async () => {
                    await kiko.decide(s.id, false);
                    await reload();
                  }, 'Não foi possível recusar.')
                }
              >
                Recusar
              </button>
            </div>
          )}
        </article>
      ))}
      <Link href="/dashboard">Abrir o Kiko completo</Link>
    </main>
  );
}

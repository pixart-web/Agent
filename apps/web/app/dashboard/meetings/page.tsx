'use client';

import Link from 'next/link';
import { useCallback, useEffect, useState } from 'react';

import { DashboardNav } from '../../../components/dashboard-nav';
import {
  Alert,
  Pill,
  queuedJob,
  useAction,
  useLoad,
} from '../../../components/kiko-os/ui';
import { when } from '../../../lib/api-call';
import {
  connectors,
  type Meeting,
  MEETING_STATUS,
} from '../../../lib/business-client';
import { useAuthenticatedUser } from '../../../lib/use-authenticated-user';
import { useAutopilotJob } from '../../../lib/use-autopilot-job';
import { isDesktop } from '../../../lib/platform';
import { listCrmClients } from '../../../lib/workflow-client';
import { canEdit, useWorkspaceAccess } from '../../../lib/workspace-access';

const TONE: Record<Meeting['status'], string> = {
  uploaded: 'info',
  processing: 'warn',
  completed: 'good',
  failed: 'bad',
};

export default function MeetingsPage() {
  const { user, loading } = useAuthenticatedUser();
  const { role } = useWorkspaceAccess();
  const load = useCallback(() => connectors.meetings(), []);
  const { data, error, setError, reload } = useLoad(load, Boolean(user));
  const { busy, run } = useAction(setError);
  const {
    busy: transcribing,
    start,
    job,
  } = useAutopilotJob(() => void reload());
  const [clients, setClients] = useState<{ id: string; name: string }[]>([]);
  const [title, setTitle] = useState('');
  const [clientId, setClientId] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [selected, setSelected] = useState<string | null>(null);

  useEffect(() => {
    if (user)
      listCrmClients()
        .then((r) =>
          setClients(
            r.clients.map((c) => ({ id: c.id, name: c.organization.name })),
          ),
        )
        .catch(() => undefined);
  }, [user]);

  if (loading || !user)
    return <main className="loading-page">A carregar reuniões…</main>;
  const editable = canEdit(role);
  const names = Object.fromEntries(clients.map((c) => [c.id, c.name]));

  return (
    <main>
      <DashboardNav user={user} />
      <section className="section-heading">
        <div>
          <p className="eyebrow">Reuniões</p>
          <h1>Da gravação à ata e às tarefas</h1>
          <p>
            Carrega o áudio de uma reunião (m4a, mp3, wav, webm…). A transcrição
            é feita neste computador com o Whisper e a ata pelo modelo local —
            nada sai do Mac. Por omissão, o áudio é apagado depois de
            transcrito.
          </p>
        </div>
      </section>
      <Alert message={error} />
      {editable && (
        <form
          className="workflow-form autopilot-inline"
          onSubmit={(event) => {
            event.preventDefault();
            if (!file) return;
            const limit = (isDesktop ? 100 : 200) * 1024 * 1024;
            if (file.size > limit) {
              setError(
                `O ficheiro tem mais de ${isDesktop ? 100 : 200} MB. Exporta o áudio em m4a ou mp3 (64–96 kbps chega para voz).`,
              );
              return;
            }
            void run(async () => {
              const created = await connectors.uploadMeeting(
                file,
                title,
                clientId || undefined,
              );
              start(queuedJob(created.job_id));
              setTitle('');
              setFile(null);
              (event.target as HTMLFormElement).reset();
              setSelected(created.meeting.id);
              await reload();
            }, 'O áudio não foi carregado.');
          }}
        >
          <label>
            Título
            <input
              required
              minLength={3}
              value={title}
              placeholder="Reunião de arranque — ACME"
              onChange={(e) => setTitle(e.target.value)}
            />
          </label>
          <label>
            Cliente
            <select
              value={clientId}
              onChange={(e) => setClientId(e.target.value)}
            >
              <option value="">—</option>
              {clients.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Áudio (m4a, mp3, wav…)
            <input
              required
              type="file"
              accept="audio/*,video/mp4,.m4a,.mp3,.wav,.webm,.ogg"
              onChange={(e) => setFile(e.target.files?.[0] || null)}
            />
          </label>
          <button disabled={busy || transcribing}>
            {transcribing ? 'A transcrever…' : 'Carregar e transcrever'}
          </button>
        </form>
      )}
      {job?.status === 'failed' && (
        <p className="workflow-alert">A transcrição falhou: {job.error}</p>
      )}
      <div className="kos-split">
        <section className="workflow-panel">
          <h2>Reuniões</h2>
          {data?.length === 0 && (
            <p className="empty-state">Ainda não há reuniões.</p>
          )}
          <ul className="kos-list">
            {data?.map((m) => (
              <li key={m.id}>
                <button
                  type="button"
                  className="kos-link"
                  aria-current={selected === m.id}
                  onClick={() => setSelected(m.id)}
                >
                  <div className="kos-row">
                    <strong>{m.title}</strong>
                    <Pill tone={TONE[m.status]}>
                      {MEETING_STATUS[m.status]}
                    </Pill>
                  </div>
                  <span className="kos-muted">
                    {m.client_id ? `${names[m.client_id] || 'Cliente'} · ` : ''}
                    {when(m.held_at || m.created_at)}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </section>
        {selected ? (
          <MeetingDetail
            key={`${selected}-${job?.status}`}
            id={selected}
            editable={editable}
            onDeleted={async () => {
              setSelected(null);
              await reload();
            }}
          />
        ) : (
          <section className="workflow-panel">
            <p className="empty-state">Escolhe uma reunião para ver a ata.</p>
          </section>
        )}
      </div>
    </main>
  );
}

function MeetingDetail({
  id,
  editable,
  onDeleted,
}: {
  id: string;
  editable: boolean;
  onDeleted: () => Promise<void>;
}) {
  const load = useCallback(() => connectors.meeting(id), [id]);
  const { data, error, setError } = useLoad(load);
  const { busy, run, confirmRun } = useAction(setError);
  const [picked, setPicked] = useState<number[]>([]);
  const [created, setCreated] = useState<string[]>([]);

  if (!data)
    return (
      <section className="workflow-panel">
        <Alert message={error} />
      </section>
    );
  return (
    <section className="workflow-panel">
      <div className="kos-row">
        <h2 style={{ flex: 1 }}>{data.title}</h2>
        <Pill tone={TONE[data.status]}>{MEETING_STATUS[data.status]}</Pill>
        {editable && (
          <button
            type="button"
            className="secondary-button"
            disabled={busy}
            onClick={() =>
              confirmRun(
                'Apagar esta reunião e a sua ata?',
                async () => {
                  await connectors.deleteMeeting(id);
                  await onDeleted();
                },
                'Não foi possível apagar.',
              )
            }
          >
            Apagar
          </button>
        )}
      </div>
      <Alert message={error} />
      {data.error && <p className="workflow-alert">{data.error}</p>}
      {data.status !== 'completed' && !data.error && (
        <p className="kos-muted">
          A ata aparece aqui quando a transcrição terminar.
        </p>
      )}
      {data.summary && (
        <>
          <h3>Resumo</h3>
          <p className="kos-pre">{data.summary}</p>
        </>
      )}
      {data.decisions.length > 0 && (
        <>
          <h3>Decisões</h3>
          <ul>
            {data.decisions.map((d, i) => (
              <li key={i}>{d}</li>
            ))}
          </ul>
        </>
      )}
      {data.action_items.length > 0 && (
        <>
          <h3>Próximos passos</h3>
          <ul className="kos-list">
            {data.action_items.map((item, index) => (
              <li key={index}>
                <label className="kos-row">
                  {editable && (
                    <input
                      type="checkbox"
                      checked={picked.includes(index)}
                      onChange={(e) =>
                        setPicked(
                          e.target.checked
                            ? [...picked, index]
                            : picked.filter((p) => p !== index),
                        )
                      }
                    />
                  )}
                  <span>
                    {item.title}
                    {item.owner ? ` — ${item.owner}` : ''}
                    {item.due ? ` (até ${item.due})` : ''}
                  </span>
                </label>
              </li>
            ))}
          </ul>
          {editable && (
            <button
              type="button"
              disabled={busy || picked.length === 0}
              onClick={() =>
                run(async () => {
                  const r = await connectors.meetingTasks(id, picked);
                  setCreated(r.command_ids);
                  setPicked([]);
                }, 'As tarefas não foram criadas.')
              }
            >
              Criar pedidos ao Kiko ({picked.length})
            </button>
          )}
          {created.length > 0 && (
            <p>
              Pedidos criados:{' '}
              {created.map((c, i) => (
                <Link key={c} href={`/dashboard/commands/${c}`}>
                  {i ? ', ' : ''}#{i + 1}
                </Link>
              ))}
            </p>
          )}
        </>
      )}
      {data.transcript && (
        <details>
          <summary>Transcrição completa</summary>
          <p className="kos-pre">{data.transcript}</p>
        </details>
      )}
    </section>
  );
}

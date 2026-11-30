'use client';

import Link from 'next/link';
import { useCallback, useEffect, useState } from 'react';

import { failureMessage } from '../lib/api-messages';
import {
  IMPORTANCE,
  productivity,
  type TodayPlan,
} from '../lib/productivity-client';

const time = (value: string | null) =>
  value
    ? new Date(value).toLocaleString('pt-PT', {
        day: '2-digit',
        month: '2-digit',
        hour: '2-digit',
        minute: '2-digit',
      })
    : '';

function inOneHour() {
  const date = new Date(new Date().getTime() + 60 * 60 * 1000);
  const pad = (value: number) => String(value).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

/** "Hoje": the day's plan from tasks, reminders, follow-ups, content, email and approvals. */
export function TodayPanel({ editable }: { editable: boolean }) {
  const [plan, setPlan] = useState<TodayPlan | null>(null);
  const [error, setError] = useState('');
  const [title, setTitle] = useState('');
  const [when, setWhen] = useState(inOneHour);
  const [notice, setNotice] = useState('');

  const refresh = useCallback(async () => {
    try {
      setPlan(await productivity.today());
    } catch (failure) {
      setError(failureMessage(failure, 'Não foi possível carregar o dia.'));
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  if (!plan) return error ? <p className="workflow-alert">{error}</p> : null;

  const approvals =
    plan.approvals.tasks + plan.approvals.publications + plan.approvals.ads;
  const empty =
    plan.tasks.length +
      plan.reminders.length +
      plan.follow_ups.length +
      plan.content.length +
      plan.emails_to_answer.length +
      approvals ===
    0;

  return (
    <section
      className="workflow-panel today-panel"
      aria-labelledby="today-title"
    >
      <div className="workflow-panel__heading">
        <div>
          <p className="eyebrow">
            {new Date(plan.date).toLocaleDateString('pt-PT', {
              weekday: 'long',
              day: 'numeric',
              month: 'long',
            })}
          </p>
          <h2 id="today-title">O seu dia</h2>
        </div>
        {approvals > 0 && (
          <Link className="today-badge" href="/dashboard/approvals">
            {approvals} aprovação(ões) à espera
          </Link>
        )}
      </div>
      {error && <p className="workflow-alert">{error}</p>}
      {empty && (
        <p className="empty-state">Nada marcado para hoje. Bom trabalho.</p>
      )}
      <div className="today-grid">
        {plan.tasks.length > 0 && (
          <article>
            <h3>Tarefas com prazo</h3>
            <ul>
              {plan.tasks.map((task) => (
                <li key={task.id} className={task.overdue ? 'is-overdue' : ''}>
                  <Link href={`/dashboard/tasks/${task.id}`}>{task.title}</Link>
                  <span>
                    {task.overdue ? 'em atraso · ' : ''}
                    {time(task.due_at)}
                  </span>
                </li>
              ))}
            </ul>
          </article>
        )}
        {plan.emails_to_answer.length > 0 && (
          <article>
            <h3>Emails por responder ({plan.emails_to_answer_total})</h3>
            <ul>
              {plan.emails_to_answer.map((email) => (
                <li key={email.id}>
                  <Link href="/dashboard/email">{email.subject}</Link>
                  <span>
                    {IMPORTANCE[email.importance]} · {email.sender}
                  </span>
                </li>
              ))}
            </ul>
          </article>
        )}
        {plan.follow_ups.length > 0 && (
          <article>
            <h3>Follow-ups comerciais</h3>
            <ul>
              {plan.follow_ups.map((item) => (
                <li key={item.id}>
                  <Link href="/dashboard/crm">{item.title}</Link>
                  <span>
                    {item.kind === 'proposal' ? 'proposta' : 'oportunidade'} ·{' '}
                    {time(item.due_at)}
                  </span>
                </li>
              ))}
            </ul>
          </article>
        )}
        {plan.content.length > 0 && (
          <article>
            <h3>Conteúdos agendados</h3>
            <ul>
              {plan.content.map((item) => (
                <li key={item.id}>
                  <Link href="/dashboard/marketing/autopilot">
                    {item.title}
                  </Link>
                  <span>{time(item.scheduled_for)}</span>
                </li>
              ))}
            </ul>
          </article>
        )}
        <article>
          <h3>Lembretes</h3>
          <ul>
            {plan.reminders.map((reminder) => (
              <li
                key={reminder.id}
                className={reminder.overdue ? 'is-overdue' : ''}
              >
                <span>
                  <strong>{reminder.title}</strong> · {time(reminder.remind_at)}
                </span>
                {editable && (
                  <button
                    type="button"
                    className="secondary-button"
                    onClick={async () => {
                      await productivity.closeReminder(reminder.id, 'done');
                      await refresh();
                    }}
                  >
                    Feito
                  </button>
                )}
              </li>
            ))}
          </ul>
          {notice && (
            <p role="status" className="autopilot-meta">
              {notice}
            </p>
          )}
          {plan.reminders.length === 0 && (
            <p className="autopilot-meta">Sem lembretes para hoje.</p>
          )}
          {editable && (
            <form
              className="workflow-form autopilot-inline"
              onSubmit={async (event) => {
                event.preventDefault();
                setError('');
                try {
                  await productivity.addReminder(
                    title,
                    new Date(when).toISOString(),
                  );
                  setNotice(
                    `Lembrete “${title}” marcado para ${new Date(when).toLocaleString('pt-PT')}.`,
                  );
                  setTitle('');
                  await refresh();
                } catch (failure) {
                  setError(
                    failureMessage(failure, 'O lembrete não foi criado.'),
                  );
                }
              }}
            >
              <label>
                Novo lembrete
                <input
                  required
                  maxLength={255}
                  value={title}
                  onChange={(event) => setTitle(event.target.value)}
                />
              </label>
              <label>
                Quando
                <input
                  type="datetime-local"
                  required
                  value={when}
                  onChange={(event) => setWhen(event.target.value)}
                />
              </label>
              <button>Lembrar-me</button>
            </form>
          )}
        </article>
      </div>
    </section>
  );
}

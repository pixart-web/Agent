'use client';

import { type ReactNode, useCallback, useEffect, useState } from 'react';

import { failureMessage } from '../../lib/api-messages';
import { confirmAction } from '../../lib/confirm';
import type { Job } from '../../lib/autopilot-client';

/** A job id the API just queued, ready for `useAutopilotJob().start`. */
export const queuedJob = (id: string): Job =>
  ({ id, status: 'queued' }) as unknown as Job;

/** Loads data once the user is known and exposes `reload` plus a Portuguese error line. */
export function useLoad<T>(load: () => Promise<T>, enabled = true) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState('');
  const reload = useCallback(async () => {
    try {
      setData(await load());
      setError('');
    } catch (failure) {
      setError(failureMessage(failure, 'Não foi possível carregar.'));
    }
  }, [load]);
  useEffect(() => {
    if (enabled) void reload();
  }, [enabled, reload]);
  return { data, error, setError, reload };
}

/** Runs an action and reports failures in Portuguese. */
export function useAction(setError: (message: string) => void) {
  const [busy, setBusy] = useState(false);
  const run = useCallback(
    async (action: () => Promise<unknown>, context: string) => {
      setBusy(true);
      setError('');
      try {
        await action();
        return true;
      } catch (failure) {
        setError(failureMessage(failure, context));
        return false;
      } finally {
        setBusy(false);
      }
    },
    [setError],
  );
  /** Asks first (native dialog on the desktop app), then runs. */
  const confirmRun = useCallback(
    async (message: string, action: () => Promise<unknown>, context: string) =>
      (await confirmAction(message)) ? run(action, context) : false,
    [run],
  );
  return { busy, run, confirmRun };
}

export function Tabs<T extends string>({
  tabs,
  value,
  onChange,
  label,
}: {
  tabs: readonly { id: T; label: string }[];
  value: T;
  onChange: (value: T) => void;
  label: string;
}) {
  return (
    <div className="autopilot-tabs" role="tablist" aria-label={label}>
      {tabs.map((item) => (
        <button
          key={item.id}
          role="tab"
          type="button"
          id={`tab-${item.id}`}
          aria-selected={value === item.id}
          aria-controls={`panel-${item.id}`}
          className={value === item.id ? 'is-active' : ''}
          onClick={() => onChange(item.id)}
        >
          {item.label}
        </button>
      ))}
    </div>
  );
}

export function TabPanel({
  id,
  children,
}: {
  id: string;
  children: ReactNode;
}) {
  return (
    <div
      role="tabpanel"
      id={`panel-${id}`}
      aria-labelledby={`tab-${id}`}
      className="autopilot-panel"
    >
      {children}
    </div>
  );
}

export function Kpis({ items }: { items: [string, ReactNode][] }) {
  return (
    <div className="autopilot-kpis">
      {items.map(([title, value]) => (
        <article key={title}>
          <p className="eyebrow">{title}</p>
          <strong>{value}</strong>
        </article>
      ))}
    </div>
  );
}

export function Pill({
  tone,
  children,
}: {
  tone: string;
  children: ReactNode;
}) {
  return <span className={`kos-pill kos-pill--${tone}`}>{children}</span>;
}

export function Table({
  label,
  head,
  children,
}: {
  label: string;
  head: string[];
  children: ReactNode;
}) {
  return (
    <div className="table-scroll" role="region" aria-label={label} tabIndex={0}>
      <table className="autopilot-table">
        <thead>
          <tr>
            {head.map((title) => (
              <th key={title}>{title}</th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

export function Alert({ message }: { message: string }) {
  return message ? (
    <p className="workflow-alert" role="alert">
      {message}
    </p>
  ) : null;
}

/** Shows a one-time secret (SSO client secret, webhook signing secret) with a copy button. */
export function SecretOnce({
  title,
  value,
  onClose,
}: {
  title: string;
  value: string;
  onClose: () => void;
}) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="autopilot-notice kos-secret" role="status">
      <strong>{title}</strong>
      <p>Guarda-o agora: por segurança, não volta a ser mostrado.</p>
      <code>{value}</code>
      <div className="kos-row">
        <button
          type="button"
          onClick={async () => {
            try {
              await navigator.clipboard.writeText(value);
              setCopied(true);
            } catch {
              setCopied(false);
            }
          }}
        >
          {copied ? 'Copiado' : 'Copiar'}
        </button>
        <button type="button" className="secondary-button" onClick={onClose}>
          Já guardei
        </button>
      </div>
    </div>
  );
}

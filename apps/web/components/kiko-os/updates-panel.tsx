'use client';

import { useEffect, useState } from 'react';

import { apiCall } from '../../lib/api-call';
import { failureMessage } from '../../lib/api-messages';
import { getAppInfo, openExternal } from '../../lib/desktop-bridge';
import { isDesktop } from '../../lib/platform';

type UpdateInfo = {
  configured: boolean;
  available: boolean;
  current: string;
  latest?: string | null;
  notes?: string;
  download_url?: string | null;
  error?: boolean;
};

/** "Procurar atualizações": asks the Kiko server's update channel; never installs by itself. */
export function UpdatesPanel() {
  const [version, setVersion] = useState('');
  const [info, setInfo] = useState<UpdateInfo | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (isDesktop)
      getAppInfo()
        .then((app) => setVersion(app.version))
        .catch(() => undefined);
  }, []);

  if (!isDesktop) return null;

  async function check() {
    setBusy(true);
    setError('');
    try {
      setInfo(
        await apiCall<UpdateInfo>(
          `/desktop/update?current=${encodeURIComponent(version)}`,
        ),
      );
    } catch (failure) {
      setError(
        failureMessage(failure, 'Não foi possível procurar atualizações.'),
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="workflow-panel" id="updates">
      <h2>Atualizações</h2>
      <p>Versão instalada: {version || '—'}</p>
      <button type="button" disabled={busy || !version} onClick={check}>
        {busy ? 'A procurar…' : 'Procurar atualizações'}
      </button>
      {info && !info.configured && (
        <p className="kos-muted">
          Este servidor Kiko ainda não tem um canal de atualizações configurado
          (DESKTOP_UPDATE_MANIFEST).
        </p>
      )}
      {info?.error && (
        <p className="workflow-alert">O canal de atualizações não respondeu.</p>
      )}
      {info?.configured && !info.error && !info.available && (
        <p>O Kiko está atualizado.</p>
      )}
      {info?.available && (
        <div className="autopilot-notice">
          <strong>Nova versão {info.latest} disponível.</strong>
          {info.notes && <p className="kos-pre">{info.notes}</p>}
          {info.download_url && (
            <button
              type="button"
              onClick={() => void openExternal(info.download_url!)}
            >
              Descarregar
            </button>
          )}
          <p className="kos-muted">
            Depois de descarregar, fecha o Kiko, abre o DMG e arrasta o Kiko
            para Aplicações (substituir).
          </p>
        </div>
      )}
      {error && <p className="workflow-alert">{error}</p>}
    </section>
  );
}

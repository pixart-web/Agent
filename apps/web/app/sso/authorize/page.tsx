'use client';

import { useEffect, useState } from 'react';

import { failureMessage } from '../../../lib/api-messages';
import { getCurrentUser } from '../../../lib/auth-client';
import { ecosystem } from '../../../lib/business-client';

type Request = Record<
  | 'client_id'
  | 'redirect_uri'
  | 'scope'
  | 'state'
  | 'nonce'
  | 'code_challenge'
  | 'code_challenge_method',
  string | null
>;

function readRequest(): Request {
  const query = new URLSearchParams(window.location.search);
  return {
    client_id: query.get('client_id'),
    redirect_uri: query.get('redirect_uri'),
    scope: query.get('scope') || 'openid profile email',
    state: query.get('state'),
    nonce: query.get('nonce'),
    code_challenge: query.get('code_challenge'),
    code_challenge_method: query.get('code_challenge_method'),
  };
}

/** OpenID Connect consent: a Pixart app asks to sign the person in with their Kiko account. */
export default function SsoAuthorizePage() {
  const [request, setRequest] = useState<Request | null>(null);
  const [app, setApp] = useState<{ name: string; email: string } | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const value = readRequest();
    setRequest(value);
    if (
      !value.client_id ||
      !value.redirect_uri ||
      value.code_challenge_method !== 'S256' ||
      !value.code_challenge
    ) {
      setError(
        'Pedido de início de sessão inválido (falta client_id, redirect_uri ou PKCE S256).',
      );
      return;
    }
    void (async () => {
      const user = await getCurrentUser().catch(() => null);
      if (!user) {
        const next = window.location.pathname + window.location.search;
        window.location.replace(`/login?next=${encodeURIComponent(next)}`);
        return;
      }
      try {
        const info = await ecosystem.consent(
          value.client_id!,
          value.redirect_uri!,
        );
        setApp({ name: info.name, email: info.email });
      } catch (failure) {
        setError(
          failureMessage(
            failure,
            'Esta aplicação não está autorizada a usar o login Kiko.',
          ),
        );
      }
    })();
  }, []);

  async function allow() {
    if (!request) return;
    setBusy(true);
    try {
      const result = await ecosystem.authorize(request);
      window.location.assign(result.redirect_to);
    } catch (failure) {
      setError(
        failureMessage(
          failure,
          'Não foi possível concluir o início de sessão.',
        ),
      );
      setBusy(false);
    }
  }

  function deny() {
    // Only after the API confirmed this redirect URI is registered for the app (no open redirect).
    if (!request?.redirect_uri || !app) return;
    const target = new URL(request.redirect_uri);
    target.searchParams.set('error', 'access_denied');
    if (request.state) target.searchParams.set('state', request.state);
    window.location.assign(target.toString());
  }

  return (
    <main className="workflow-panel kos-consent">
      <p className="eyebrow">Login com o Kiko</p>
      {error && (
        <p className="workflow-alert" role="alert">
          {error}
        </p>
      )}
      {!error && !app && <p>A verificar o pedido…</p>}
      {app && (
        <>
          <h1>Entrar em {app.name}?</h1>
          <p>
            <strong>{app.name}</strong> vai receber o teu nome, o teu email (
            {app.email}) e o workspace ativo. Não recebe a tua palavra-passe nem
            acesso aos dados do Kiko.
          </p>
          <div className="kos-row">
            <button type="button" disabled={busy} onClick={allow}>
              Continuar
            </button>
            <button
              type="button"
              className="secondary-button"
              disabled={busy}
              onClick={deny}
            >
              Cancelar
            </button>
          </div>
        </>
      )}
    </main>
  );
}

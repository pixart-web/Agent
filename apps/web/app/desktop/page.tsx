'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useEffect, useState } from 'react';

import { getCurrentUser } from '../../lib/auth-client';
import {
  bringUpLocalEngine,
  DesktopConnectionError,
  getAppInfo,
  type DesktopAppInfo,
  type LocalEngineStatus,
} from '../../lib/desktop-bridge';
import { lastRoute } from '../../lib/desktop-routes';
import { isDesktop } from '../../lib/platform';
import { KikoLogo } from '../../components/kiko/kiko-logo';

type LaunchState =
  | { status: 'starting'; engine?: boolean }
  | { status: 'unreachable'; info: DesktopAppInfo | null; detail: string };

/** What went wrong with the services on this Mac, in words the person can act on. */
function engineProblem(engine: LocalEngineStatus | null): string | null {
  if (engine?.state === 'disk_missing') {
    return `O Kiko está guardado no disco «${engine.disk}», que não está ligado. Liga o disco e tenta de novo.`;
  }
  if (engine?.state === 'failed') {
    return `O Kiko não conseguiu ligar os serviços neste Mac. ${engine.detail}`.trim();
  }
  return null;
}

/** Desktop entry point: restore the session (if any) and open the last screen. */
export default function DesktopLaunchPage() {
  const router = useRouter();
  const [state, setState] = useState<LaunchState>({ status: 'starting' });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!isDesktop) {
      router.replace('/');
      return;
    }
    let active = true;
    void (async () => {
      let info: DesktopAppInfo | null = null;
      try {
        info = await getAppInfo();
        const user = await getCurrentUser().catch(async (error: unknown) => {
          const offline =
            error instanceof DesktopConnectionError &&
            (error.kind === 'offline' || error.kind === 'timeout');
          if (!offline) throw error;
          const engine = await bringUpLocalEngine(() => {
            if (active) setState({ status: 'starting', engine: true });
          });
          if (engine) throw new Error(engineProblem(engine) ?? error.message);
          return getCurrentUser();
        });
        if (!active) return;
        if (!user) {
          router.replace('/login/');
        } else if (!user.onboarding_completed_at) {
          router.replace('/onboarding/');
        } else {
          router.replace(lastRoute() ?? '/dashboard/');
        }
      } catch (error) {
        if (!active) return;
        setState({
          status: 'unreachable',
          info,
          detail:
            error instanceof Error
              ? error.message
              : 'Não foi possível contactar o servidor Kiko.',
        });
      }
    })();
    return () => {
      active = false;
    };
  }, [attempt, router]);

  if (state.status === 'starting') {
    return (
      <main className="loading-page" aria-live="polite">
        {state.engine
          ? 'A ligar o Kiko neste Mac… Demora cerca de meio minuto.'
          : 'A abrir o Kiko…'}
      </main>
    );
  }

  return (
    <main className="auth-page">
      <section className="auth-card" aria-labelledby="offline-title">
        <KikoLogo />
        <p className="eyebrow">Ligação</p>
        <h1 id="offline-title" className="auth-title">
          O Kiko não conseguiu abrir
        </h1>
        <p className="auth-intro">{state.detail}</p>
        {state.info ? (
          <p className="form-hint">Servidor: {state.info.apiBaseUrl}</p>
        ) : null}
        <div className="auth-form">
          <button
            className="primary-button"
            type="button"
            onClick={() => {
              setState({ status: 'starting' });
              setAttempt((value) => value + 1);
            }}
          >
            Tentar de novo
          </button>
          <Link className="secondary-button" href="/desktop/connection/">
            Mudar de servidor
          </Link>
        </div>
      </section>
    </main>
  );
}

'use client';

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
  type CloudFile,
  type ConnectorAccount,
  type ConnectorProvider,
  connectors,
  FIELD_LABELS,
  PROVIDER_LABELS,
  type WhatsAppMessage,
} from '../../../lib/business-client';
import { useAuthenticatedUser } from '../../../lib/use-authenticated-user';
import { useAutopilotJob } from '../../../lib/use-autopilot-job';
import { canEdit, useWorkspaceAccess } from '../../../lib/workspace-access';

const DESCRIPTIONS: Record<ConnectorProvider, string> = {
  whatsapp:
    'Receber mensagens de clientes como pedidos de suporte, responder e enviar alertas (WhatsApp Cloud API).',
  invoicexpress: 'Emissão de faturas certificadas (AT) pela InvoiceXpress.',
  moloni: 'Emissão de faturas certificadas (AT) pelo Moloni.',
  vendus: 'Emissão de faturas certificadas (AT) pelo Vendus.',
  wordpress:
    'Ler e criar rascunhos de artigos, verificar SEO, ver encomendas e stock do WooCommerce.',
  google_drive: 'Importar documentos do Google Drive para o Conhecimento.',
  onedrive: 'Importar documentos do OneDrive para o Conhecimento.',
  dropbox: 'Importar documentos da Dropbox para o Conhecimento.',
};

const NEEDS_URL: ConnectorProvider[] = ['wordpress'];

export default function ConnectorsPage() {
  const { user, loading } = useAuthenticatedUser();
  const { role } = useWorkspaceAccess();
  const load = useCallback(() => connectors.list(), []);
  const { data, error, setError, reload } = useLoad(load, Boolean(user));
  const { busy, run, confirmRun } = useAction(setError);
  const [provider, setProvider] = useState<ConnectorProvider>('whatsapp');
  const [form, setForm] = useState({
    name: '',
    mode: 'simulation',
    base_url: '',
  });
  const [fields, setFields] = useState<Record<string, string>>({});
  const [open, setOpen] = useState<string | null>(null);
  const [microsoft, setMicrosoft] = useState<{ enabled: boolean } | null>(null);
  const [microsoftLinked, setMicrosoftLinked] = useState(false);

  useEffect(() => {
    if (user)
      connectors
        .microsoftStatus()
        .then(setMicrosoft)
        .catch(() => undefined);
    setMicrosoftLinked(window.location.search.includes('microsoft=connected'));
  }, [user]);

  if (loading || !user)
    return <main className="loading-page">A carregar conectores…</main>;
  const editable = canEdit(role);
  const manage = Boolean(data?.can_manage);
  const needs = data?.requirements[provider] || {
    credentials: [],
    settings: [],
  };

  return (
    <main>
      <DashboardNav user={user} />
      <section className="section-heading">
        <div>
          <p className="eyebrow">Conectores</p>
          <h1>Ligar o Kiko às ferramentas da Pixart e dos clientes</h1>
          <p>
            Cada conector pode ficar em <strong>simulação</strong> (testar o
            fluxo neste computador, sem tocar no serviço real) ou em{' '}
            <strong>produção</strong> com as credenciais do serviço. As
            credenciais ficam cifradas e nunca voltam a ser mostradas.
          </p>
        </div>
      </section>
      <Alert message={error} />

      <OcrCard editable={editable} />

      <section className="workflow-panel">
        <h2>Microsoft 365</h2>
        <p>
          Email Outlook, calendário e OneDrive com a conta Microsoft da Pixart.
        </p>
        {microsoftLinked && (
          <p className="autopilot-notice">
            Conta Microsoft ligada com sucesso.
          </p>
        )}
        {microsoft && !microsoft.enabled && (
          <p className="autopilot-notice">
            Não configurado nesta instalação: é preciso registar uma app no
            Microsoft Entra e definir MICROSOFT_CLIENT_ID,
            MICROSOFT_CLIENT_SECRET e MICROSOFT_REDIRECT_URI no ficheiro de
            ambiente da API.
          </p>
        )}
        {microsoft?.enabled && manage && (
          <button
            type="button"
            disabled={busy}
            onClick={() =>
              run(async () => {
                const r = await connectors.microsoftConnect();
                window.location.assign(r.authorization_url);
              }, 'Não foi possível iniciar a ligação.')
            }
          >
            Ligar conta Microsoft
          </button>
        )}
      </section>

      {manage && (
        <form
          className="workflow-form"
          onSubmit={(event) => {
            event.preventDefault();
            const credentials = Object.fromEntries(
              needs.credentials
                .map((k) => [k, fields[k] || ''])
                .filter(([, v]) => v),
            );
            const settings = Object.fromEntries(
              needs.settings
                .map((k) => [k, fields[k] || ''])
                .filter(([, v]) => v),
            );
            void run(async () => {
              await connectors.create({
                provider,
                name: form.name,
                mode: form.mode,
                base_url: form.base_url,
                credentials,
                settings,
              });
              setForm({ name: '', mode: 'simulation', base_url: '' });
              setFields({});
              await reload();
            }, 'O conector não foi criado.');
          }}
        >
          <h2>Novo conector</h2>
          <div className="kos-row">
            <label>
              Serviço
              <select
                value={provider}
                onChange={(e) => {
                  setProvider(e.target.value as ConnectorProvider);
                  setFields({});
                }}
              >
                {Object.entries(PROVIDER_LABELS).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Nome
              <input
                required
                minLength={2}
                value={form.name}
                placeholder={PROVIDER_LABELS[provider]}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
              />
            </label>
            <label>
              Modo
              <select
                value={form.mode}
                onChange={(e) => setForm({ ...form, mode: e.target.value })}
              >
                <option value="simulation">Simulação</option>
                <option value="live">Produção</option>
              </select>
            </label>
            {NEEDS_URL.includes(provider) && (
              <label>
                Endereço do site
                <input
                  type="url"
                  required={form.mode === 'live'}
                  value={form.base_url}
                  placeholder="https://www.cliente.pt"
                  onChange={(e) =>
                    setForm({ ...form, base_url: e.target.value })
                  }
                />
              </label>
            )}
          </div>
          <p className="kos-muted">{DESCRIPTIONS[provider]}</p>
          {form.mode === 'live' && (
            <div className="kos-row">
              {[...needs.settings, ...needs.credentials].map((key) => (
                <label key={key}>
                  {FIELD_LABELS[key] || key}
                  <input
                    required
                    autoComplete="off"
                    type={needs.credentials.includes(key) ? 'password' : 'text'}
                    value={fields[key] || ''}
                    onChange={(e) =>
                      setFields({ ...fields, [key]: e.target.value })
                    }
                  />
                </label>
              ))}
            </div>
          )}
          <button disabled={busy}>Adicionar conector</button>
        </form>
      )}

      <section className="workflow-panel">
        <h2>Conectores ligados</h2>
        {data?.accounts.length === 0 && (
          <p className="empty-state">Ainda não há conectores.</p>
        )}
        <div className="kos-cards">
          {data?.accounts.map((account) => (
            <article className="kos-card" key={account.id}>
              <div className="kos-row">
                <Pill
                  tone={
                    account.status === 'connected'
                      ? 'good'
                      : account.status === 'error'
                        ? 'bad'
                        : 'warn'
                  }
                >
                  {account.status === 'connected'
                    ? 'Ligado'
                    : account.status === 'error'
                      ? 'Erro'
                      : 'Desligado'}
                </Pill>
                <Pill tone={account.mode === 'live' ? 'info' : 'warn'}>
                  {account.mode === 'live' ? 'Produção' : 'Simulação'}
                </Pill>
              </div>
              <h3>{account.name}</h3>
              <p className="kos-muted">
                {PROVIDER_LABELS[account.provider]}
                {account.base_url ? ` · ${account.base_url}` : ''}
              </p>
              {account.last_error && (
                <p className="workflow-alert">{account.last_error}</p>
              )}
              {account.provider === 'whatsapp' &&
                account.mode === 'live' &&
                data && (
                  <WhatsAppSetup
                    account={account}
                    webhookBase={
                      data.webhook_base_url ||
                      data.public_api_url.replace(/\/$/, '')
                    }
                    manage={manage}
                    onActivated={reload}
                  />
                )}
              <div className="kos-row">
                {(account.provider === 'whatsapp' ||
                  ['google_drive', 'onedrive', 'dropbox'].includes(
                    account.provider,
                  )) && (
                  <button
                    type="button"
                    onClick={() =>
                      setOpen(open === account.id ? null : account.id)
                    }
                  >
                    {open === account.id
                      ? 'Fechar'
                      : account.provider === 'whatsapp'
                        ? 'Conversas'
                        : 'Procurar ficheiros'}
                  </button>
                )}
                {manage && (
                  <>
                    <button
                      type="button"
                      className="secondary-button"
                      disabled={busy}
                      onClick={() =>
                        run(async () => {
                          await connectors.update(account.id, {
                            mode:
                              account.mode === 'live' ? 'simulation' : 'live',
                          });
                          await reload();
                        }, 'Não foi possível mudar o modo (em produção são precisas as credenciais).')
                      }
                    >
                      {account.mode === 'live'
                        ? 'Passar a simulação'
                        : 'Passar a produção'}
                    </button>
                    <button
                      type="button"
                      className="secondary-button"
                      disabled={busy}
                      onClick={() =>
                        confirmRun(
                          `Remover o conector «${account.name}»? As credenciais guardadas são apagadas.`,
                          async () => {
                            await connectors.remove(account.id);
                            await reload();
                          },
                          'Não foi possível remover.',
                        )
                      }
                    >
                      Remover
                    </button>
                  </>
                )}
              </div>
            </article>
          ))}
        </div>
      </section>
      {open &&
        data &&
        (() => {
          const account = data.accounts.find((a) => a.id === open);
          if (!account) return null;
          return account.provider === 'whatsapp' ? (
            <WhatsAppInbox
              key={account.id}
              account={account}
              editable={editable}
              manage={manage}
            />
          ) : (
            <FileBrowser
              key={account.id}
              account={account}
              editable={editable}
            />
          );
        })()}
    </main>
  );
}

function OcrCard({ editable }: { editable: boolean }) {
  const [error, setError] = useState('');
  const { busy, run, confirmRun } = useAction(setError);
  const { busy: reading, start, job } = useAutopilotJob();
  const [file, setFile] = useState<File | null>(null);
  if (!editable) return null;
  return (
    <section className="workflow-panel">
      <h2>Digitalizar documentos (OCR local)</h2>
      <p>
        PDF digitalizado ou fotografia (PNG, JPG, WEBP) até 25 MB. O texto é
        extraído neste computador e fica como rascunho no Conhecimento, para
        reveres antes de aprovar.
      </p>
      <form
        className="workflow-form autopilot-inline"
        onSubmit={(event) => {
          event.preventDefault();
          if (!file) return;
          void run(async () => {
            const r = await connectors.ocr(file);
            start(queuedJob(r.job_id));
            (event.target as HTMLFormElement).reset();
            setFile(null);
          }, 'O documento não foi enviado.');
        }}
      >
        <label>
          Documento
          <input
            required
            type="file"
            accept=".pdf,.png,.jpg,.jpeg,.webp"
            onChange={(e) => setFile(e.target.files?.[0] || null)}
          />
        </label>
        <button disabled={busy || reading}>
          {reading ? 'A ler o documento…' : 'Extrair texto'}
        </button>
      </form>
      {job?.status === 'completed' && (
        <p>
          Texto extraído. Revê-o em{' '}
          <a href="/dashboard/knowledge">Conhecimento</a> (rascunhos).
        </p>
      )}
      {job?.status === 'failed' && (
        <p className="workflow-alert">O OCR falhou: {job.error}</p>
      )}
      <Alert message={error} />
    </section>
  );
}

function WhatsAppSetup({
  account,
  webhookBase,
  manage,
  onActivated,
}: {
  account: ConnectorAccount;
  webhookBase: string;
  manage: boolean;
  onActivated: () => Promise<unknown> | void;
}) {
  const [opened, setOpened] = useState(false);
  const [pin, setPin] = useState('');
  const [wabaId, setWabaId] = useState('');
  const [error, setError] = useState('');
  const { busy, run } = useAction(setError);
  const settings = account.settings as Record<string, string | undefined>;
  const url = `${webhookBase}/api/v1/hooks/whatsapp/${account.id}`;
  const publicUrl = url.startsWith('https://');
  return (
    <div className="kos-whatsapp-setup">
      <p className="kos-muted">
        Callback URL para a Meta (WhatsApp → Configuração → Webhook):
      </p>
      <code className="kos-copy">{url}</code>
      {!publicUrl && (
        <p className="autopilot-notice">
          Este endereço só funciona neste computador. Para a Meta conseguir
          entregar mensagens, inicie o túnel de teste no Terminal:{' '}
          <code>scripts/local/kiko-local.sh start tunnel</code> e atualize esta
          página.
        </p>
      )}
      {settings.activated_at ? (
        <p className="kos-muted">
          Número ativo: <strong>{settings.display_phone_number}</strong>
          {settings.verified_name ? ` (${settings.verified_name})` : ''} ·
          ativado em {when(settings.activated_at)}
        </p>
      ) : (
        <p className="kos-muted">Número ainda não ativado no Kiko.</p>
      )}
      {manage && !opened && (
        <button
          type="button"
          className="secondary-button"
          onClick={() => setOpened(true)}
        >
          {settings.activated_at ? 'Ativar de novo' : 'Ativar número'}
        </button>
      )}
      {manage && opened && (
        <form
          className="workflow-form autopilot-inline"
          onSubmit={(event) => {
            event.preventDefault();
            void run(async () => {
              await connectors.whatsappActivate(account.id, pin, wabaId);
              setPin('');
              setOpened(false);
              await onActivated();
            }, 'O número não foi ativado.');
          }}
        >
          <p className="kos-muted">
            Regista o número na API do WhatsApp e liga a conta WhatsApp Business
            a esta app, para a Meta entregar as mensagens ao Kiko. O PIN passa a
            ser o PIN de verificação em dois passos do número: guarde-o, o Kiko
            não o guarda.
          </p>
          <div className="kos-row">
            <label>
              PIN (6 algarismos)
              <input
                required
                type="password"
                inputMode="numeric"
                autoComplete="off"
                pattern="[0-9]{6}"
                maxLength={6}
                value={pin}
                onChange={(e) => setPin(e.target.value.replace(/\D/g, ''))}
              />
            </label>
            <label>
              ID da conta WhatsApp Business (opcional)
              <input
                inputMode="numeric"
                autoComplete="off"
                pattern="[0-9]{5,32}"
                value={wabaId}
                placeholder={
                  settings.business_account_id || 'descoberto pelo token'
                }
                onChange={(e) => setWabaId(e.target.value.replace(/\D/g, ''))}
              />
            </label>
          </div>
          <div className="kos-row">
            <button disabled={busy || pin.length !== 6}>
              {busy ? 'A ativar…' : 'Ativar'}
            </button>
            <button
              type="button"
              className="secondary-button"
              onClick={() => setOpened(false)}
            >
              Cancelar
            </button>
          </div>
        </form>
      )}
      <Alert message={error} />
    </div>
  );
}

function WhatsAppInbox({
  account,
  editable,
  manage,
}: {
  account: ConnectorAccount;
  editable: boolean;
  manage: boolean;
}) {
  const loadThreads = useCallback(
    () => connectors.whatsappThreads(account.id),
    [account.id],
  );
  const threads = useLoad(loadThreads);
  const [number, setNumber] = useState('');
  const [messages, setMessages] = useState<WhatsAppMessage[]>([]);
  const [body, setBody] = useState('');
  const { busy, run, confirmRun } = useAction(threads.setError);

  const openThread = useCallback(
    async (value: string) => {
      setNumber(value);
      setMessages(await connectors.whatsappConversation(account.id, value));
    },
    [account.id],
  );

  return (
    <section className="workflow-panel">
      <h2>WhatsApp — {account.name}</h2>
      {account.mode === 'simulation' && (
        <p className="autopilot-notice">
          Simulação: as mensagens enviadas não saem deste computador. Usa
          «Simular mensagem recebida» para testar como um cliente — vira um
          pedido de suporte.
        </p>
      )}
      <Alert message={threads.error} />
      <div className="kos-split">
        <div>
          <ul className="kos-list">
            {threads.data?.map((t) => (
              <li key={t.number}>
                <button
                  type="button"
                  className="kos-link"
                  aria-current={t.number === number}
                  onClick={() =>
                    run(() => openThread(t.number), 'Não foi possível abrir.')
                  }
                >
                  <strong>+{t.number.replace(/^\+/, '')}</strong>
                  <div className="kos-muted">
                    {t.messages} mensagens · {when(t.last_at)}
                  </div>
                </button>
              </li>
            ))}
          </ul>
          {threads.data?.length === 0 && (
            <p className="empty-state">Sem conversas.</p>
          )}
          <label>
            Número (com indicativo)
            <input
              value={number}
              placeholder="351912345678"
              onChange={(e) => setNumber(e.target.value.replace(/[^\d+]/g, ''))}
            />
          </label>
        </div>
        <div>
          <div className="kos-thread">
            {messages.map((m) => (
              <div
                key={m.id}
                className={`kos-bubble kos-bubble--${m.direction}`}
              >
                <span className="kos-muted">
                  {m.contact_name ||
                    (m.direction === 'inbound' ? 'Cliente' : 'Pixart')}{' '}
                  · {when(m.created_at)} · {m.status}
                  {m.simulated ? ' · simulada' : ''}
                </span>
                <div>{m.body}</div>
              </div>
            ))}
          </div>
          {editable && (
            <form
              className="workflow-form"
              onSubmit={(event) => {
                event.preventDefault();
                void run(async () => {
                  await connectors.whatsappSend(account.id, number, body);
                  setBody('');
                  await openThread(number);
                  await threads.reload();
                }, 'A mensagem não foi enviada.');
              }}
            >
              <label>
                Mensagem
                <textarea
                  required
                  rows={3}
                  value={body}
                  onChange={(e) => setBody(e.target.value)}
                />
              </label>
              <div className="kos-row">
                <button disabled={busy || number.length < 8}>Enviar</button>
                {manage && account.mode === 'simulation' && (
                  <button
                    type="button"
                    className="secondary-button"
                    disabled={busy || number.length < 8 || !body}
                    onClick={() =>
                      run(async () => {
                        await connectors.whatsappSimulate(
                          account.id,
                          number,
                          body,
                        );
                        setBody('');
                        await openThread(number);
                        await threads.reload();
                      }, 'A simulação falhou.')
                    }
                  >
                    Simular mensagem recebida
                  </button>
                )}
              </div>
            </form>
          )}
        </div>
      </div>
    </section>
  );
}

function FileBrowser({
  account,
  editable,
}: {
  account: ConnectorAccount;
  editable: boolean;
}) {
  const [path, setPath] = useState<{ id?: string; name: string }[]>([
    { name: 'Início' },
  ]);
  const folder = path[path.length - 1].id;
  const load = useCallback(
    () => connectors.files(account.id, folder),
    [account.id, folder],
  );
  const { data, error, setError } = useLoad(load, account.mode === 'live');
  const { busy, run, confirmRun } = useAction(setError);
  const [done, setDone] = useState<Record<string, string>>({});

  if (account.mode !== 'live')
    return (
      <section className="workflow-panel">
        <p className="autopilot-notice">
          Passa este conector a produção (com um token de acesso) para procurar
          e importar ficheiros.
        </p>
      </section>
    );

  const importFile = (file: CloudFile) =>
    run(async () => {
      const result = await connectors.importFile(account.id, file);
      setDone({
        ...done,
        [file.id]:
          'ocr_job_id' in result ? 'A ler com OCR…' : 'Importado como rascunho',
      });
    }, 'O ficheiro não foi importado.');

  return (
    <section className="workflow-panel">
      <h2>
        {PROVIDER_LABELS[account.provider]} — {account.name}
      </h2>
      <nav className="kos-row" aria-label="Pasta">
        {path.map((p, i) => (
          <button
            key={i}
            type="button"
            className="secondary-button"
            onClick={() => setPath(path.slice(0, i + 1))}
          >
            {p.name}
          </button>
        ))}
      </nav>
      <Alert message={error} />
      {data && (
        <table className="autopilot-table">
          <thead>
            <tr>
              <th>Nome</th>
              <th>Tamanho</th>
              <th>Alterado</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {data.map((file) => (
              <tr key={file.id}>
                <td>
                  {file.folder ? (
                    <button
                      type="button"
                      className="secondary-button"
                      onClick={() =>
                        setPath([...path, { id: file.id, name: file.name }])
                      }
                    >
                      📁 {file.name}
                    </button>
                  ) : (
                    file.name
                  )}
                </td>
                <td>
                  {file.folder
                    ? '—'
                    : `${Math.max(1, Math.round(file.size / 1024))} KB`}
                </td>
                <td>{when(file.modified)}</td>
                <td>
                  {!file.folder &&
                    editable &&
                    (done[file.id] || (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => importFile(file)}
                      >
                        Importar para o Conhecimento
                      </button>
                    ))}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

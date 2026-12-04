import { beforeEach, describe, expect, it, vi } from 'vitest';

import { MORE_NAV, PRIMARY_NAV } from '../components/dashboard-nav';
import { apiMessage } from '../lib/api-messages';
import { euro } from '../lib/api-call';
import { authFetch } from '../lib/auth-client';
import { kiko } from '../lib/autonomy-client';
import { business, connectors, ecosystem } from '../lib/business-client';

vi.mock('../lib/auth-client', () => ({ authFetch: vi.fn() }));
const mockedAuthFetch = vi.mocked(authFetch);

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });

describe('Kiko 0.7 API clients', () => {
  beforeEach(() => mockedAuthFetch.mockReset());

  it('sends JSON with a content type and decisions to the right route', async () => {
    mockedAuthFetch.mockImplementation(async () => json({ id: 's1' }));
    await kiko.decide('s1', true, 'Bom timing');
    const [path, init] = mockedAuthFetch.mock.calls[0];
    expect(path).toBe('/api/v1/kiko/suggestions/s1/decision');
    expect(init?.method).toBe('POST');
    expect(init?.headers).toEqual({ 'Content-Type': 'application/json' });
    expect(JSON.parse(String(init?.body))).toEqual({
      accept: true,
      note: 'Bom timing',
    });
  });

  it('uploads audio as multipart without forcing a JSON content type', async () => {
    mockedAuthFetch.mockImplementation(async () =>
      json({ text: 'olá', duration_seconds: 1 }),
    );
    await kiko.voice(new Blob(['x'], { type: 'audio/webm' }), false);
    const [path, init] = mockedAuthFetch.mock.calls[0];
    expect(path).toBe('/api/v1/kiko/voice');
    expect(init?.body).toBeInstanceOf(FormData);
    expect(init?.headers).toBeUndefined();
    expect((init?.body as FormData).get('create')).toBe('false');
  });

  it('returns nothing for 204 and raises Portuguese errors', async () => {
    mockedAuthFetch.mockImplementationOnce(
      async () => new Response(null, { status: 204 }),
    );
    await expect(business.deleteMonitor('m1')).resolves.toBeUndefined();
    mockedAuthFetch.mockImplementationOnce(async () =>
      json({ detail: 'Only drafts can be issued' }, 409),
    );
    await expect(business.issueInvoice('i1')).rejects.toThrow(
      'Só rascunhos podem ser emitidos.',
    );
  });

  it('encodes query values', async () => {
    mockedAuthFetch.mockImplementation(async () => json([]));
    await connectors.whatsappConversation('a1', '+351 91');
    await ecosystem.consent('app', 'https://x.pt/cb?a=1');
    expect(mockedAuthFetch.mock.calls.map(([path]) => path)).toEqual([
      '/api/v1/connectors/a1/whatsapp?number=%2B351%2091',
      '/api/v1/sso/consent?client_id=app&redirect_uri=https%3A%2F%2Fx.pt%2Fcb%3Fa%3D1',
    ]);
  });
});

describe('Kiko 0.7 screens', () => {
  it('are reachable from the navigation', () => {
    const links = [...PRIMARY_NAV, ...MORE_NAV].map((item) => item.href);
    for (const href of [
      '/dashboard/autonomy',
      '/dashboard/support',
      '/dashboard/finance',
      '/dashboard/ops',
      '/dashboard/meetings',
      '/dashboard/connectors',
      '/dashboard/ecosystem',
      '/dashboard/mobile',
    ])
      expect(links).toContain(href);
  });

  it('formats euros and translates live-mode requirements', () => {
    expect(euro('1500').replace(/\s/g, ' ')).toBe('1500,00 €');
    expect(apiMessage('Missing for live mode: api_key')).toBe(
      'Faltam dados para o modo de produção: api_key.',
    );
  });
});

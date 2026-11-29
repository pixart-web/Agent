import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  authFetch,
  clearAuthState,
  login,
  logout,
  MFA_REQUIRED_EVENT,
  verifyMfa,
  refreshAccessToken,
} from '../lib/auth-client';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('auth client', () => {
  beforeEach(() => {
    clearAuthState();
    vi.unstubAllGlobals();
  });

  it('clears the in-memory access token on logout', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        jsonResponse({
          access_token: 'memory-token',
          token_type: 'bearer',
          user: {},
        }),
      )
      .mockResolvedValueOnce(new Response(null, { status: 204 }))
      .mockResolvedValueOnce(new Response(null, { status: 200 }));
    vi.stubGlobal('fetch', fetchMock);

    await login('user@example.com', 'securePassword123');
    await logout();
    await authFetch('/health', {}, false);

    const finalHeaders = new Headers(fetchMock.mock.calls[2][1]?.headers);
    expect(finalHeaders.has('Authorization')).toBe(false);
  });

  it('returns the second-step token when the account uses MFA', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        jsonResponse({ mfa_required: true, mfa_token: 'challenge' }),
      )
      .mockResolvedValueOnce(
        jsonResponse({ access_token: 'a', token_type: 'bearer', user: {} }),
      );
    vi.stubGlobal('fetch', fetchMock);

    const result = await login('user@example.com', 'securePassword123');
    expect(result.mfaToken).toBe('challenge');
    await verifyMfa('challenge', ' 123456 ');
    expect(String(fetchMock.mock.calls[1][0])).toContain(
      '/api/v1/auth/mfa/verify',
    );
    expect(JSON.parse(String(fetchMock.mock.calls[1][1]?.body))).toEqual({
      mfa_token: 'challenge',
      code: '123456',
    });
  });

  it('reports a rejected code in Portuguese', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValue(
          jsonResponse({ detail: 'Invalid or expired verification code' }, 401),
        ),
    );
    await expect(verifyMfa('challenge', '000000')).rejects.toThrow(
      'O código de verificação é inválido ou expirou.',
    );
  });

  it('announces when the workspace requires two-factor', async () => {
    const target = new EventTarget();
    vi.stubGlobal('window', target);
    const heard: string[] = [];
    target.addEventListener(MFA_REQUIRED_EVENT, (event) =>
      heard.push(event.type),
    );
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) =>
        url.includes('/auth/refresh')
          ? jsonResponse({ access_token: 't', token_type: 'bearer' })
          : jsonResponse(
              {
                detail:
                  'Two-factor authentication is required by this workspace',
              },
              403,
            ),
      ),
    );
    const response = await authFetch('/api/v1/commands');
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(response.status).toBe(403);
    expect(heard).toEqual([MFA_REQUIRED_EVENT]);
  });

  it('does not loop after a failed refresh', async () => {
    const unauthorized = new Response(null, { status: 401 });
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(unauthorized)
      .mockResolvedValueOnce(new Response(null, { status: 401 }));
    vi.stubGlobal('fetch', fetchMock);

    const response = await authFetch('/api/v1/auth/me');

    expect(response.status).toBe(401);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it('treats an unavailable refresh API as a failed session', async () => {
    const fetchMock = vi.fn().mockRejectedValue(new TypeError('offline'));
    vi.stubGlobal('fetch', fetchMock);

    await expect(refreshAccessToken()).resolves.toBeNull();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('renews the session first when no token is in memory', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        jsonResponse({ access_token: 'fresh-token', token_type: 'bearer' }),
      )
      .mockResolvedValueOnce(jsonResponse({ id: 'user-1' }));
    vi.stubGlobal('fetch', fetchMock);

    const response = await authFetch('/api/v1/auth/me');

    expect(response.status).toBe(200);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(String(fetchMock.mock.calls[0][0])).toContain(
      '/api/v1/auth/refresh',
    );
    const headers = new Headers(fetchMock.mock.calls[1][1]?.headers);
    expect(headers.get('Authorization')).toBe('Bearer fresh-token');
  });

  it('shares one refresh request across concurrent callers', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({
        access_token: 'new-token',
        token_type: 'bearer',
      }),
    );
    vi.stubGlobal('fetch', fetchMock);

    const [first, second] = await Promise.all([
      refreshAccessToken(),
      refreshAccessToken(),
    ]);

    expect(first).toBe('new-token');
    expect(second).toBe('new-token');
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});

describe('error detail formatting', () => {
  it('formats string and validation-list details', async () => {
    const { describeErrorDetail } = await import('../lib/auth-client');
    expect(describeErrorDetail('Invalid email or password')).toBe(
      'Email ou palavra-passe incorretos.',
    );
    expect(
      describeErrorDetail([
        { loc: ['body', 'email'], msg: 'value is not a valid email address' },
      ]),
    ).toBe('Email: não é um email válido.');
    expect(describeErrorDetail([{}])).toBeNull();
    expect(describeErrorDetail(undefined)).toBeNull();
  });
});

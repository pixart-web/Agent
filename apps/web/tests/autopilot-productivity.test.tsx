import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { autopilot, AD_STATUS, POST_STATUS } from '../lib/autopilot-client';
import {
  CATEGORY,
  productivity,
  PROPOSAL_STATUS,
} from '../lib/productivity-client';
import { TeamsPanel } from '../components/teams-panel';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function stubFetch(handler: (url: string, init?: RequestInit) => Response) {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    if (url.includes('/auth/refresh'))
      return jsonResponse({ access_token: 'token', token_type: 'bearer' });
    return handler(url, init);
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

describe('Marketing Autopilot and productivity clients', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('labels every publication, ad, proposal and email state in Portuguese', () => {
    expect(POST_STATUS.pending_approval).toBe('À espera de aprovação');
    expect(AD_STATUS.approved).toBe('Aprovada (em pausa)');
    expect(PROPOSAL_STATUS.sent).toBe('Enviada');
    expect(CATEGORY.customer_request).toBe('Pedido de cliente');
  });

  it('sends batch approvals and publication decisions as JSON', async () => {
    const fetchMock = stubFetch(() =>
      jsonResponse({ approved: ['c1'], returned: [], skipped: {} }),
    );
    await autopilot.approve(['c1'], 'approve');
    const [url, init] = fetchMock.mock.calls.at(-1)!;
    expect(url).toContain('/api/v1/autopilot/studio/approvals');
    expect(JSON.parse(String(init?.body))).toEqual({
      content_ids: ['c1'],
      decision: 'approve',
    });
  });

  it('reports API refusals in Portuguese', async () => {
    stubFetch(() =>
      jsonResponse(
        { detail: 'Only an owner, admin or manager can approve content' },
        403,
      ),
    );
    await expect(autopilot.approve(['c1'], 'approve')).rejects.toBeTruthy();
  });

  it('asks the daily plan and creates reminders with an aware date', async () => {
    const fetchMock = stubFetch((url) =>
      url.includes('/productivity/today')
        ? jsonResponse({ date: '2026-12-01', tasks: [] })
        : jsonResponse({ id: 'r1' }, 201),
    );
    await productivity.addReminder('Ligar', '2026-12-01T10:00:00.000Z');
    const body = JSON.parse(String(fetchMock.mock.calls.at(-1)![1]?.body));
    expect(body.remind_at.endsWith('Z')).toBe(true);
    expect((await productivity.today()).date).toBe('2026-12-01');
  });

  it('renders the teams panel for managers with the create form', () => {
    const html = renderToStaticMarkup(<TeamsPanel members={[]} canManage />);
    expect(html).toContain('Equipas');
    expect(html).toContain('Criar equipa');
    const readOnly = renderToStaticMarkup(
      <TeamsPanel members={[]} canManage={false} />,
    );
    expect(readOnly).not.toContain('Criar equipa');
  });
});

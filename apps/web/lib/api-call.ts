import { apiError } from './api-messages';
import { authFetch } from './auth-client';

/** JSON (or multipart) call to the Kiko API v1, with errors shown in European Portuguese. */
export async function apiCall<T>(path: string, init?: RequestInit): Promise<T> {
  const json = init?.body !== undefined && !(init.body instanceof FormData);
  const response = await authFetch('/api/v1' + path, {
    ...init,
    headers: json ? { 'Content-Type': 'application/json' } : undefined,
  });
  if (!response.ok)
    throw await apiError(response, `O pedido falhou (${response.status}).`);
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export const apiSend = <T>(method: string, path: string, body?: unknown) =>
  apiCall<T>(path, {
    method,
    body: body === undefined ? undefined : JSON.stringify(body),
  });

export const apiUpload = <T>(path: string, form: FormData) =>
  apiCall<T>(path, { method: 'POST', body: form });

/** Fetch an authenticated HTML/text resource (agency reports). */
export async function apiText(path: string): Promise<string> {
  const response = await authFetch('/api/v1' + path);
  if (!response.ok)
    throw await apiError(response, `O pedido falhou (${response.status}).`);
  return response.text();
}

export const euro = (value: number | string | null | undefined) =>
  Number(value || 0).toLocaleString('pt-PT', {
    style: 'currency',
    currency: 'EUR',
  });

export const when = (value: string | null | undefined) =>
  value ? new Date(value).toLocaleString('pt-PT') : '—';

export const day = (value: string | null | undefined) =>
  value
    ? new Date(
        value + (value.length === 10 ? 'T12:00:00' : ''),
      ).toLocaleDateString('pt-PT')
    : '—';

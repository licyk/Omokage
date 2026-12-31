import { BASE_URL } from '@/api/baseUrl';

const KEY = 'omokage:collection-session';
export interface CollectionEntry { ticket: string | null; token: string | null }

export function consumeCollectionEntry(): CollectionEntry | null {
  const hash = location.hash;
  const question = hash.indexOf('?');
  const params = new URLSearchParams(question < 0 ? '' : hash.slice(question + 1));
  if (params.get('collection') !== '1' && !params.has('collection_ticket')) return null;
  const ticket = params.get('collection_ticket');
  params.delete('collection_ticket');
  params.delete('access_token');
  params.set('collection', '1');
  history.replaceState(history.state, '', location.pathname + location.search + '#/inspect?' + params);
  let token = null;
  try {
    if (ticket) sessionStorage.removeItem(KEY);
    else token = sessionStorage.getItem(KEY);
  } catch { /* an in-memory session remains possible */ }
  return { ticket, token };
}

export function storeSession(token: string | null) {
  try {
    if (token) sessionStorage.setItem(KEY, token);
    else sessionStorage.removeItem(KEY);
  } catch { /* private browsing */ }
}

export class CollectionError extends Error {
  constructor(public status: number, public code: string, message: string) { super(message); }
}

export async function collectionFetch(path: string, token: string, init?: RequestInit): Promise<Response> {
  const response = await fetch(BASE_URL + '/api/v1/collection/' + path, {
    ...init, credentials: 'omit', cache: 'no-store',
    headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json', ...init?.headers },
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new CollectionError(response.status, body.code ?? body.error?.code ?? '', body.message ?? body.detail ?? 'Collection request failed');
  }
  return response;
}

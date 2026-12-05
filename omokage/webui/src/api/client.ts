import createClient, { type Middleware } from 'openapi-fetch';
import { BASE_URL } from '@/api/baseUrl';
import type { paths } from '@/api/schema';
import { useAuthStore } from '@/stores/auth';
import { resolveLocale } from '@/i18n';
import { usePreferencesStore } from '@/stores/preferences';

/** The headers every API request carries: the UI's language, and what marks a request as the workbench's. */
function requestHeaders(): Record<string, string> {
  return { 'Accept-Language': resolveLocale(usePreferencesStore().prefs.locale), 'X-Requested-With': 'Omokage' };
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly detail: Record<string, unknown> = {},
  ) {
    super(message);
  }

  /** Asset ids an ``asset_missing`` error names, so the interface can offer the download. */
  get missingAssets(): string[] {
    return this.code === 'asset_missing' && Array.isArray(this.detail.assets) ? (this.detail.assets as string[]) : [];
  }
}

const auth: Middleware = {
  onRequest({ request }) {
    const token = useAuthStore().token;
    // The server also reads the cookie; the header covers a fetch from another origin.
    if (token) request.headers.set('Authorization', `Bearer ${token}`);
    for (const [key, value] of Object.entries(requestHeaders())) request.headers.set(key, value);
    return request;
  },
  onResponse({ response }) {
    if (response.status === 401) useAuthStore().needed = true;
    return response;
  },
};

export const api = createClient<paths>({ baseUrl: BASE_URL });
api.use(auth);

/** What an openapi-fetch call resolves to, whatever its data type; ``unwrap`` narrows it. */
type Result = { data?: unknown; error?: unknown; response: Response };

/** The problem a route answered, in the shape the error views read. */
export function toError(error: unknown, response: { status: number; statusText: string }): ApiError {
  if (error && typeof error === 'object') {
    const e = error as { code?: string; message?: string; detail?: unknown };
    if (typeof e.message === 'string') return new ApiError(response.status, e.code ?? 'error', e.message, (e.detail as Record<string, unknown>) ?? {});
    if (Array.isArray(e.detail)) {
      const first = e.detail[0] as { msg?: string; loc?: unknown[] } | undefined;
      return new ApiError(response.status, 'invalid_input', first?.msg ?? 'Invalid input', { errors: e.detail });
    }
  }
  return new ApiError(response.status, 'error', `${response.status} ${response.statusText}`);
}

/** Await an openapi-fetch call and return its data, or throw an ApiError with the server's message. */
export async function unwrap<T>(call: Promise<Result>): Promise<T> {
  const { data, error, response } = await call;
  if (!response.ok) throw toError(error, response);
  return data as T;
}

const V1 = `${BASE_URL}/api/v1`;

/** Media URLs. The token cookie authenticates <img> requests; the server answers Range requests. */
export const urls = {
  sampleImage: (id: string) => `${V1}/samples/${encodeURIComponent(id)}/image`,
  retainedInput: (run: string, item: number) => `${V1}/outputs/${encodeURIComponent(run)}/${item}/input`,
  /** One image of a browsable folder on the server, as its preview shows it. */
  folderImage: (path: string) => `${V1}/storage/image?path=${encodeURIComponent(path)}`,
  datasetExport: (id: string, reviewedOnly: boolean) => `${V1}/datasets/${encodeURIComponent(id)}/export?reviewed=${reviewedOnly}`,
};

/** Save a blob under a name through a temporary link. */
export function saveBlob(blob: Blob, name: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

/** Start a browser download of a URL, keeping the page. */
export function downloadUrl(url: string): void {
  const a = document.createElement('a');
  a.href = url;
  a.download = '';
  document.body.appendChild(a);
  a.click();
  a.remove();
}

/** A raw ``fetch`` with the same headers as the client, for streams and downloads. */
export async function fetchApi(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  const token = useAuthStore().token;
  if (token) headers.set('Authorization', `Bearer ${token}`);
  for (const [key, value] of Object.entries(requestHeaders())) headers.set(key, value);
  const response = await fetch(path.startsWith('http') ? path : `${V1}/${path}`, { ...init, headers });
  if (response.status === 401) useAuthStore().needed = true;
  return response;
}

/** ``fetchApi`` that throws an ApiError unless the response is ok. */
export async function checked(response: Response): Promise<Response> {
  if (response.ok) return response;
  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    /* not JSON */
  }
  throw toError(body, response);
}

/** Read an NDJSON body, calling ``apply`` for each line (a run's events as they are produced). */
export async function readLines(response: Response, apply: (value: unknown) => void): Promise<void> {
  if (!response.body) throw new ApiError(0, 'network', 'No stream');
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let pending = '';
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      const lines = (pending + value).split('\n');
      pending = lines.pop() ?? '';
      for (const line of lines) if (line) apply(JSON.parse(line));
    }
    if (pending) apply(JSON.parse(pending));
  } finally {
    reader.releaseLock();
  }
}

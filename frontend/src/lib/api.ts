const BASE_URL = '/api/v1';

export const TOKEN_KEY = 'revenueops_token';
export const UNAUTHORIZED_EVENT = 'revenueops-unauthorized';

const DEFAULT_TIMEOUT_MS = 90_000;

export function getToken(): string | null {
  return window.localStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string): void {
  window.localStorage.setItem(TOKEN_KEY, token);
}

export function clearToken(): void {
  window.localStorage.removeItem(TOKEN_KEY);
}

export class ApiError extends Error {
  status: number;
  detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

type RequestOptions = Omit<RequestInit, 'body' | 'headers'> & {
  body?: unknown;
  headers?: HeadersInit;
  timeoutMs?: number;
};

export interface ApiRequestConfig {
  timeoutMs?: number;
}

function parsePayload(text: string): unknown {
  if (!text) return null;
  try {
    return JSON.parse(text) as unknown;
  } catch {
    return text;
  }
}

function extractDetail(payload: unknown, status: number): string {
  if (typeof payload === 'string' && payload) return payload;
  if (payload && typeof payload === 'object' && 'detail' in payload) {
    const detail = (payload as { detail: unknown }).detail;
    if (typeof detail === 'string') return detail;
    return JSON.stringify(detail);
  }
  return `Request failed with status ${status}`;
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { body, headers, timeoutMs = DEFAULT_TIMEOUT_MS, ...rest } = options;
  const requestHeaders = new Headers(headers);
  const token = getToken();

  if (token) requestHeaders.set('Authorization', `Bearer ${token}`);
  if (body !== undefined) requestHeaders.set('Content-Type', 'application/json');

  const controller = new AbortController();
  const timeoutId = window.setTimeout(() => controller.abort(), timeoutMs);

  try {
    const response = await fetch(`${BASE_URL}${path}`, {
      ...rest,
      signal: controller.signal,
      headers: requestHeaders,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });

    const payload = parsePayload(await response.text());

    if (!response.ok) {
      const detail = extractDetail(payload, response.status);
      const isAuthRequest = path.startsWith('/auth/login') || path.startsWith('/auth/register');
      if (response.status === 401 && !isAuthRequest) {
        clearToken();
        window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
        if (!window.location.pathname.startsWith('/login')) {
          window.location.assign('/login');
        }
      }
      throw new ApiError(response.status, detail);
    }

    return payload as T;
  } catch (caught) {
    if (caught instanceof ApiError) throw caught;
    if (caught instanceof DOMException && caught.name === 'AbortError') {
      throw new ApiError(0, 'Request timed out. The demo server may still be waking up — please try again in a few seconds.');
    }
    throw new ApiError(0, 'Could not reach the demo server. It may be starting up — please retry in a few seconds.');
  } finally {
    window.clearTimeout(timeoutId);
  }
}

export function warmupApi(): Promise<void> {
  return fetch('/api/health', { cache: 'no-store' })
    .then(() => undefined)
    .catch(() => undefined);
}

export const api = {
  get: <T>(path: string, config?: ApiRequestConfig) => request<T>(path, { ...config }),
  post: <T>(path: string, body?: unknown, config?: ApiRequestConfig) =>
    request<T>(path, { method: 'POST', body, ...config }),
  put: <T>(path: string, body?: unknown, config?: ApiRequestConfig) =>
    request<T>(path, { method: 'PUT', body, ...config }),
  del: <T>(path: string) => request<T>(path, { method: 'DELETE' }),
};

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.detail;
  if (error instanceof Error) return error.message;
  return 'Something went wrong';
}

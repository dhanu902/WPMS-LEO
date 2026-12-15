import { ApiResponse } from '../types';

/**
 * API client.
 *
 * - Sends the HttpOnly session cookie with every request (credentials).
 * - Keeps the CSRF token in memory only (never localStorage/sessionStorage)
 *   and adds it as X-CSRFToken to POST/PUT/PATCH/DELETE requests.
 * - Re-fetches the token and retries once if the backend reports CSRF_FAILED.
 * - Notifies listeners on 401 so the app can return to the login page.
 *
 * Use the Vite proxy (/api -> Flask). If VITE_API_BASE_URL is set it must
 * point at the same site so the session cookie is sent.
 */
const BASE_URL = import.meta.env.VITE_API_BASE_URL || '/api/v1';
const UNSAFE_METHODS = new Set(['POST', 'PUT', 'PATCH', 'DELETE']);

export class ApiError extends Error {
  readonly status: number;
  readonly code?: string;
  readonly errors?: unknown;

  constructor(message: string, status: number, code?: string, errors?: unknown) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.errors = errors;
  }

  get isUnauthorized() {
    return this.status === 401;
  }

  get isForbidden() {
    return this.status === 403;
  }
}

type UnauthorizedListener = (error: ApiError) => void;
type PasswordChangeListener = () => void;

class ApiClient {
  private csrfToken: string | null = null;
  private csrfRequest: Promise<string> | null = null;
  private unauthorizedListeners = new Set<UnauthorizedListener>();
  private passwordChangeListeners = new Set<PasswordChangeListener>();

  /** Subscribe to 403 PASSWORD_CHANGE_REQUIRED (temporary password still in use). */
  onPasswordChangeRequired(listener: PasswordChangeListener): () => void {
    this.passwordChangeListeners.add(listener);
    return () => this.passwordChangeListeners.delete(listener);
  }

  /** Subscribe to 401 responses. Returns an unsubscribe function. */
  onUnauthorized(listener: UnauthorizedListener): () => void {
    this.unauthorizedListeners.add(listener);
    return () => this.unauthorizedListeners.delete(listener);
  }

  setCsrfToken(token: string | null | undefined) {
    this.csrfToken = token || null;
  }

  private async ensureCsrfToken(forceRefresh = false): Promise<string> {
    if (this.csrfToken && !forceRefresh) return this.csrfToken;
    if (!this.csrfRequest) {
      this.csrfRequest = this.request<{ csrf_token: string }>('/auth/csrf', { method: 'GET' })
        .then((res) => {
          this.csrfToken = res.data.csrf_token;
          return this.csrfToken;
        })
        .finally(() => {
          this.csrfRequest = null;
        });
    }
    return this.csrfRequest;
  }

  private async request<T>(
    endpoint: string,
    options: RequestInit = {},
    { retryOnCsrf = true, notifyUnauthorized = true } = {}
  ): Promise<ApiResponse<T>> {
    const method = (options.method || 'GET').toUpperCase();
    const headers: Record<string, string> = {
      Accept: 'application/json',
      ...(options.body !== undefined ? { 'Content-Type': 'application/json' } : {}),
      ...(options.headers as Record<string, string> | undefined),
    };
    if (UNSAFE_METHODS.has(method)) {
      headers['X-CSRFToken'] = await this.ensureCsrfToken();
    }

    let response: Response;
    try {
      response = await fetch(`${BASE_URL}${endpoint}`, {
        ...options,
        method,
        headers,
        credentials: 'include',
      });
    } catch {
      throw new ApiError('Cannot reach the server. Check that the backend is running.', 0, 'NETWORK_ERROR');
    }

    let body: ApiResponse<T> | null = null;
    try {
      body = await response.json();
    } catch {
      body = null;
    }

    if (response.ok && body?.success) {
      return body;
    }

    const error = new ApiError(
      body?.message || `Request failed (HTTP ${response.status})`,
      response.status,
      body?.code,
      body?.errors
    );

    if (error.code === 'CSRF_FAILED' && retryOnCsrf && UNSAFE_METHODS.has(method)) {
      await this.ensureCsrfToken(true);
      return this.request<T>(endpoint, options, { retryOnCsrf: false, notifyUnauthorized });
    }

    if (error.status === 403 && error.code === 'PASSWORD_CHANGE_REQUIRED') {
      this.passwordChangeListeners.forEach((listener) => listener());
    }

    if (error.isUnauthorized && notifyUnauthorized) {
      this.csrfToken = null; // session is gone; its token is useless
      this.unauthorizedListeners.forEach((listener) => listener(error));
    }

    throw error;
  }

  get<T>(endpoint: string, params?: Record<string, string>, opts?: { notifyUnauthorized?: boolean }) {
    let query = '';
    if (params) {
      const searchParams = new URLSearchParams();
      Object.entries(params).forEach(([k, v]) => {
        if (v !== undefined && v !== null && v !== '') searchParams.append(k, v);
      });
      const qStr = searchParams.toString();
      if (qStr) query = `?${qStr}`;
    }
    return this.request<T>(`${endpoint}${query}`, { method: 'GET' }, opts);
  }

  post<T>(endpoint: string, body: unknown, opts?: { notifyUnauthorized?: boolean }) {
    return this.request<T>(endpoint, { method: 'POST', body: JSON.stringify(body ?? {}) }, opts);
  }

  put<T>(endpoint: string, body: unknown) {
    return this.request<T>(endpoint, { method: 'PUT', body: JSON.stringify(body ?? {}) });
  }

  patch<T>(endpoint: string, body: unknown) {
    return this.request<T>(endpoint, { method: 'PATCH', body: JSON.stringify(body ?? {}) });
  }

  delete<T>(endpoint: string) {
    return this.request<T>(endpoint, { method: 'DELETE' });
  }
}

export const apiClient = new ApiClient();

/** User-friendly message for any error thrown by the API client. */
export const errorMessage = (err: unknown, fallback = 'Something went wrong'): string => {
  if (err instanceof ApiError) {
    if (err.isForbidden) return 'You do not have permission to perform this action.';
    return err.message || fallback;
  }
  if (err instanceof Error) return err.message || fallback;
  return fallback;
};

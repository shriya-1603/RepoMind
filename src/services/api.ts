export interface ApiErrorResponse {
  status: number;
  message: string;
  detail?: string;
}

// In dev, use a relative base URL so all requests go through the Vite proxy
// and never hit CORS. In production, use the configured API URL.
const IS_DEV = import.meta.env.DEV;
const BASE_URL = IS_DEV ? '' : (import.meta.env.VITE_API_URL ?? 'http://localhost:8000');

export const API_BASE_URL = BASE_URL;

const TOKEN_KEY = 'repomind_auth_token';

export const getAuthToken = (): string | null => {
  try { return localStorage.getItem(TOKEN_KEY); } catch { return null; }
};

export const setAuthToken = (token: string | null) => {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
  } catch { /* storage unavailable */ }
};

export class ApiError extends Error {
  status: number;
  detail: string;
  constructor(status: number, detail: string) {
    super(`HTTP ${status}: ${detail}`);
    this.status = status;
    this.detail = detail;
  }
}

export const apiFetch = async <T>(path: string, init: RequestInit = {}): Promise<T> => {
  const url = `${BASE_URL}${path}`;
  const headers = new Headers(init.headers);
  if (!headers.has('Content-Type') && init.body) headers.set('Content-Type', 'application/json');
  const token = getAuthToken();
  if (token && !headers.has('Authorization')) headers.set('Authorization', `Bearer ${token}`);

  if (IS_DEV) {
    console.debug(`[API] ${init.method ?? 'GET'} ${url}`);
  }

  let response: Response;
  try {
    response = await fetch(url, { ...init, headers });
  } catch (networkError) {
    // Network-level failure (CORS block, server unreachable, DNS failure, etc.)
    const msg = networkError instanceof Error
      ? networkError.message
      : 'Network request failed';
    if (IS_DEV) {
      console.error(`[API] Network error for ${url}:`, networkError);
    }
    throw new Error(`Network error: ${msg}`);
  }

  if (!response.ok) {
    const errorBody = await response.json().catch(() => null);
    const errorMessage = errorBody?.detail || errorBody?.message || response.statusText;
    if (IS_DEV) {
      console.error(`[API] HTTP ${response.status} for ${url}:`, errorBody);
    }
    throw new ApiError(response.status, typeof errorMessage === 'string' ? errorMessage : JSON.stringify(errorMessage));
  }

  return response.json() as Promise<T>;
};

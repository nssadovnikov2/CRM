import { demoRequest } from "@/demo/engine";
import { ApiError } from "./errors";

export const IS_DEMO =
  import.meta.env.VITE_DEMO_MODE === "true" ||
  (typeof window !== "undefined" && window.location.hostname.endsWith(".github.io"));

const API_PREFIX = "/api/v1";

let accessToken: string | null = null;
let refreshPromise: Promise<string | null> | null = null;
const unauthorizedListeners = new Set<() => void>();

type QueryValue = string | number | boolean | null | undefined | string[] | number[];

export interface RequestOptions {
  query?: Record<string, QueryValue>;
  body?: unknown;
  skipAuth?: boolean;
  skipRefresh?: boolean;
}

export function onUnauthorized(listener: () => void): () => void {
  unauthorizedListeners.add(listener);
  return () => {
    unauthorizedListeners.delete(listener);
  };
}

function emitUnauthorized(): void {
  unauthorizedListeners.forEach((listener) => listener());
}

export function setAccessToken(token: string | null): void {
  accessToken = token;
}

export function getAccessToken(): string | null {
  return accessToken;
}

function buildQuery(query?: Record<string, QueryValue>): Record<string, unknown> {
  const result: Record<string, unknown> = {};
  if (!query) return result;
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === "") continue;
    if (Array.isArray(value)) {
      if (value.length > 0) result[key] = value.map(String);
    } else {
      result[key] = String(value);
    }
  }
  return result;
}

function buildSearch(query?: Record<string, QueryValue>): string {
  if (!query) return "";
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === "") continue;
    if (Array.isArray(value)) {
      value.forEach((item) => params.append(key, String(item)));
    } else {
      params.append(key, String(value));
    }
  }
  const search = params.toString();
  return search ? `?${search}` : "";
}

async function parseError(response: Response): Promise<ApiError> {
  let code = "HTTP_ERROR";
  let message = `Ошибка запроса (${response.status})`;
  let details: unknown;
  try {
    const payload = (await response.json()) as {
      error?: { code?: string; message?: string; details?: unknown };
      detail?: unknown;
    };
    if (payload?.error) {
      code = payload.error.code ?? code;
      message = payload.error.message ?? message;
      details = payload.error.details;
    }
  } catch {
    // non-json response
  }
  return new ApiError(response.status, code, message, details);
}

async function rawRequest<T>(method: string, path: string, options: RequestOptions = {}): Promise<T> {
  if (IS_DEMO) {
    return demoRequest<T>(method, path, {
      query: buildQuery(options.query),
      body: options.body,
    });
  }
  const url = `${API_PREFIX}${path}${buildSearch(options.query)}`;
  const headers: Record<string, string> = { Accept: "application/json" };
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  if (accessToken && !options.skipAuth) headers.Authorization = `Bearer ${accessToken}`;
  let response: Response;
  try {
    response = await fetch(url, {
      method,
      headers,
      credentials: "include",
      body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
    });
  } catch {
    throw new ApiError(0, "NETWORK_ERROR", "Не удалось связаться с сервером. Проверьте подключение и попробуйте снова.");
  }
  if (response.status === 204) return undefined as T;
  if (!response.ok) throw await parseError(response);
  return (await response.json()) as T;
}

/** Refresh access token using the HttpOnly refresh cookie (single-flight). */
export async function refreshAccessToken(): Promise<string | null> {
  if (IS_DEMO) {
    try {
      const result = await demoRequest<{ access_token: string }>("POST", "/auth/refresh");
      accessToken = result.access_token;
      return accessToken;
    } catch {
      accessToken = null;
      return null;
    }
  }
  if (!refreshPromise) {
    refreshPromise = (async () => {
      try {
        const response = await fetch(`${API_PREFIX}/auth/refresh`, {
          method: "POST",
          credentials: "include",
          headers: { Accept: "application/json" },
        });
        if (!response.ok) return null;
        const data = (await response.json()) as { access_token: string };
        accessToken = data.access_token;
        return accessToken;
      } catch {
        return null;
      } finally {
        refreshPromise = null;
      }
    })();
  }
  return refreshPromise;
}

export async function request<T>(method: string, path: string, options: RequestOptions = {}): Promise<T> {
  try {
    return await rawRequest<T>(method, path, options);
  } catch (error) {
    if (
      error instanceof ApiError &&
      error.status === 401 &&
      !options.skipAuth &&
      !options.skipRefresh &&
      !path.startsWith("/auth/")
    ) {
      const token = await refreshAccessToken();
      if (token) {
        try {
          return await rawRequest<T>(method, path, { ...options, skipRefresh: true });
        } catch (retryError) {
          if (retryError instanceof ApiError && retryError.status === 401) {
            accessToken = null;
            emitUnauthorized();
          }
          throw retryError;
        }
      }
      accessToken = null;
      emitUnauthorized();
    }
    throw error;
  }
}

export const http = {
  get: <T>(path: string, query?: Record<string, QueryValue>, options?: Omit<RequestOptions, "query">) =>
    request<T>("GET", path, { ...options, query }),
  post: <T>(path: string, body?: unknown, options?: Omit<RequestOptions, "body">) =>
    request<T>("POST", path, { ...options, body }),
  put: <T>(path: string, body?: unknown, options?: Omit<RequestOptions, "body">) =>
    request<T>("PUT", path, { ...options, body }),
  patch: <T>(path: string, body?: unknown, options?: Omit<RequestOptions, "body">) =>
    request<T>("PATCH", path, { ...options, body }),
  delete: <T>(path: string) => request<T>("DELETE", path),
};

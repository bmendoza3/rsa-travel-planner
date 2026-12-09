// Typed REST client. The token lives in sessionStorage (cleared when the tab closes): a
// documented trade-off — XSS would expose it; the app renders no untrusted HTML to limit that.

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public details?: Record<string, any>,
    public errors?: { field: string; message: string }[],
  ) {
    super(message);
  }
}

const TOKEN_KEY = "token";
export const getToken = (): string | null => sessionStorage.getItem(TOKEN_KEY);
export const setToken = (t: string | null): void =>
  t ? sessionStorage.setItem(TOKEN_KEY, t) : sessionStorage.removeItem(TOKEN_KEY);

export interface Result<T> {
  data: T;
  version?: number;
}

export async function request<T = any>(
  method: string,
  path: string,
  body?: unknown,
  opts: { ifMatch?: number } = {},
): Promise<Result<T>> {
  const headers: Record<string, string> = {};
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (opts.ifMatch !== undefined) headers["If-Match"] = `"${opts.ifMatch}"`;
  let response: Response;
  try {
    response = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  } catch {
    throw new ApiError(0, "NETWORK", "Cannot reach the server. Check your connection and try again.");
  }
  const text = await response.text();
  let json: any = null;
  try {
    json = text ? JSON.parse(text) : null;
  } catch {
    json = null;
  }
  if (!response.ok) {
    throw new ApiError(
      response.status,
      json?.code ?? "ERROR",
      json?.message ?? `Request failed (${response.status})`,
      json?.details,
      json?.errors,
    );
  }
  const etag = response.headers.get("ETag");
  const version = etag ? Number(etag.replace(/"/g, "")) : undefined;
  return { data: json as T, version: Number.isFinite(version) ? version : undefined };
}

export const get = <T = any>(path: string) => request<T>("GET", path);

export async function downloadFile(path: string, filename: string): Promise<void> {
  const token = getToken();
  const response = await fetch(path, { headers: token ? { Authorization: `Bearer ${token}` } : {} });
  if (!response.ok) {
    const json = await response.json().catch(() => null);
    throw new ApiError(response.status, json?.code ?? "ERROR", json?.message ?? "Download failed");
  }
  const url = URL.createObjectURL(await response.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

export const isConflict = (e: unknown): e is ApiError => e instanceof ApiError && e.code === "VERSION_CONFLICT";
export const messageOf = (e: unknown): string => (e instanceof Error ? e.message : "Something went wrong.");

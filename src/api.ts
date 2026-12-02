const TOKEN_KEY = "optimus.auth.v1";

let cachedToken: string | null | undefined;

export function getToken(): string | null {
  if (cachedToken !== undefined) return cachedToken;
  try {
    cachedToken = localStorage.getItem(TOKEN_KEY);
  } catch {
    cachedToken = null;
  }
  return cachedToken;
}

export function setToken(token: string | null): void {
  cachedToken = token;
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    // ignore storage quota / private mode errors
  }
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

function authHeaders(extra?: Record<string, string>): Record<string, string> {
  const token = getToken();
  return {
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...extra,
  };
}

async function parseError(resp: Response): Promise<ApiError> {
  let detail = `Request failed (HTTP ${resp.status})`;
  try {
    const body = await resp.json();
    if (typeof body?.detail === "string") detail = body.detail;
  } catch {
    // keep default
  }
  if (resp.status === 401) {
    setToken(null);
  }
  return new ApiError(resp.status, detail);
}

export async function apiGet<T>(url: string): Promise<T> {
  const resp = await fetch(url, { headers: authHeaders() });
  if (!resp.ok) throw await parseError(resp);
  return resp.json() as Promise<T>;
}

export async function apiRequest<T>(
  method: "POST" | "PATCH" | "PUT" | "DELETE",
  url: string,
  body?: unknown,
): Promise<T> {
  const resp = await fetch(url, {
    method,
    headers: authHeaders(body !== undefined ? { "Content-Type": "application/json" } : undefined),
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (!resp.ok) throw await parseError(resp);
  if (resp.status === 204) return undefined as T;
  return resp.json() as Promise<T>;
}

export async function apiUploadForm<T>(url: string, formData: FormData): Promise<T> {
  const resp = await fetch(url, {
    method: "POST",
    headers: authHeaders(),
    body: formData,
  });
  if (!resp.ok) throw await parseError(resp);
  return resp.json() as Promise<T>;
}

export async function streamSSE(
  url: string,
  body: unknown,
  onEvent: (event: string, data: Record<string, unknown>) => void,
  signal?: AbortSignal,
): Promise<void> {
  const resp = await fetch(url, {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json", Accept: "text/event-stream" }),
    body: JSON.stringify(body),
    signal,
  });
  if (!resp.ok) throw await parseError(resp);
  if (!resp.body) throw new ApiError(500, "Streaming response body unavailable");

  const reader = resp.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  const flushBlock = (block: string) => {
    let eventName = "message";
    const dataLines: string[] = [];
    for (const rawLine of block.split(/\r?\n/)) {
      if (rawLine.startsWith("event:")) eventName = rawLine.slice(6).trim();
      else if (rawLine.startsWith("data:")) dataLines.push(rawLine.slice(5).trim());
    }
    if (!dataLines.length) return;
    try {
      onEvent(eventName, JSON.parse(dataLines.join("\n")) as Record<string, unknown>);
    } catch {
      // ignore malformed chunk
    }
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let idx = buffer.indexOf("\n\n");
    while (idx !== -1) {
      const block = buffer.slice(0, idx).trim();
      buffer = buffer.slice(idx + 2);
      if (block) flushBlock(block);
      idx = buffer.indexOf("\n\n");
    }
  }
  if (buffer.trim()) flushBlock(buffer.trim());
}

export async function downloadAuthenticatedFile(url: string, filename: string): Promise<void> {
  const resp = await fetch(url, { headers: authHeaders() });
  if (!resp.ok) throw await parseError(resp);
  const blob = await resp.blob();
  const objUrl = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = objUrl;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(objUrl), 1500);
}

export async function fetchAuthenticatedBlobUrl(url: string): Promise<string> {
  const resp = await fetch(url, { headers: authHeaders() });
  if (!resp.ok) throw await parseError(resp);
  const blob = await resp.blob();
  return URL.createObjectURL(blob);
}

export async function fetchAuthenticatedText(url: string): Promise<string> {
  const resp = await fetch(url, { headers: authHeaders() });
  if (!resp.ok) throw await parseError(resp);
  return resp.text();
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function formatRelativeTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const diffMs = Date.now() - new Date(iso).getTime();
  const mins = Math.round(diffMs / 60000);
  if (Math.abs(mins) < 1) return "just now";
  if (mins > 0 && mins < 60) return `${mins}m ago`;
  if (mins >= 60 && mins < 1440) return `${Math.round(mins / 60)}h ago`;
  if (mins >= 1440) return `${Math.round(mins / 1440)}d ago`;
  // Future timestamp (e.g. planned change)
  const aheadHours = Math.round(-mins / 60);
  if (aheadHours < 24) return `in ${aheadHours}h`;
  return `in ${Math.round(aheadHours / 24)}d`;
}

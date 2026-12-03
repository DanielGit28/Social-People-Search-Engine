// Thin fetch wrapper: adds the demo identity header, returns the trace id and client timing.

import type {
  FeedEntry,
  Filters,
  Persona,
  Profile,
  PymkResponse,
  RefItem,
  SearchMode,
  SearchResponse,
  TypeaheadResponse,
} from "./types";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

export interface Result<T> {
  data: T;
  traceId: string | null;
  ms: number;
}

type Params = Record<string, string | number | boolean | undefined | null>;

async function request<T>(
  method: string,
  path: string,
  opts: { viewer?: number | null; params?: Params; body?: unknown; signal?: AbortSignal } = {},
): Promise<Result<T>> {
  const url = new URL(path, window.location.origin);
  for (const [k, v] of Object.entries(opts.params ?? {})) {
    if (v !== undefined && v !== null && v !== "") url.searchParams.set(k, String(v));
  }
  const headers: Record<string, string> = {};
  if (opts.viewer != null) headers["X-Viewer-Id"] = String(opts.viewer);
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";
  const start = performance.now();
  const res = await fetch(url, {
    method,
    headers,
    body: opts.body === undefined ? undefined : JSON.stringify(opts.body),
    signal: opts.signal,
    keepalive: method === "POST" && path.startsWith("/v1/events"),
  });
  const ms = performance.now() - start;
  const traceId = res.headers.get("x-request-id");
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const problem = await res.json();
      detail = problem.detail ?? problem.title ?? detail;
      if (Array.isArray(detail)) detail = detail.map((d) => d.msg).join("; ");
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, String(detail));
  }
  return { data: (await res.json()) as T, traceId, ms };
}

export const api = {
  personas: () => request<Persona[]>("GET", "/v1/demo/personas"),

  typeahead: (viewer: number | null, q: string, signal?: AbortSignal) =>
    request<TypeaheadResponse>("GET", "/v1/typeahead", {
      viewer,
      params: { q, limit: 8, debug: 1 },
      signal,
    }),

  search: (
    viewer: number | null,
    q: string,
    filters: Filters,
    mode: SearchMode,
    cursor?: string | null,
  ) =>
    request<SearchResponse>("GET", "/v1/search", {
      viewer,
      params: { q, ...filters, mode, cursor, limit: 20, debug: 1 },
    }),

  pymk: (viewer: number) =>
    request<PymkResponse>("GET", `/v1/users/${viewer}/pymk`, {
      viewer,
      params: { limit: 8, debug: 1 },
    }),

  profile: (viewer: number | null, id: number) =>
    request<Profile>("GET", `/v1/users/${id}`, { viewer }),

  updateProfile: (viewer: number, changes: Partial<Profile>) =>
    request<{ id: number; version: number; changed: string[] }>("PATCH", `/v1/users/${viewer}`, {
      viewer,
      body: changes,
    }),

  connect: (viewer: number, other: number) =>
    request<{ created: boolean }>("POST", "/v1/connections", {
      viewer,
      body: { user_id: viewer, other_id: other },
    }),

  disconnect: (viewer: number, other: number) =>
    request<{ deleted: boolean }>("DELETE", "/v1/connections", {
      viewer,
      body: { user_id: viewer, other_id: other },
    }),

  block: (viewer: number, other: number) =>
    request<{ created: boolean }>("POST", "/v1/blocks", { viewer, body: { blocked_id: other } }),

  reference: (kind: "companies" | "schools" | "cities", q: string) =>
    request<RefItem[]>("GET", `/v1/reference/${kind}`, { params: { q, limit: 8 } }),

  recentEvents: () => request<FeedEntry[]>("GET", "/v1/debug/recent-events"),

  /** Fire-and-forget: a lost signal must never break the UI. */
  signal: (
    viewer: number | null,
    type: "click" | "impression",
    queryHash: string,
    resultId: number,
    position: number,
  ) => {
    request("POST", "/v1/events/search", {
      viewer,
      body: { type, query_hash: queryHash, result_id: resultId, position },
    }).catch(() => undefined);
  },
};

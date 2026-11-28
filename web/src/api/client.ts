import type { components } from "./schema";

type Schemas = components["schemas"];
export type Source = Schemas["Source"];
export type AnswerCitation = Schemas["AnswerCitation"];
export type Usage = Schemas["Usage"];
export type AskRequest = Schemas["AskRequest"];
export type Hit = Schemas["Hit"];
export type SearchRequest = Schemas["SearchRequest"];
export type SearchResponse = Schemas["SearchResponse"];
export type DocumentSummary = Schemas["DocumentSummary"];
export type Me = Schemas["Me"];
export type DevTenant = Schemas["DevTenant"];
export type DevUser = Schemas["DevUser"];
export type UploadAccepted = Schemas["UploadAccepted"];

/** Who the request is made as. Development authentication: plain headers (see SECURITY.md). */
export interface Identity {
  tenantId: string;
  userId: string;
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

export function identityHeaders(identity: Identity): Record<string, string> {
  return { "X-Tenant-Id": identity.tenantId, "X-User-Id": identity.userId };
}

async function errorFrom(response: Response): Promise<ApiError> {
  let detail = response.statusText;
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === "string") detail = body.detail;
  } catch {
    // non-JSON error body: keep the status text
  }
  return new ApiError(response.status, detail);
}

async function request<T>(path: string, init: RequestInit = {}, identity?: Identity): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: { ...(identity ? identityHeaders(identity) : {}), ...init.headers },
  });
  if (!response.ok) throw await errorFrom(response);
  return (await response.json()) as T;
}

function json(body: unknown): RequestInit {
  return {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
}

export const api = {
  identities: () => request<DevTenant[]>("/v1/dev/identities"),
  me: (id: Identity) => request<Me>("/v1/me", {}, id),
  documents: (id: Identity, source?: string) =>
    request<DocumentSummary[]>(`/v1/documents${source ? `?source=${encodeURIComponent(source)}` : ""}`, {}, id),
  search: (id: Identity, body: SearchRequest) => request<SearchResponse>("/v1/search", json(body), id),
  upload: (id: Identity, file: File, acl: string[]) => {
    const form = new FormData();
    form.append("file", file);
    for (const group of acl) form.append("acl", group);
    return request<UploadAccepted>("/v1/documents", { method: "POST", body: form }, id);
  },
  askStream: async (id: Identity, body: AskRequest, signal?: AbortSignal): Promise<Response> => {
    const response = await fetch("/v1/ask/stream", {
      ...json(body),
      headers: { "Content-Type": "application/json", ...identityHeaders(id) },
      signal,
    });
    if (!response.ok) throw await errorFrom(response);
    return response;
  },
};

import type {
  ActionResponse,
  AdminStats,
  ChatResponse,
  ConversationDetail,
  ConversationSummary,
  DocumentDetail,
  DocumentInfo,
  Employee,
  Health,
  IngestResponse,
  LeaveBalanceResponse,
  LeaveRequest,
  MyRequests,
  StoredEmailDraft,
  StreamEvent,
  Ticket,
  ToolCallLog,
} from "./types";

const BASE = "/api";

/** Error with the backend's uniform shape: {"error": {"code", "message", "details"}} */
export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public code: string = "error",
    public details: Record<string, unknown> = {},
  ) {
    super(message);
  }
}

// The active employee is sent on every request as X-Employee-Id (set by EmployeeProvider).
let activeEmployee: string | null = null;
export function setActiveEmployee(code: string | null) {
  activeEmployee = code;
}

function headers(extra?: Record<string, string>): Record<string, string> {
  return { ...(activeEmployee ? { "X-Employee-Id": activeEmployee } : {}), ...extra };
}

async function toApiError(res: Response): Promise<ApiError> {
  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    /* not JSON */
  }
  const err = (body as { error?: { code?: string; message?: string; details?: Record<string, unknown> } })?.error;
  const validation = (err?.details?.errors as { field: string; message: string }[] | undefined)
    ?.map((e) => `${e.field}: ${e.message}`)
    .join("; ");
  return new ApiError(
    validation ? `${err?.message} ${validation}` : err?.message ?? `Request failed (${res.status} ${res.statusText})`,
    res.status,
    err?.code,
    err?.details ?? {},
  );
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, { ...init, headers: headers(init.headers as Record<string, string>) });
  } catch {
    throw new ApiError("Cannot reach the server. Is the backend running on port 8000?", 0, "network_error");
  }
  if (!res.ok) throw await toApiError(res);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

const json = (body: unknown): RequestInit => ({
  method: "POST",
  body: JSON.stringify(body),
  headers: { "Content-Type": "application/json" },
});

function qs(params: Record<string, string | number | undefined | null>): string {
  const q = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== "") q.set(k, String(v));
  });
  const s = q.toString();
  return s ? `?${s}` : "";
}

export const api = {
  health: () => request<Health>("/health"),
  employees: () => request<Employee[]>("/employees"),
  me: () => request<Employee>("/me"),
  leaveBalance: () => request<LeaveBalanceResponse>("/me/leave-balance"),
  myRequests: () => request<MyRequests>("/me/requests"),

  chat: (message: string, conversationId?: string | null) =>
    request<ChatResponse>("/chat", json({ message, conversation_id: conversationId ?? null })),
  confirmAction: (id: string) => request<ActionResponse>(`/actions/${id}/confirm`, { method: "POST" }),
  cancelAction: (id: string) => request<ActionResponse>(`/actions/${id}/cancel`, { method: "POST" }),
  conversations: () => request<ConversationSummary[]>("/conversations"),
  conversation: (id: string) => request<ConversationDetail>(`/conversations/${id}`),

  documents: () => request<DocumentInfo[]>("/documents"),
  document: (id: number) => request<DocumentDetail>(`/documents/${id}`),
  uploadDocument: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<IngestResponse>("/documents", { method: "POST", body: form });
  },
  reindexDocument: (id: number) => request<IngestResponse>(`/documents/${id}/reindex`, { method: "POST" }),
  deleteDocument: (id: number) => request<void>(`/documents/${id}`, { method: "DELETE" }),
  ingestSamples: (force = false) =>
    request<IngestResponse[]>(`/documents/ingest-samples${qs({ force: force ? "true" : undefined })}`, {
      method: "POST",
    }),

  adminStats: () => request<AdminStats>("/admin/stats"),
  adminToolCalls: (p: { status?: string; tool_name?: string; employee_code?: string; limit?: number } = {}) =>
    request<ToolCallLog[]>(`/admin/tool-calls${qs(p)}`),
  adminLeaveRequests: (p: { status?: string } = {}) => request<LeaveRequest[]>(`/admin/leave-requests${qs(p)}`),
  adminTickets: (p: { status?: string; category?: string } = {}) => request<Ticket[]>(`/admin/tickets${qs(p)}`),
  adminEmailDrafts: () => request<StoredEmailDraft[]>("/admin/email-drafts"),
};

/**
 * Streaming chat over Server-Sent Events. EventSource only supports GET, so we POST with fetch
 * and parse the "event:/data:" blocks from the response body ourselves.
 */
export async function streamChat(
  message: string,
  conversationId: string | null,
  onEvent: (e: StreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  let res: Response;
  try {
    res = await fetch(`${BASE}/chat/stream`, {
      method: "POST",
      headers: headers({ "Content-Type": "application/json", Accept: "text/event-stream" }),
      body: JSON.stringify({ message, conversation_id: conversationId }),
      signal,
    });
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new ApiError("Cannot reach the server. Is the backend running on port 8000?", 0, "network_error");
  }
  if (!res.ok || !res.body) throw await toApiError(res);

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
    let sep: number;
    while ((sep = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, sep);
      buffer = buffer.slice(sep + 2);
      let event = "message";
      const data: string[] = [];
      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
      }
      if (data.length) onEvent({ event, data: JSON.parse(data.join("\n")) } as StreamEvent);
    }
  }
}

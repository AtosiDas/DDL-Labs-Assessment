// Types mirroring the FastAPI response schemas (backend/app/schemas).

export interface Employee {
  id: number;
  employee_code: string;
  full_name: string;
  email: string;
  department: string;
  designation: string;
  manager_name: string | null;
  manager_email: string | null;
  date_of_joining: string;
}

export interface LeaveBalance {
  leave_type: string;
  year: number;
  allotted: number;
  carried_forward_in: number;
  used: number;
  pending: number;
  available: number;
  carry_forward_allowed: boolean;
  max_carry_forward: number;
  projected_carry_forward: number;
  projected_lapse: number;
  policy_reference: string;
}

export interface LeaveBalanceResponse {
  employee_code: string;
  employee_name: string;
  balances: LeaveBalance[];
}

export interface Source {
  chunk_id: number;
  document_id: number;
  document_name: string;
  document_title: string;
  section: string | null;
  page: number | null;
  content: string;
  score: number;
  citation: string;
  injection_flagged?: boolean;
  document_uploaded_at?: string | null;
}

export interface ToolCallTrace {
  tool: string;
  input?: Record<string, unknown>;
  status: string;
  summary?: string;
  output?: unknown;
  ids?: string[];
}

export interface PendingAction {
  id: string;
  action_type: "create_leave_request" | "create_ticket" | string;
  summary: string;
  details: Record<string, unknown>;
  status: "pending" | "confirmed" | "cancelled" | "expired" | "failed" | string;
  result: Record<string, unknown> | null;
  expires_at: string | null;
  conversation_id: string;
}

export interface EmailDraft {
  to_name?: string;
  to_email: string;
  from_name?: string;
  subject: string;
  body: string;
  status?: string;
  id?: number;
}

export interface ChatResponse {
  conversation_id: string;
  message_id: number;
  answer: string;
  sources: Source[];
  tool_calls: ToolCallTrace[];
  pending_actions: PendingAction[];
  email_drafts: EmailDraft[];
  error: { code: string; message: string } | null;
}

export interface ActionResponse {
  action: PendingAction;
  message: string;
  result: Record<string, unknown> | null;
}

export interface ConversationSummary {
  id: string;
  title: string | null;
  created_at: string;
  updated_at: string;
}

export interface StoredMessage {
  id: number;
  role: "user" | "assistant";
  content: string;
  sources: Source[] | null;
  tool_calls: ToolCallTrace[] | null;
  created_at: string;
}

export interface ConversationDetail extends ConversationSummary {
  messages: StoredMessage[];
  pending_actions: PendingAction[];
}

export interface DocumentInfo {
  id: number;
  original_name: string;
  title: string;
  file_type: string;
  status: "processing" | "indexed" | "failed" | string;
  chunk_count: number;
  version: number;
  error_message: string | null;
  uploaded_at: string;
  indexed_at: string | null;
}

export interface Chunk {
  id: number;
  chunk_index: number;
  section: string | null;
  page: number | null;
  token_count: number;
  content: string;
}

export interface DocumentDetail extends DocumentInfo {
  chunks: Chunk[];
}

export interface IngestResponse {
  action: "created" | "updated" | "unchanged" | "failed" | string;
  message: string;
  document: DocumentInfo;
}

export interface LeaveRequest {
  id: number;
  employee_code: string;
  employee_name: string;
  leave_type: string;
  start_date: string;
  end_date: string;
  num_days: number;
  reason: string | null;
  status: string;
  created_at: string;
  decided_at: string | null;
}

export interface Ticket {
  id: number;
  ticket_number: string;
  employee_code: string;
  employee_name: string;
  category: string;
  priority: string;
  subject: string;
  description: string;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface StoredEmailDraft {
  id: number;
  employee_code: string;
  to_email: string;
  subject: string;
  body: string;
  related_type: string | null;
  related_id: number | null;
  created_at: string;
}

export interface MyRequests {
  leave_requests: LeaveRequest[];
  tickets: Ticket[];
  email_drafts: StoredEmailDraft[];
  pending_actions: PendingAction[];
}

export interface ToolCallLog {
  id: number;
  conversation_id: string | null;
  employee_id: number | null;
  employee_code: string | null;
  tool_name: string;
  input: Record<string, unknown> | null;
  output: unknown;
  status: string;
  error_message: string | null;
  duration_ms: number | null;
  created_at: string;
}

export interface AdminStats {
  documents: Record<string, number>;
  chunks: number;
  leave_requests: Record<string, number>;
  tickets: Record<string, number>;
  tool_calls: { last_24h: number; failed_or_rejected_last_24h: number; total: number };
  employees: number;
  conversations: number;
}

export interface Health {
  status: string;
  database: string;
  pgvector: string;
  indexed_chunks: number | null;
  embedding_backend: string;
  embedding_model: string;
}

/** Events sent by POST /api/chat/stream */
export type StreamEvent =
  | { event: "conversation"; data: { conversation_id: string } }
  | { event: "tool_start"; data: { tool: string; input: Record<string, unknown> } }
  | { event: "tool_end"; data: { tool: string; status: string; summary: string } }
  | { event: "token"; data: { text: string } }
  | { event: "done"; data: ChatResponse }
  | { event: "error"; data: { code: string; message: string; status: number } };

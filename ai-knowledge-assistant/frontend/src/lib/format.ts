const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "Thu, 10 Dec 2026" — same format the backend uses in messages. */
export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso.length === 10 ? `${iso}T00:00:00` : iso);
  if (Number.isNaN(d.getTime())) return iso;
  return `${WEEKDAYS[d.getDay()]}, ${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()}`;
}

export function fmtDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString("en-IN", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function fmtRange(start: string, end: string): string {
  return start === end ? fmtDate(start) : `${fmtDate(start)} – ${fmtDate(end)}`;
}

export const TOOL_LABELS: Record<string, string> = {
  search_knowledge_base: "Searched company documents",
  get_employee_profile: "Read employee profile",
  get_leave_balance: "Checked leave balance",
  list_my_requests: "Listed my requests",
  create_leave_request: "Prepared leave request",
  create_ticket: "Prepared support ticket",
  draft_email: "Drafted email",
  "execute:create_leave_request": "Created leave request",
  "execute:create_ticket": "Created ticket",
  "cancel:create_leave_request": "Cancelled leave request",
  "cancel:create_ticket": "Cancelled ticket",
};

export const toolLabel = (name: string) => TOOL_LABELS[name] ?? name;

export function errorMessage(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

export function capitalize(s: string): string {
  return s ? s.charAt(0).toUpperCase() + s.slice(1).replace(/_/g, " ") : s;
}

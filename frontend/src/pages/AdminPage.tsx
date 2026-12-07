import { Activity, CalendarDays, ChevronDown, FileText, Mail, RefreshCw, Ticket as TicketIcon, Wrench } from "lucide-react";
import { Link } from "react-router-dom";
import { Fragment, useState, type ReactNode } from "react";
import { api } from "../api/client";
import { Badge, Button, Card, EmptyState, ErrorBanner, JsonBlock, PageHeader, Spinner, TableWrap, td, th } from "../components/ui";
import { useAsync } from "../hooks/useAsync";
import { capitalize, fmtDateTime, fmtRange, toolLabel } from "../lib/format";

type Tab = "activity" | "documents" | "leave" | "tickets" | "drafts";

function Stat({ icon, label, value, sub }: { icon: ReactNode; label: string; value: ReactNode; sub?: string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      <p className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500">{icon} {label}</p>
      <p className="mt-1 text-2xl font-semibold text-slate-900">{value}</p>
      {sub && <p className="text-xs text-slate-500">{sub}</p>}
    </div>
  );
}

function Select({ value, onChange, options, label }: {
  value: string; onChange: (v: string) => void; options: string[]; label: string;
}) {
  return (
    <select
      aria-label={label}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      className="rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs text-slate-700"
    >
      <option value="">{label}: all</option>
      {options.map((o) => <option key={o} value={o}>{o.replace(/_/g, " ")}</option>)}
    </select>
  );
}

function ActivityLog() {
  const [status, setStatus] = useState("");
  const [tool, setTool] = useState("");
  const [open, setOpen] = useState<number | null>(null);
  const log = useAsync(() => api.adminToolCalls({ status, tool_name: tool, limit: 200 }), [status, tool]);
  return (
    <Card
      title="Agent tool-call log"
      actions={
        <>
          <Select label="Status" value={status} onChange={setStatus}
            options={["success", "awaiting_confirmation", "validation_error", "error"]} />
          <Select label="Tool" value={tool} onChange={setTool}
            options={["search_knowledge_base", "get_employee_profile", "get_leave_balance", "list_my_requests",
              "create_leave_request", "create_ticket", "draft_email", "execute:create_leave_request",
              "execute:create_ticket", "cancel:create_leave_request", "cancel:create_ticket"]} />
          <Button size="sm" variant="ghost" onClick={log.reload}><RefreshCw className="h-3.5 w-3.5" /></Button>
        </>
      }
    >
      {log.loading && !log.data && <Spinner />}
      {log.error && <ErrorBanner message={log.error.message} onRetry={log.reload} />}
      {log.data?.length === 0 && <EmptyState title="No tool calls yet" hint="Chat with the assistant to generate activity." />}
      {!!log.data?.length && (
        <TableWrap>
          <thead>
            <tr><th className={th}>Time</th><th className={th}>Employee</th><th className={th}>Tool</th><th className={th}>Status</th><th className={th}>Duration</th><th className={th}>Details</th></tr>
          </thead>
          <tbody>
            {log.data.map((c) => (
              <Fragment key={c.id}>
                <tr className="cursor-pointer hover:bg-slate-50" onClick={() => setOpen(open === c.id ? null : c.id)} data-testid="tool-log-row">
                  <td className={`${td} whitespace-nowrap`}>{fmtDateTime(c.created_at)}</td>
                  <td className={td}>{c.employee_code ?? "—"}</td>
                  <td className={td}>
                    <p className="font-medium">{toolLabel(c.tool_name)}</p>
                    <p className="font-mono text-[11px] text-slate-400">{c.tool_name}</p>
                  </td>
                  <td className={td}><Badge value={c.status} /></td>
                  <td className={td}>{c.duration_ms ?? "—"} ms</td>
                  <td className={`${td} max-w-xs`}>
                    <span className="flex items-center gap-1 text-xs text-slate-500">
                      <span className="line-clamp-1">{c.error_message ?? JSON.stringify(c.input)}</span>
                      <ChevronDown className={`h-3.5 w-3.5 shrink-0 ${open === c.id ? "rotate-180" : ""}`} />
                    </span>
                  </td>
                </tr>
                {open === c.id && (
                  <tr>
                    <td colSpan={6} className="border-b border-slate-100 bg-slate-50 px-3 py-3">
                      <div className="grid gap-3 lg:grid-cols-2">
                        <div><p className="mb-1 text-xs font-semibold text-slate-500">Input</p><JsonBlock value={c.input} /></div>
                        <div><p className="mb-1 text-xs font-semibold text-slate-500">Output</p><JsonBlock value={c.output} /></div>
                      </div>
                      <p className="mt-2 text-xs text-slate-500">Conversation {c.conversation_id ?? "—"}</p>
                    </td>
                  </tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </TableWrap>
      )}
    </Card>
  );
}

function LeaveTable() {
  const [status, setStatus] = useState("");
  const q = useAsync(() => api.adminLeaveRequests({ status }), [status]);
  return (
    <Card title="All leave requests" actions={
      <Select label="Status" value={status} onChange={setStatus} options={["pending", "approved", "rejected", "cancelled"]} />
    }>
      {q.loading && !q.data && <Spinner />}
      {q.error && <ErrorBanner message={q.error.message} onRetry={q.reload} />}
      {q.data?.length === 0 && <EmptyState title="No leave requests" />}
      {!!q.data?.length && (
        <TableWrap>
          <thead><tr><th className={th}>#</th><th className={th}>Employee</th><th className={th}>Type</th><th className={th}>Dates</th><th className={th}>Days</th><th className={th}>Status</th><th className={th}>Requested</th></tr></thead>
          <tbody>
            {q.data.map((l) => (
              <tr key={l.id}>
                <td className={td}>{l.id}</td>
                <td className={td}>{l.employee_name} <span className="text-xs text-slate-400">{l.employee_code}</span></td>
                <td className={td}>{capitalize(l.leave_type)}</td>
                <td className={td}>{fmtRange(l.start_date, l.end_date)}</td>
                <td className={td}>{l.num_days}</td>
                <td className={td}><Badge value={l.status} /></td>
                <td className={td}>{fmtDateTime(l.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </TableWrap>
      )}
    </Card>
  );
}

function TicketTable() {
  const [status, setStatus] = useState("");
  const [category, setCategory] = useState("");
  const q = useAsync(() => api.adminTickets({ status, category }), [status, category]);
  return (
    <Card title="All tickets" actions={
      <>
        <Select label="Category" value={category} onChange={setCategory} options={["IT", "HR", "OPERATIONS"]} />
        <Select label="Status" value={status} onChange={setStatus} options={["open", "in_progress", "resolved", "closed"]} />
      </>
    }>
      {q.loading && !q.data && <Spinner />}
      {q.error && <ErrorBanner message={q.error.message} onRetry={q.reload} />}
      {q.data?.length === 0 && <EmptyState title="No tickets" />}
      {!!q.data?.length && (
        <TableWrap>
          <thead><tr><th className={th}>Ticket</th><th className={th}>Employee</th><th className={th}>Category</th><th className={th}>Priority</th><th className={th}>Subject</th><th className={th}>Status</th><th className={th}>Created</th></tr></thead>
          <tbody>
            {q.data.map((t) => (
              <tr key={t.id}>
                <td className={`${td} font-mono text-xs`}>{t.ticket_number}</td>
                <td className={td}>{t.employee_name} <span className="text-xs text-slate-400">{t.employee_code}</span></td>
                <td className={td}>{t.category}</td>
                <td className={td}><Badge value={t.priority} /></td>
                <td className={td}>{t.subject}</td>
                <td className={td}><Badge value={t.status} /></td>
                <td className={td}>{fmtDateTime(t.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </TableWrap>
      )}
    </Card>
  );
}

function DocumentTable() {
  const q = useAsync(() => api.documents(), []);
  return (
    <Card title="Uploaded documents" actions={<Link to="/documents" className="text-xs font-medium text-indigo-600 hover:underline">Manage documents →</Link>}>
      {q.loading && !q.data && <Spinner />}
      {q.error && <ErrorBanner message={q.error.message} onRetry={q.reload} />}
      {q.data?.length === 0 && <EmptyState title="No documents uploaded" />}
      {!!q.data?.length && (
        <TableWrap>
          <thead><tr><th className={th}>Document</th><th className={th}>Type</th><th className={th}>Status</th><th className={th}>Chunks</th><th className={th}>Version</th><th className={th}>Uploaded</th><th className={th}>Indexed</th></tr></thead>
          <tbody>
            {q.data.map((d) => (
              <tr key={d.id}>
                <td className={td}>
                  <p className="font-medium">{d.title}</p>
                  <p className="text-xs text-slate-500">{d.original_name}</p>
                  {d.error_message && <p className="text-xs text-red-600">{d.error_message}</p>}
                </td>
                <td className={`${td} uppercase`}>{d.file_type}</td>
                <td className={td}><Badge value={d.status} /></td>
                <td className={td}>{d.chunk_count}</td>
                <td className={td}>v{d.version}</td>
                <td className={td}>{fmtDateTime(d.uploaded_at)}</td>
                <td className={td}>{fmtDateTime(d.indexed_at)}</td>
              </tr>
            ))}
          </tbody>
        </TableWrap>
      )}
    </Card>
  );
}

function DraftTable() {
  const q = useAsync(() => api.adminEmailDrafts(), []);
  const [open, setOpen] = useState<number | null>(null);
  return (
    <Card title="Email drafts (never sent)">
      {q.loading && !q.data && <Spinner />}
      {q.error && <ErrorBanner message={q.error.message} onRetry={q.reload} />}
      {q.data?.length === 0 && <EmptyState title="No drafts saved" />}
      <ul className="space-y-2">
        {q.data?.map((d) => (
          <li key={d.id} className="rounded-lg border border-slate-200">
            <button className="flex w-full flex-wrap items-center gap-2 px-3 py-2 text-left text-sm" onClick={() => setOpen(open === d.id ? null : d.id)}>
              <span className="flex-1 font-medium">{d.subject}</span>
              <span className="text-xs text-slate-500">{d.employee_code} → {d.to_email} · {fmtDateTime(d.created_at)}</span>
            </button>
            {open === d.id && <pre className="whitespace-pre-wrap border-t border-slate-100 px-3 py-2 font-sans text-sm text-slate-700">{d.body}</pre>}
          </li>
        ))}
      </ul>
    </Card>
  );
}

export function AdminPage() {
  const [tab, setTab] = useState<Tab>("activity");
  const [refreshKey, setRefreshKey] = useState(0);
  const stats = useAsync(() => api.adminStats(), [refreshKey]);
  const s = stats.data;
  const tabs: { id: Tab; label: string; icon: ReactNode }[] = [
    { id: "activity", label: "Agent activity", icon: <Activity className="h-4 w-4" /> },
    { id: "documents", label: "Documents", icon: <FileText className="h-4 w-4" /> },
    { id: "leave", label: "Leave requests", icon: <CalendarDays className="h-4 w-4" /> },
    { id: "tickets", label: "Tickets", icon: <TicketIcon className="h-4 w-4" /> },
    { id: "drafts", label: "Email drafts", icon: <Mail className="h-4 w-4" /> },
  ];
  const sum = (o?: Record<string, number>) => Object.values(o ?? {}).reduce((a, b) => a + b, 0);

  return (
    <div className="space-y-5">
      <PageHeader
        title="Admin & activity"
        subtitle="Across all employees. In production this view would require an admin role."
        actions={<Button variant="ghost" onClick={() => setRefreshKey((k) => k + 1)}><RefreshCw className="h-4 w-4" /> Refresh</Button>}
      />
      {stats.error && <ErrorBanner message={stats.error.message} onRetry={stats.reload} />}
      {s && (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Stat icon={<FileText className="h-3.5 w-3.5" />} label="Documents" value={sum(s.documents)} sub={`${s.chunks} chunks indexed${s.documents.failed ? ` · ${s.documents.failed} failed` : ""}`} />
          <Stat icon={<CalendarDays className="h-3.5 w-3.5" />} label="Leave requests" value={sum(s.leave_requests)} sub={`${s.leave_requests.pending ?? 0} pending approval`} />
          <Stat icon={<TicketIcon className="h-3.5 w-3.5" />} label="Tickets" value={sum(s.tickets)} sub={`${(s.tickets.open ?? 0) + (s.tickets.in_progress ?? 0)} open`} />
          <Stat icon={<Wrench className="h-3.5 w-3.5" />} label="Tool calls (24h)" value={s.tool_calls.last_24h} sub={`${s.tool_calls.failed_or_rejected_last_24h} rejected or failed · ${s.tool_calls.total} total`} />
        </div>
      )}
      <div className="flex gap-1 overflow-x-auto border-b border-slate-200" role="tablist">
        {tabs.map((t) => (
          <button
            key={t.id}
            role="tab"
            aria-selected={tab === t.id}
            onClick={() => setTab(t.id)}
            className={`flex items-center gap-1.5 whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium ${
              tab === t.id ? "border-indigo-600 text-indigo-700" : "border-transparent text-slate-500 hover:text-slate-800"
            }`}
          >
            {t.icon} {t.label}
          </button>
        ))}
      </div>
      <div key={refreshKey}>
        {tab === "activity" && <ActivityLog />}
        {tab === "documents" && <DocumentTable />}
        {tab === "leave" && <LeaveTable />}
        {tab === "tickets" && <TicketTable />}
        {tab === "drafts" && <DraftTable />}
      </div>
    </div>
  );
}

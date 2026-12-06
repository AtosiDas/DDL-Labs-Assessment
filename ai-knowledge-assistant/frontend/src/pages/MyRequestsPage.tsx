import { ChevronDown, RefreshCw } from "lucide-react";
import { useState } from "react";
import { api } from "../api/client";
import { ActionCard } from "../components/ActionCard";
import { EmailDraftCard } from "../components/EmailDraftCard";
import { Badge, Button, Card, EmptyState, ErrorBanner, PageHeader, Spinner, TableWrap, td, th } from "../components/ui";
import { useEmployee } from "../context/EmployeeContext";
import { useAsync } from "../hooks/useAsync";
import { capitalize, fmtDateTime, fmtRange } from "../lib/format";

function BalanceCards() {
  const bal = useAsync(() => api.leaveBalance(), []);
  if (bal.loading && !bal.data) return <Spinner />;
  if (bal.error) return <ErrorBanner message={bal.error.message} onRetry={bal.reload} />;
  return (
    <div className="grid gap-3 sm:grid-cols-3">
      {bal.data?.balances.map((b) => (
        <div key={b.leave_type} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm" data-testid="balance-card">
          <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">{capitalize(b.leave_type)} leave · {b.year}</p>
          <p className="mt-1 text-3xl font-semibold text-slate-900">
            {b.available}
            <span className="ml-1 text-sm font-normal text-slate-500">days available</span>
          </p>
          <dl className="mt-2 grid grid-cols-2 gap-x-3 text-xs text-slate-600">
            <dt>Allotted</dt><dd className="text-right">{b.allotted}</dd>
            <dt>Carried in</dt><dd className="text-right">{b.carried_forward_in}</dd>
            <dt>Used</dt><dd className="text-right">{b.used}</dd>
            <dt>Pending approval</dt><dd className="text-right">{b.pending}</dd>
          </dl>
          <p className="mt-2 border-t border-slate-100 pt-2 text-xs text-slate-500">
            {b.carry_forward_allowed
              ? <>Year end: <b className="text-slate-700">{b.projected_carry_forward}</b> carry forward (max {b.max_carry_forward}), <b className="text-slate-700">{b.projected_lapse}</b> lapse</>
              : <>Cannot be carried forward — {b.projected_lapse} would lapse</>}
          </p>
        </div>
      ))}
    </div>
  );
}

export function MyRequestsPage() {
  const { current } = useEmployee();
  const data = useAsync(() => api.myRequests(), []);
  const [openDraft, setOpenDraft] = useState<number | null>(null);
  const [balanceKey, setBalanceKey] = useState(0);
  const r = data.data;

  return (
    <div className="space-y-5">
      <PageHeader
        title="My requests"
        subtitle={`Leave, tickets and email drafts for ${current?.full_name} only.`}
        actions={
          <Button variant="ghost" onClick={() => { void data.reload(); setBalanceKey((k) => k + 1); }} disabled={data.loading}>
            <RefreshCw className="h-4 w-4" /> Refresh
          </Button>
        }
      />
      <BalanceCards key={balanceKey} />

      {data.loading && !r && <Spinner />}
      {data.error && <ErrorBanner message={data.error.message} onRetry={data.reload} />}

      {r && r.pending_actions.length > 0 && (
        <Card title={`Waiting for your confirmation (${r.pending_actions.length})`}>
          <div className="grid gap-3 lg:grid-cols-2">
            {r.pending_actions.map((a) => (
              <ActionCard key={a.id} action={a} onResolved={() => { void data.reload(); setBalanceKey((k) => k + 1); }} />
            ))}
          </div>
        </Card>
      )}

      {r && (
        <>
          <Card title={`Leave requests (${r.leave_requests.length})`}>
            {r.leave_requests.length === 0 ? (
              <EmptyState title="No leave requests" hint="Ask the assistant to apply for leave." />
            ) : (
              <TableWrap>
                <thead>
                  <tr><th className={th}>#</th><th className={th}>Type</th><th className={th}>Dates</th><th className={th}>Days</th><th className={th}>Reason</th><th className={th}>Status</th><th className={th}>Requested</th></tr>
                </thead>
                <tbody>
                  {r.leave_requests.map((l) => (
                    <tr key={l.id}>
                      <td className={td}>{l.id}</td>
                      <td className={td}>{capitalize(l.leave_type)}</td>
                      <td className={td}>{fmtRange(l.start_date, l.end_date)}</td>
                      <td className={td}>{l.num_days}</td>
                      <td className={td}>{l.reason ?? "—"}</td>
                      <td className={td}><Badge value={l.status} /></td>
                      <td className={td}>{fmtDateTime(l.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </TableWrap>
            )}
          </Card>

          <Card title={`Support tickets (${r.tickets.length})`}>
            {r.tickets.length === 0 ? (
              <EmptyState title="No tickets" hint="Describe a problem to the assistant to raise one." />
            ) : (
              <TableWrap>
                <thead>
                  <tr><th className={th}>Ticket</th><th className={th}>Category</th><th className={th}>Priority</th><th className={th}>Subject</th><th className={th}>Status</th><th className={th}>Created</th></tr>
                </thead>
                <tbody>
                  {r.tickets.map((t) => (
                    <tr key={t.id}>
                      <td className={`${td} font-mono text-xs`}>{t.ticket_number}</td>
                      <td className={td}>{t.category}</td>
                      <td className={td}><Badge value={t.priority} /></td>
                      <td className={td}><p className="font-medium">{t.subject}</p><p className="text-xs text-slate-500">{t.description}</p></td>
                      <td className={td}><Badge value={t.status} /></td>
                      <td className={td}>{fmtDateTime(t.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </TableWrap>
            )}
          </Card>

          <Card title={`Email drafts (${r.email_drafts.length})`}>
            {r.email_drafts.length === 0 ? (
              <EmptyState title="No saved drafts" hint="A notification draft to your manager is saved when you confirm a leave request." />
            ) : (
              <ul className="space-y-2">
                {r.email_drafts.map((d) => (
                  <li key={d.id} className="rounded-lg border border-slate-200">
                    <button className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm" onClick={() => setOpenDraft(openDraft === d.id ? null : d.id)}>
                      <span className="flex-1 font-medium text-slate-800">{d.subject}</span>
                      <span className="text-xs text-slate-500">to {d.to_email} · {fmtDateTime(d.created_at)}</span>
                      <ChevronDown className={`h-4 w-4 text-slate-400 ${openDraft === d.id ? "rotate-180" : ""}`} />
                    </button>
                    {openDraft === d.id && <div className="px-3 pb-3"><EmailDraftCard to={d.to_email} subject={d.subject} body={d.body} /></div>}
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </>
      )}
    </div>
  );
}

import { CalendarDays, Check, Ticket as TicketIcon, X } from "lucide-react";
import { useState } from "react";
import { api } from "../api/client";
import type { ActionResponse, PendingAction } from "../api/types";
import { capitalize, errorMessage, fmtDate, fmtDateTime } from "../lib/format";
import { Badge, Button, ErrorBanner } from "./ui";

/**
 * Human-in-the-loop confirmation card. Nothing is written until the user presses Confirm;
 * the backend re-validates the request at that moment.
 */
export function ActionCard({
  action,
  onResolved,
}: {
  action: PendingAction;
  onResolved?: (res: ActionResponse) => void;
}) {
  const [state, setState] = useState<PendingAction>(action);
  const [busy, setBusy] = useState<"confirm" | "cancel" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const isLeave = state.action_type === "create_leave_request";
  const d = state.details as Record<string, unknown>;

  async function act(kind: "confirm" | "cancel") {
    setBusy(kind);
    setError(null);
    try {
      const res = kind === "confirm" ? await api.confirmAction(state.id) : await api.cancelAction(state.id);
      setState(res.action);
      onResolved?.(res);
    } catch (e) {
      // e.g. 409 expired / already handled, or a business rule that changed since the request was prepared
      setError(errorMessage(e));
    } finally {
      setBusy(null);
    }
  }

  const rows: [string, string][] = isLeave
    ? [
        ["Leave type", capitalize(String(d.leave_type ?? ""))],
        ["Dates", d.start_date === d.end_date ? fmtDate(String(d.start_date)) : `${fmtDate(String(d.start_date))} – ${fmtDate(String(d.end_date))}`],
        ["Working days", String(d.num_days ?? "")],
        ["Balance", `${d.available_before} → ${d.available_after} day(s) available`],
        ["Notice rule", String(d.notice_rule ?? "")],
        ...(d.reason ? ([["Reason", String(d.reason)]] as [string, string][]) : []),
      ]
    : [
        ["Category", String(d.category ?? "")],
        ["Priority", String(d.priority ?? "")],
        ["Subject", String(d.subject ?? "")],
        ["Description", String(d.description ?? "")],
      ];
  const warnings = (d.warnings as string[] | undefined) ?? [];

  return (
    <div className="mt-3 overflow-hidden rounded-xl border border-amber-300 bg-amber-50/60" data-testid="action-card">
      <div className="flex items-center justify-between gap-2 border-b border-amber-200 bg-amber-100/70 px-4 py-2">
        <div className="flex items-center gap-2 text-sm font-semibold text-amber-900">
          {isLeave ? <CalendarDays className="h-4 w-4" /> : <TicketIcon className="h-4 w-4" />}
          {isLeave ? "Confirm leave request" : "Confirm support ticket"}
        </div>
        <Badge value={state.status} />
      </div>
      <div className="px-4 py-3">
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm">
          {rows.map(([k, v]) => (
            <div key={k} className="contents">
              <dt className="text-slate-500">{k}</dt>
              <dd className="break-words text-slate-800">{v}</dd>
            </div>
          ))}
        </dl>
        {warnings.map((w) => (
          <p key={w} className="mt-2 text-xs text-amber-800">⚠ {w}</p>
        ))}
        {error && <div className="mt-3"><ErrorBanner message={error} /></div>}
        {state.status === "pending" ? (
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <Button variant="primary" onClick={() => act("confirm")} disabled={busy !== null} data-testid="confirm-action">
              <Check className="h-4 w-4" /> {busy === "confirm" ? "Submitting…" : "Confirm"}
            </Button>
            <Button onClick={() => act("cancel")} disabled={busy !== null}>
              <X className="h-4 w-4" /> {busy === "cancel" ? "Cancelling…" : "Cancel"}
            </Button>
            {state.expires_at && (
              <span className="text-xs text-slate-500">Expires {fmtDateTime(state.expires_at)}</span>
            )}
          </div>
        ) : (
          <p className="mt-3 text-xs text-slate-600">
            {state.status === "confirmed" && "Submitted — written to the database."}
            {state.status === "cancelled" && "Cancelled — nothing was written."}
            {state.status === "expired" && "Expired — ask the assistant again."}
            {state.status === "failed" && `Could not be completed${state.result?.error ? `: ${state.result.error}` : "."}`}
          </p>
        )}
      </div>
    </div>
  );
}

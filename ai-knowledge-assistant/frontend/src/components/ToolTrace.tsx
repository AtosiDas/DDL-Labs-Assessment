import { CheckCircle2, ChevronDown, CircleAlert, Clock, Loader2, Wrench, XCircle } from "lucide-react";
import { useState } from "react";
import { toolLabel } from "../lib/format";
import { JsonBlock } from "./ui";

export interface TraceStep {
  tool: string;
  status: string; // running | success | awaiting_confirmation | validation_error | error
  summary?: string;
  input?: Record<string, unknown>;
}

function StatusIcon({ status }: { status: string }) {
  if (status === "running") return <Loader2 className="h-4 w-4 animate-spin text-sky-600" />;
  if (status === "success") return <CheckCircle2 className="h-4 w-4 text-emerald-600" />;
  if (status === "awaiting_confirmation") return <Clock className="h-4 w-4 text-amber-600" />;
  if (status === "validation_error") return <CircleAlert className="h-4 w-4 text-orange-600" />;
  return <XCircle className="h-4 w-4 text-red-600" />;
}

/** "Actions taken" — the tools the agent called for this answer, shown live while streaming. */
export function ToolTrace({ steps, live = false }: { steps: TraceStep[]; live?: boolean }) {
  const [expanded, setExpanded] = useState(true); // visible by default: users should see what the agent did
  const [detail, setDetail] = useState<number | null>(null);
  if (!steps.length) return null;
  const show = live || expanded;
  return (
    <div className="mb-2 rounded-lg border border-slate-200 bg-slate-50/80 text-sm" data-testid="tool-trace">
      <button
        className="flex w-full items-center gap-2 px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-slate-500"
        onClick={() => setExpanded(!expanded)}
        aria-expanded={show}
      >
        <Wrench className="h-3.5 w-3.5" /> Actions taken ({steps.length})
        {!live && <ChevronDown className={`ml-auto h-4 w-4 transition-transform ${show ? "rotate-180" : ""}`} />}
      </button>
      {show && (
        <ol className="space-y-1 px-3 pb-2">
          {steps.map((s, i) => (
            <li key={i}>
              <button
                className="flex w-full items-start gap-2 rounded px-1 py-0.5 text-left hover:bg-slate-100"
                onClick={() => setDetail(detail === i ? null : i)}
              >
                <span className="mt-0.5"><StatusIcon status={s.status} /></span>
                <span className="flex-1">
                  <span className="font-medium text-slate-700">{toolLabel(s.tool)}</span>
                  {s.summary && <span className="text-slate-500"> — {s.summary}</span>}
                  <span className="ml-1 font-mono text-[11px] text-slate-400">{s.tool}()</span>
                </span>
              </button>
              {detail === i && s.input && (
                <div className="ml-7 mt-1"><JsonBlock value={s.input} /></div>
              )}
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

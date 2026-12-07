import { BookOpen, ChevronDown, ShieldAlert } from "lucide-react";
import { useState } from "react";
import type { Source } from "../api/types";
import { fmtDateTime } from "../lib/format";

/** Citations under an answer; each expands to show the retrieved passage that was given to the model. */
export function SourceList({ sources }: { sources: Source[] }) {
  const [open, setOpen] = useState<number | null>(null);
  if (!sources.length) return null;
  return (
    <div className="mt-3" data-testid="sources">
      <p className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500">
        <BookOpen className="h-3.5 w-3.5" /> Sources ({sources.length})
      </p>
      <ul className="space-y-1.5">
        {sources.map((s, i) => (
          <li key={s.chunk_id} className="rounded-lg border border-slate-200 bg-white">
            <button
              className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm"
              onClick={() => setOpen(open === i ? null : i)}
              aria-expanded={open === i}
            >
              <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded bg-indigo-50 text-[11px] font-semibold text-indigo-700">
                {i + 1}
              </span>
              <span className="flex-1 truncate text-slate-800">{s.citation}</span>
              {s.injection_flagged && (
                <span title="This passage contained instructions addressed to the AI; they were removed and ignored.">
                  <ShieldAlert className="h-4 w-4 text-red-500" />
                </span>
              )}
              <span className="text-xs tabular-nums text-slate-400">{s.score.toFixed(2)}</span>
              <ChevronDown className={`h-4 w-4 text-slate-400 transition-transform ${open === i ? "rotate-180" : ""}`} />
            </button>
            {open === i && (
              <div className="border-t border-slate-100 px-3 py-2">
                {s.injection_flagged && (
                  <p className="mb-2 rounded bg-red-50 px-2 py-1 text-xs text-red-700">
                    Prompt-injection guard: instruction-like text in this passage was removed before the model saw it.
                  </p>
                )}
                <p className="whitespace-pre-wrap text-sm leading-relaxed text-slate-700">{s.content}</p>
                <p className="mt-2 text-xs text-slate-400">
                  {s.document_name}
                  {s.document_uploaded_at && <> · uploaded {fmtDateTime(s.document_uploaded_at)}</>}
                  {" "}· similarity {s.score.toFixed(3)}
                </p>
              </div>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

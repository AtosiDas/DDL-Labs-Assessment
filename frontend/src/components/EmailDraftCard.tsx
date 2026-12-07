import { Check, Copy, Mail } from "lucide-react";
import { useState } from "react";
import { Button } from "./ui";

export function EmailDraftCard({ to, toName, subject, body }: {
  to: string;
  toName?: string;
  subject: string;
  body: string;
}) {
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(`To: ${to}\nSubject: ${subject}\n\n${body}`);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      /* clipboard blocked — the text is still selectable */
    }
  }

  return (
    <div className="mt-3 overflow-hidden rounded-xl border border-slate-200 bg-white">
      <div className="flex items-center justify-between gap-2 border-b border-slate-100 bg-slate-50 px-4 py-2">
        <div className="flex items-center gap-2 text-sm font-semibold text-slate-800">
          <Mail className="h-4 w-4 text-indigo-600" /> Email draft
          <span className="rounded-full bg-slate-200 px-2 py-0.5 text-[11px] font-medium text-slate-600">not sent</span>
        </div>
        <Button size="sm" variant="ghost" onClick={copy}>
          {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />} {copied ? "Copied" : "Copy"}
        </Button>
      </div>
      <div className="space-y-1 px-4 py-3 text-sm">
        <p><span className="text-slate-500">To:</span> {toName ? `${toName} <${to}>` : to}</p>
        <p><span className="text-slate-500">Subject:</span> {subject}</p>
        <pre className="mt-2 whitespace-pre-wrap font-sans text-slate-700">{body}</pre>
      </div>
    </div>
  );
}

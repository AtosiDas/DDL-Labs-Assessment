import { AlertTriangle, Bot, Loader2, MessageSquarePlus, RotateCcw, Send, User } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { api, streamChat } from "../api/client";
import type { ActionResponse, ChatResponse, EmailDraft, PendingAction, Source, ToolCallTrace } from "../api/types";
import { ActionCard } from "../components/ActionCard";
import { EmailDraftCard } from "../components/EmailDraftCard";
import { SourceList } from "../components/SourceList";
import { ToolTrace, type TraceStep } from "../components/ToolTrace";
import { Spinner } from "../components/ui";
import { useEmployee } from "../context/EmployeeContext";
import { useAsync } from "../hooks/useAsync";
import { errorMessage, fmtDateTime } from "../lib/format";

const MAX_CHARS = 2000;

const SUGGESTIONS = [
  { label: "Policy question", text: "What is the reimbursement limit for hotel stays in metro cities?" },
  { label: "My leave balance", text: "How many leaves do I have left?" },
  { label: "Carry forward?", text: "Can I carry forward my remaining leaves to next year?" },
  { label: "Apply for leave", text: "Apply for two days of casual leave from 10 December for a family function." },
  { label: "IT ticket + email", text: "My laptop is not charging. Raise an IT ticket and draft an email to my manager." },
  { label: "Not in the docs", text: "What is the office wifi password?" },
];

interface UserItem {
  kind: "user";
  key: string;
  text: string;
}
interface AssistantItem {
  kind: "assistant";
  key: string;
  text: string;
  sources: Source[];
  steps: TraceStep[];
  actions: PendingAction[];
  drafts: EmailDraft[];
  error?: string | null;
  streaming?: boolean;
  retryText?: string;
}
type Item = UserItem | AssistantItem;

let keySeq = 0;
const newKey = () => `k${++keySeq}`;

function traceToSteps(trace: ToolCallTrace[] | null | undefined): TraceStep[] {
  return (trace ?? [])
    .filter((t) => t.tool !== "pending_actions")
    .map((t) => ({ tool: t.tool, status: t.status, summary: t.summary, input: t.input }));
}

function draftsFromTrace(trace: ToolCallTrace[] | null | undefined): EmailDraft[] {
  const out: EmailDraft[] = [];
  for (const t of trace ?? []) {
    const o = t.output as Record<string, unknown> | undefined;
    if (t.tool === "draft_email" && o?.draft) out.push(o.draft as EmailDraft);
    if (t.tool === "execute:create_leave_request" && o?.email_draft) out.push(o.email_draft as EmailDraft);
  }
  return out;
}

function fromChatResponse(r: ChatResponse, key: string, retryText: string): AssistantItem {
  return {
    kind: "assistant",
    key,
    text: r.answer,
    sources: r.sources,
    steps: traceToSteps(r.tool_calls),
    actions: r.pending_actions,
    drafts: r.email_drafts,
    error: r.error?.message ?? null,
    streaming: false,
    retryText: r.error ? retryText : undefined,
  };
}

function AssistantBubble({ item, onResolved, onRetry }: {
  item: AssistantItem;
  onResolved: (res: ActionResponse) => void;
  onRetry: (text: string) => void;
}) {
  const thinking = item.streaming && !item.text && !item.steps.length;
  return (
    <div className="flex gap-3" data-testid="assistant-message">
      <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-indigo-600 text-white">
        <Bot className="h-4 w-4" />
      </div>
      <div className="min-w-0 flex-1 rounded-2xl rounded-tl-sm border border-slate-200 bg-white px-4 py-3 shadow-sm">
        <ToolTrace steps={item.steps} live={item.streaming} />
        {thinking && <Spinner label="Thinking…" />}
        {item.error && !item.text && (
          <p className="flex items-center gap-2 text-sm text-red-700"><AlertTriangle className="h-4 w-4" /> {item.error}</p>
        )}
        {item.text && (
          <div className="chat-md text-sm leading-relaxed text-slate-800">
            <ReactMarkdown remarkPlugins={[remarkGfm]}>{item.text}</ReactMarkdown>
            {item.streaming && <span className="ml-0.5 inline-block h-4 w-1.5 animate-pulse bg-indigo-400 align-middle" />}
          </div>
        )}
        {item.error && item.retryText && !item.streaming && (
          <button
            onClick={() => onRetry(item.retryText!)}
            className="mt-2 inline-flex items-center gap-1 text-sm font-medium text-indigo-600 hover:underline"
          >
            <RotateCcw className="h-3.5 w-3.5" /> Try again
          </button>
        )}
        {!item.streaming && (
          <>
            {item.actions.map((a) => <ActionCard key={a.id} action={a} onResolved={onResolved} />)}
            {item.drafts.map((d, i) => (
              <EmailDraftCard key={i} to={d.to_email} toName={d.to_name} subject={d.subject} body={d.body} />
            ))}
            <SourceList sources={item.sources} />
          </>
        )}
      </div>
    </div>
  );
}

export function ChatPage() {
  const { current } = useEmployee();
  const [convId, setConvId] = useState<string | null>(null);
  const [items, setItems] = useState<Item[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [loadingConv, setLoadingConv] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const convs = useAsync(() => api.conversations(), []);
  const bottomRef = useRef<HTMLDivElement>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => () => abortRef.current?.abort(), []);
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [items]);

  const patch = useCallback((key: string, fn: (a: AssistantItem) => AssistantItem) => {
    setItems((prev) => prev.map((it) => (it.key === key && it.kind === "assistant" ? fn(it) : it)));
  }, []);

  async function send(raw: string) {
    const text = raw.trim();
    if (!text || busy) return;
    if (text.length > MAX_CHARS) return;
    setInput("");
    setBusy(true);
    const aKey = newKey();
    setItems((prev) => [
      ...prev,
      { kind: "user", key: newKey(), text },
      { kind: "assistant", key: aKey, text: "", sources: [], steps: [], actions: [], drafts: [], streaming: true },
    ]);
    const controller = new AbortController();
    abortRef.current = controller;
    try {
      await streamChat(
        text,
        convId,
        (ev) => {
          switch (ev.event) {
            case "conversation":
              setConvId(ev.data.conversation_id);
              break;
            case "tool_start":
              patch(aKey, (a) => ({ ...a, steps: [...a.steps, { tool: ev.data.tool, status: "running", input: ev.data.input }] }));
              break;
            case "tool_end":
              patch(aKey, (a) => {
                const steps = [...a.steps];
                const i = steps.map((s) => s.tool).lastIndexOf(ev.data.tool);
                if (i >= 0) steps[i] = { ...steps[i], status: ev.data.status, summary: ev.data.summary };
                return { ...a, steps };
              });
              break;
            case "token":
              patch(aKey, (a) => ({ ...a, text: a.text + ev.data.text }));
              break;
            case "done":
              patch(aKey, () => fromChatResponse(ev.data, aKey, text));
              setConvId(ev.data.conversation_id);
              break;
            case "error":
              patch(aKey, (a) => ({ ...a, streaming: false, error: ev.data.message, retryText: text }));
              break;
          }
        },
        controller.signal,
      );
      // Stream ended without a "done" (e.g. connection dropped): stop the spinner.
      patch(aKey, (a) => (a.streaming ? { ...a, streaming: false, error: a.error ?? "The response was interrupted.", retryText: text } : a));
    } catch (e) {
      if ((e as Error).name !== "AbortError") {
        patch(aKey, (a) => ({ ...a, streaming: false, error: errorMessage(e), retryText: text }));
      }
    } finally {
      setBusy(false);
      void convs.reload();
    }
  }

  async function openConversation(id: string) {
    if (busy) return;
    setLoadingConv(true);
    setLoadError(null);
    try {
      const c = await api.conversation(id);
      const byId = new Map(c.pending_actions.map((p) => [p.id, p]));
      setItems(
        c.messages.map<Item>((m) => {
          if (m.role === "user") return { kind: "user", key: newKey(), text: m.content };
          const ids = m.tool_calls?.find((t) => t.tool === "pending_actions")?.ids ?? [];
          return {
            kind: "assistant",
            key: newKey(),
            text: m.content,
            sources: m.sources ?? [],
            steps: traceToSteps(m.tool_calls).filter((s) => !s.tool.includes(":")),
            actions: ids.map((i) => byId.get(i)).filter((p): p is PendingAction => !!p),
            drafts: draftsFromTrace(m.tool_calls),
          };
        }),
      );
      setConvId(c.id);
    } catch (e) {
      setLoadError(errorMessage(e));
    } finally {
      setLoadingConv(false);
    }
  }

  function newChat() {
    abortRef.current?.abort();
    setConvId(null);
    setItems([]);
    setLoadError(null);
  }

  function onResolved(res: ActionResponse) {
    const draft = res.result?.email_draft as EmailDraft | undefined;
    setItems((prev) => [
      ...prev,
      { kind: "assistant", key: newKey(), text: res.message, sources: [], steps: [], actions: [], drafts: draft ? [draft] : [] },
    ]);
  }

  return (
    <div className="grid h-[calc(100vh-7.5rem)] min-h-[520px] grid-cols-1 gap-4 lg:grid-cols-[16rem_1fr]">
      {/* Conversation history */}
      <aside className="hidden flex-col overflow-hidden rounded-xl border border-slate-200 bg-white lg:flex">
        <div className="border-b border-slate-100 p-3">
          <button
            onClick={newChat}
            className="flex w-full items-center justify-center gap-2 rounded-lg bg-indigo-600 px-3 py-2 text-sm font-medium text-white hover:bg-indigo-700"
          >
            <MessageSquarePlus className="h-4 w-4" /> New chat
          </button>
        </div>
        <div className="flex-1 overflow-y-auto p-2">
          <p className="px-2 py-1 text-xs font-semibold uppercase tracking-wide text-slate-400">History</p>
          {convs.loading && !convs.data && <Spinner className="px-2" />}
          {convs.error && <p className="px-2 text-xs text-red-600">{convs.error.message}</p>}
          {convs.data?.length === 0 && <p className="px-2 text-xs text-slate-400">No conversations yet.</p>}
          {convs.data?.map((c) => (
            <button
              key={c.id}
              onClick={() => openConversation(c.id)}
              className={`mb-0.5 w-full rounded-lg px-2 py-1.5 text-left text-sm ${
                c.id === convId ? "bg-indigo-50 text-indigo-800" : "text-slate-700 hover:bg-slate-100"
              }`}
            >
              <span className="line-clamp-1">{c.title || "Untitled"}</span>
              <span className="text-[11px] text-slate-400">{fmtDateTime(c.updated_at)}</span>
            </button>
          ))}
        </div>
      </aside>

      {/* Chat panel */}
      <section className="flex min-h-0 flex-col overflow-hidden rounded-xl border border-slate-200 bg-slate-50">
        <div className="flex items-center justify-between border-b border-slate-200 bg-white px-4 py-2.5">
          <div className="text-sm">
            <span className="font-medium text-slate-800">{current?.full_name}</span>
            <span className="text-slate-500"> · {current?.designation}, {current?.department}</span>
          </div>
          <button onClick={newChat} className="whitespace-nowrap text-sm font-medium text-indigo-600 hover:underline lg:hidden">New chat</button>
        </div>

        <div className="flex-1 space-y-5 overflow-y-auto px-4 py-5" aria-live="polite">
          {loadingConv && <Spinner label="Loading conversation…" />}
          {loadError && <p className="text-sm text-red-600">{loadError}</p>}
          {!items.length && !loadingConv && (
            <div className="mx-auto max-w-2xl pt-6 text-center">
              <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-indigo-600 text-white">
                <Bot className="h-6 w-6" />
              </div>
              <h2 className="text-lg font-semibold text-slate-900">Hi {current?.full_name.split(" ")[0]}, how can I help?</h2>
              <p className="mt-1 text-sm text-slate-500">
                Ask about company policies, check your leave, apply for leave or raise a ticket. Every action needs your confirmation.
              </p>
              <div className="mt-5 grid gap-2 sm:grid-cols-2">
                {SUGGESTIONS.map((s) => (
                  <button
                    key={s.label}
                    onClick={() => send(s.text)}
                    className="rounded-xl border border-slate-200 bg-white p-3 text-left text-sm shadow-sm hover:border-indigo-300 hover:bg-indigo-50/40"
                  >
                    <span className="block text-xs font-semibold text-indigo-600">{s.label}</span>
                    <span className="text-slate-700">{s.text}</span>
                  </button>
                ))}
              </div>
            </div>
          )}
          {items.map((it) =>
            it.kind === "user" ? (
              <div key={it.key} className="flex justify-end gap-3" data-testid="user-message">
                <div className="max-w-[80%] whitespace-pre-wrap rounded-2xl rounded-tr-sm bg-indigo-600 px-4 py-2.5 text-sm text-white">
                  {it.text}
                </div>
                <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-slate-200 text-slate-600">
                  <User className="h-4 w-4" />
                </div>
              </div>
            ) : (
              <AssistantBubble key={it.key} item={it} onResolved={onResolved} onRetry={send} />
            ),
          )}
          <div ref={bottomRef} />
        </div>

        <form
          className="border-t border-slate-200 bg-white p-3"
          onSubmit={(e) => {
            e.preventDefault();
            void send(input);
          }}
        >
          <div className="flex items-end gap-2">
            <textarea
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void send(input);
                }
              }}
              rows={1}
              placeholder="Ask a question or request an action…  (Enter to send, Shift+Enter for a new line)"
              className="max-h-40 min-h-[44px] flex-1 resize-y rounded-xl border border-slate-300 px-3 py-2.5 text-sm focus:border-indigo-500 focus:outline-none"
              aria-label="Message"
              data-testid="chat-input"
            />
            <button
              type="submit"
              disabled={busy || !input.trim() || input.length > MAX_CHARS}
              className="flex h-11 w-11 items-center justify-center rounded-xl bg-indigo-600 text-white hover:bg-indigo-700 disabled:bg-indigo-300"
              aria-label="Send"
            >
              {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
            </button>
          </div>
          {input.length > MAX_CHARS * 0.9 && (
            <p className={`mt-1 text-right text-xs ${input.length > MAX_CHARS ? "text-red-600" : "text-slate-400"}`}>
              {input.length}/{MAX_CHARS}
            </p>
          )}
        </form>
      </section>
    </div>
  );
}

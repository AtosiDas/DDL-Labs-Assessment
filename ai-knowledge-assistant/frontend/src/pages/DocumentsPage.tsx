import { ChevronDown, FileUp, Library, RefreshCw, Trash2 } from "lucide-react";
import { Fragment, useRef, useState } from "react";
import { api } from "../api/client";
import type { DocumentDetail, IngestResponse } from "../api/types";
import { Badge, Button, Card, EmptyState, ErrorBanner, PageHeader, Spinner, TableWrap, td, th } from "../components/ui";
import { useAsync } from "../hooks/useAsync";
import { errorMessage, fmtDateTime } from "../lib/format";

const ACCEPT = ".pdf,.docx,.txt,.md,.markdown";
const MAX_MB = 10;

export function DocumentsPage() {
  const docs = useAsync(() => api.documents(), []);
  const fileRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const [openId, setOpenId] = useState<number | null>(null);
  const [detail, setDetail] = useState<DocumentDetail | null>(null);
  const [detailError, setDetailError] = useState<string | null>(null);

  function describe(r: IngestResponse) {
    const verb = { created: "Indexed", updated: "Re-indexed (new version)", unchanged: "Unchanged —" }[r.action] ?? r.action;
    return `${verb} ${r.document.original_name}: ${r.document.chunk_count} chunks, version ${r.document.version}. ` +
      (r.action === "unchanged" ? "" : "It is searchable now.");
  }

  async function run(label: string, fn: () => Promise<string>) {
    setBusy(label);
    setNotice(null);
    try {
      setNotice({ kind: "ok", text: await fn() });
      await docs.reload();
      if (openId !== null) await toggle(openId, true);
    } catch (e) {
      setNotice({ kind: "error", text: errorMessage(e) });
      await docs.reload();
    } finally {
      setBusy(null);
    }
  }

  async function upload() {
    if (!file) return;
    if (file.size > MAX_MB * 1024 * 1024) {
      setNotice({ kind: "error", text: `File is larger than ${MAX_MB} MB.` });
      return;
    }
    await run("upload", async () => {
      const r = await api.uploadDocument(file);
      setFile(null);
      if (fileRef.current) fileRef.current.value = "";
      return describe(r);
    });
  }

  async function toggle(id: number, refresh = false) {
    if (openId === id && !refresh) {
      setOpenId(null);
      return;
    }
    setOpenId(id);
    setDetail(null);
    setDetailError(null);
    try {
      setDetail(await api.document(id));
    } catch (e) {
      setDetailError(errorMessage(e));
    }
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title="Knowledge base"
        subtitle="Upload and manage the company documents the assistant answers from. New or updated documents are searchable immediately."
        actions={
          <>
            <Button onClick={() => run("samples", async () => {
              const rs = await api.ingestSamples();
              const changed = rs.filter((r) => r.action !== "unchanged").length;
              return `Sample documents processed: ${changed} indexed or updated, ${rs.length - changed} unchanged.`;
            })} disabled={busy !== null}>
              <Library className="h-4 w-4" /> {busy === "samples" ? "Ingesting…" : "Ingest sample documents"}
            </Button>
            <Button variant="ghost" onClick={() => docs.reload()} disabled={docs.loading}>
              <RefreshCw className="h-4 w-4" /> Refresh
            </Button>
          </>
        }
      />

      <Card title="Upload a document">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
          <label className="flex flex-1 cursor-pointer items-center gap-3 rounded-lg border-2 border-dashed border-slate-300 px-4 py-3 hover:border-indigo-400">
            <FileUp className="h-5 w-5 text-indigo-600" />
            <span className="text-sm text-slate-600">
              {file ? <><span className="font-medium text-slate-800">{file.name}</span> ({(file.size / 1024).toFixed(0)} KB)</>
                : <>Choose a PDF, DOCX, TXT or Markdown file (max {MAX_MB} MB)</>}
            </span>
            <input
              ref={fileRef}
              type="file"
              accept={ACCEPT}
              className="sr-only"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              data-testid="file-input"
            />
          </label>
          <Button variant="primary" onClick={upload} disabled={!file || busy !== null} data-testid="upload-button">
            {busy === "upload" ? "Uploading & indexing…" : "Upload & index"}
          </Button>
        </div>
        <p className="mt-2 text-xs text-slate-500">Uploading a file with the same name as an existing document replaces it with a new version.</p>
        {notice && (
          <div className="mt-3">
            {notice.kind === "ok"
              ? <p className="rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800" role="status">{notice.text}</p>
              : <ErrorBanner message={notice.text} />}
          </div>
        )}
      </Card>

      <Card title={`Indexed documents${docs.data ? ` (${docs.data.length})` : ""}`}>
        {docs.loading && !docs.data && <Spinner />}
        {docs.error && <ErrorBanner message={docs.error.message} onRetry={docs.reload} />}
        {docs.data?.length === 0 && (
          <EmptyState title="No documents yet" hint="Upload a file or click “Ingest sample documents”." />
        )}
        {!!docs.data?.length && (
          <TableWrap>
            <thead>
              <tr>
                <th className={th}>Document</th>
                <th className={th}>Type</th>
                <th className={th}>Status</th>
                <th className={th}>Chunks</th>
                <th className={th}>Version</th>
                <th className={th}>Uploaded</th>
                <th className={`${th} text-right`}>Actions</th>
              </tr>
            </thead>
            <tbody>
              {docs.data.map((d) => (
                <Fragment key={d.id}>
                  <tr className="hover:bg-slate-50">
                    <td className={td}>
                      <button className="flex items-center gap-1.5 text-left font-medium text-slate-800 hover:text-indigo-700" onClick={() => toggle(d.id)}>
                        <ChevronDown className={`h-4 w-4 shrink-0 transition-transform ${openId === d.id ? "rotate-180" : ""}`} />
                        {d.title}
                      </button>
                      <p className="ml-5.5 text-xs text-slate-500">{d.original_name}</p>
                      {d.error_message && <p className="ml-5.5 mt-1 text-xs text-red-600">{d.error_message}</p>}
                    </td>
                    <td className={td}><span className="uppercase">{d.file_type}</span></td>
                    <td className={td}><Badge value={d.status} /></td>
                    <td className={td}>{d.chunk_count}</td>
                    <td className={td}>v{d.version}</td>
                    <td className={td}>{fmtDateTime(d.uploaded_at)}</td>
                    <td className={`${td} whitespace-nowrap text-right`}>
                      <Button size="sm" variant="ghost" disabled={busy !== null}
                        onClick={() => run(`re${d.id}`, async () => describe(await api.reindexDocument(d.id)))}>
                        <RefreshCw className="h-3.5 w-3.5" /> Re-index
                      </Button>
                      <Button size="sm" variant="danger" className="ml-1" disabled={busy !== null}
                        onClick={() => {
                          if (window.confirm(`Delete “${d.title}”? Its chunks are removed from search immediately.`)) {
                            void run(`del${d.id}`, async () => {
                              await api.deleteDocument(d.id);
                              if (openId === d.id) setOpenId(null);
                              return `Deleted ${d.original_name}.`;
                            });
                          }
                        }}>
                        <Trash2 className="h-3.5 w-3.5" /> Delete
                      </Button>
                    </td>
                  </tr>
                  {openId === d.id && (
                    <tr>
                      <td colSpan={7} className="border-b border-slate-100 bg-slate-50 px-3 py-3">
                        {detailError && <ErrorBanner message={detailError} />}
                        {!detail && !detailError && <Spinner label="Loading chunks…" />}
                        {detail && (
                          <div className="max-h-96 space-y-2 overflow-y-auto">
                            {detail.chunks.map((c) => (
                              <div key={c.id} className="rounded-lg border border-slate-200 bg-white p-3">
                                <p className="mb-1 text-xs text-slate-500">
                                  #{c.chunk_index} · {c.section ?? "—"}{c.page ? ` · page ${c.page}` : ""} · {c.token_count} tokens
                                </p>
                                <p className="whitespace-pre-wrap text-sm text-slate-700">{c.content}</p>
                              </div>
                            ))}
                          </div>
                        )}
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </TableWrap>
        )}
      </Card>
    </div>
  );
}

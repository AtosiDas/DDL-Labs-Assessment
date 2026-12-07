# Frontend — Acme Employee Assistant

React 19 + TypeScript + Vite + Tailwind CSS v4 + React Router.

```powershell
cd frontend
npm install
npm run dev          # http://localhost:5173  (backend must be running on :8000)
npm run typecheck    # strict TypeScript check
npm run build        # production build into dist/
```

The dev server proxies `/api/*` to `http://localhost:8000` (override with `VITE_API_PROXY_TARGET` in
`frontend/.env`), so there are no CORS issues and streaming responses pass straight through.

## Pages

| Route | Page | What it shows |
|---|---|---|
| `/` | Chat | Streaming answers, live "Actions taken" trace, citations with the retrieved passage, confirm/cancel cards, email draft cards, conversation history |
| `/requests` | My Requests | Leave balance cards (incl. carry-forward projection), pending confirmations, leave requests, tickets, email drafts — for the selected employee only |
| `/documents` | Documents | Upload (PDF/DOCX/TXT/MD), status/chunks/version, view chunks, re-index, delete, ingest samples |
| `/admin` | Admin | Stats, agent tool-call log (input/output per call, filters), all leave requests, tickets, email drafts |

The employee switcher in the header sets the `X-Employee-Id` header for every request; the backend scopes all
employee data to it. Pages re-mount when the employee changes, so no data from the previous user remains on screen.

## Structure

```
src/
  api/          client.ts (fetch wrapper, uniform errors, SSE stream parser), types.ts
  context/      EmployeeContext.tsx (active employee)
  hooks/        useAsync.ts (loading / error / reload)
  components/   Layout, ActionCard, EmailDraftCard, SourceList, ToolTrace, ui (Badge, Card, Spinner, ...)
  pages/        ChatPage, MyRequestsPage, DocumentsPage, AdminPage
  lib/          format.ts
```

import { Bot, FileText, LayoutDashboard, ListChecks, Menu, MessageSquare, X } from "lucide-react";
import { useState } from "react";
import { NavLink, Outlet } from "react-router-dom";
import { api } from "../api/client";
import { useEmployee } from "../context/EmployeeContext";
import { useAsync } from "../hooks/useAsync";

const NAV = [
  { to: "/", label: "Chat", icon: MessageSquare, end: true },
  { to: "/requests", label: "My Requests", icon: ListChecks },
  { to: "/documents", label: "Documents", icon: FileText },
  { to: "/admin", label: "Admin", icon: LayoutDashboard },
];

function HealthDot() {
  const { data, error } = useAsync(() => api.health(), []);
  const ok = data?.status === "ok" && data.pgvector !== "missing";
  const title = error
    ? `Backend unreachable: ${error.message}`
    : data
      ? `DB: ${data.database} · pgvector ${data.pgvector} · ${data.indexed_chunks ?? 0} chunks · ${data.embedding_model}`
      : "Checking backend…";
  return (
    <span className="flex items-center gap-1.5 text-xs text-slate-500" title={title}>
      <span className={`h-2 w-2 rounded-full ${error ? "bg-red-500" : ok ? "bg-emerald-500" : data ? "bg-amber-500" : "bg-slate-300"}`} />
      <span className="hidden lg:inline">{error ? "Backend offline" : ok ? "Online" : data ? "Degraded" : "…"}</span>
    </span>
  );
}

function EmployeeSwitcher() {
  const { employees, current, setCurrent, loading } = useEmployee();
  return (
    <label className="flex items-center gap-2 text-sm">
      <span className="hidden text-slate-500 sm:inline">Signed in as</span>
      <select
        className="max-w-[14rem] rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-sm text-slate-800 focus:border-indigo-500 focus:outline-none"
        value={current?.employee_code ?? ""}
        onChange={(e) => setCurrent(e.target.value)}
        disabled={loading || !employees.length}
        aria-label="Switch employee"
        data-testid="employee-switcher"
      >
        {employees.map((e) => (
          <option key={e.employee_code} value={e.employee_code}>
            {e.full_name} ({e.employee_code}) — {e.designation}
          </option>
        ))}
      </select>
    </label>
  );
}

export function Layout() {
  const [menuOpen, setMenuOpen] = useState(false);
  const { current, error, retry } = useEmployee();
  const link = ({ isActive }: { isActive: boolean }) =>
    `flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium ${
      isActive ? "bg-indigo-50 text-indigo-700" : "text-slate-600 hover:bg-slate-100"
    }`;

  return (
    <div className="flex min-h-screen flex-col">
      <header className="sticky top-0 z-20 border-b border-slate-200 bg-white/95 backdrop-blur">
        <div className="mx-auto flex h-14 max-w-7xl items-center gap-3 px-4">
          <button className="rounded p-1 md:hidden" onClick={() => setMenuOpen(!menuOpen)} aria-label="Menu">
            {menuOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
          </button>
          <div className="flex items-center gap-2 font-semibold text-slate-900">
            <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-600 text-white">
              <Bot className="h-5 w-5" />
            </span>
            <span className="hidden sm:inline">Acme Employee Assistant</span>
          </div>
          <nav className="ml-4 hidden gap-1 md:flex">
            {NAV.map(({ to, label, icon: Icon, end }) => (
              <NavLink key={to} to={to} end={end} className={link}>
                <Icon className="h-4 w-4" /> {label}
              </NavLink>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-4">
            <HealthDot />
            <EmployeeSwitcher />
          </div>
        </div>
        {menuOpen && (
          <nav className="flex flex-col gap-1 border-t border-slate-100 px-4 py-2 md:hidden">
            {NAV.map(({ to, label, icon: Icon, end }) => (
              <NavLink key={to} to={to} end={end} className={link} onClick={() => setMenuOpen(false)}>
                <Icon className="h-4 w-4" /> {label}
              </NavLink>
            ))}
          </nav>
        )}
      </header>
      <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-5">
        {error ? (
          <div className="mx-auto max-w-lg rounded-xl border border-red-200 bg-white p-6 text-center">
            <p className="font-semibold text-red-700">Cannot load employees</p>
            <p className="mt-1 text-sm text-slate-600">{error}</p>
            <button onClick={retry} className="mt-3 text-sm font-medium text-indigo-600 hover:underline">Retry</button>
          </div>
        ) : current ? (
          // Re-mount pages when the employee changes so no data from the previous user lingers.
          <div key={current.employee_code}>
            <Outlet />
          </div>
        ) : null}
      </main>
    </div>
  );
}

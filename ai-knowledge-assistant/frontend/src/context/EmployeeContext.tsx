import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, setActiveEmployee } from "../api/client";
import type { Employee } from "../api/types";

/**
 * The "logged-in" employee for this demo. There is no real authentication: the selected employee
 * code is sent as X-Employee-Id on every request and the backend scopes all data to it.
 */
interface EmployeeState {
  employees: Employee[];
  current: Employee | null;
  setCurrent: (code: string) => void;
  loading: boolean;
  error: string | null;
  retry: () => void;
}

const Ctx = createContext<EmployeeState | null>(null);
const STORAGE_KEY = "assistant.employee";

function readStored(): string | null {
  try {
    return localStorage.getItem(STORAGE_KEY);
  } catch {
    return null;
  }
}

export function EmployeeProvider({ children }: { children: ReactNode }) {
  const [employees, setEmployees] = useState<Employee[]>([]);
  const [code, setCode] = useState<string | null>(readStored());
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await api.employees();
      setEmployees(list);
      // Default to Neha (E004, the demo happy path) or the first employee.
      setCode((prev) =>
        prev && list.some((e) => e.employee_code === prev)
          ? prev
          : (list.find((e) => e.employee_code === "E004") ?? list[0])?.employee_code ?? null,
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  // Keep the API client's header in sync *during render* so children never fetch with a stale employee.
  setActiveEmployee(code);

  const setCurrent = useCallback((next: string) => {
    setActiveEmployee(next);
    setCode(next);
    try {
      localStorage.setItem(STORAGE_KEY, next);
    } catch {
      /* storage unavailable */
    }
  }, []);

  const value = useMemo<EmployeeState>(
    () => ({
      employees,
      current: employees.find((e) => e.employee_code === code) ?? null,
      setCurrent,
      loading,
      error,
      retry: load,
    }),
    [employees, code, setCurrent, loading, error, load],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useEmployee(): EmployeeState {
  const v = useContext(Ctx);
  if (!v) throw new Error("useEmployee must be used inside EmployeeProvider");
  return v;
}

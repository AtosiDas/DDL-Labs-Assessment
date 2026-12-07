import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { EmployeeProvider } from "./context/EmployeeContext";
import "./index.css";
import { AdminPage } from "./pages/AdminPage";
import { ChatPage } from "./pages/ChatPage";
import { DocumentsPage } from "./pages/DocumentsPage";
import { MyRequestsPage } from "./pages/MyRequestsPage";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <EmployeeProvider>
      <BrowserRouter>
        <Routes>
          <Route element={<Layout />}>
            <Route index element={<ChatPage />} />
            <Route path="requests" element={<MyRequestsPage />} />
            <Route path="documents" element={<DocumentsPage />} />
            <Route path="admin" element={<AdminPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </EmployeeProvider>
  </StrictMode>,
);

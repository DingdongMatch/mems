import React from "react";
import ReactDOM from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AppShell } from "./components/AppShell";
import { OverviewPage } from "./pages/OverviewPage";
import { ProfilesPage } from "./pages/ProfilesPage";
import { PipelinePage } from "./pages/PipelinePage";
import { ArchivesPage } from "./pages/ArchivesPage";
import { ServicesPage } from "./pages/ServicesPage";
import "./styles.css";
import { ApiError } from "./api/client";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 10_000,
      refetchInterval: 30_000,
      refetchIntervalInBackground: false,
      refetchOnWindowFocus: true,
      retry: (count, error) =>
        count < 1 &&
        !(
          error instanceof ApiError &&
          [401, 403, 404, 422].includes(error.status)
        ),
    },
  },
});

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter
        basename={import.meta.env.BASE_URL.replace(/\/$/, "") || "/"}
      >
        <AppShell>
          <Routes>
            <Route path="/" element={<OverviewPage />} />
            <Route path="/profiles" element={<ProfilesPage />} />
            <Route path="/pipeline" element={<PipelinePage />} />
            <Route path="/archives" element={<ArchivesPage />} />
            <Route path="/services" element={<ServicesPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </AppShell>
      </BrowserRouter>
    </QueryClientProvider>
  </React.StrictMode>,
);

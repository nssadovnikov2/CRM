import { useEffect, useState, type ReactNode } from "react";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ApiError } from "@/api/errors";
import { AppointmentDrawer } from "@/components/appointments/AppointmentDrawer";
import { NewAppointmentModal } from "@/components/appointments/NewAppointmentModal";
import { AppShell } from "@/components/layout/AppShell";
import { BrandMark } from "@/components/layout/BrandMark";
import { Spinner } from "@/components/ui/Misc";
import { AppointmentsPage } from "@/pages/AppointmentsPage";
import { CalendarPage } from "@/pages/CalendarPage";
import { CustomersPage } from "@/pages/CustomersPage";
import { DashboardPage } from "@/pages/DashboardPage";
import { EmployeesPage } from "@/pages/EmployeesPage";
import { LoginPage } from "@/pages/LoginPage";
import { NotFoundPage } from "@/pages/NotFoundPage";
import { NotificationsPage } from "@/pages/NotificationsPage";
import { PaymentsPage } from "@/pages/PaymentsPage";
import { ServicesPage } from "@/pages/ServicesPage";
import { SettingsPage } from "@/pages/SettingsPage";
import { useAuthStore } from "@/store/auth";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 15_000,
      refetchOnWindowFocus: false,
      retry: (failureCount, error) => failureCount < 2 && error instanceof ApiError && error.status >= 500,
    },
    mutations: {
      retry: false,
    },
  },
});

function SplashScreen() {
  return (
    <div className="flex min-h-dvh items-center justify-center bg-[#f4f6f5] px-4">
      <div className="flex flex-col items-center gap-4">
        <BrandMark size="lg" />
        <div className="flex items-center gap-2 text-[13px] font-medium text-ink-400">
          <Spinner className="h-4 w-4" />
          Загружаем рабочее пространство…
        </div>
      </div>
    </div>
  );
}

function RequireAuth({ children }: { children: ReactNode }) {
  const status = useAuthStore((state) => state.status);
  const location = useLocation();

  if (status === "loading") return <SplashScreen />;
  if (status === "unauthenticated") {
    const from = `${location.pathname}${location.search}`;
    return <Navigate to="/login" replace state={from && from !== "/" ? { from } : undefined} />;
  }
  return <>{children}</>;
}

function RequireAdmin({ children }: { children: ReactNode }) {
  const isAdmin = useAuthStore((state) => state.session?.membership.role === "ADMIN");
  if (!isAdmin) return <Navigate to="/" replace />;
  return <>{children}</>;
}

function ProtectedLayout() {
  return (
    <>
      <AppShell />
      <AppointmentDrawer />
      <NewAppointmentModal />
    </>
  );
}

export function App() {
  const status = useAuthStore((state) => state.status);
  const restore = useAuthStore((state) => state.restore);
  const [restored, setRestored] = useState(false);

  useEffect(() => {
    let cancelled = false;
    void restore().finally(() => {
      if (!cancelled) setRestored(true);
    });
    return () => {
      cancelled = true;
    };
  }, [restore]);

  useEffect(() => {
    if (restored && status === "unauthenticated") {
      queryClient.clear();
    }
  }, [restored, status]);

  const basename = import.meta.env.BASE_URL.replace(/\/$/, "") || "/";

  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter basename={basename}>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route
            element={
              <RequireAuth>
                <ProtectedLayout />
              </RequireAuth>
            }
          >
            <Route path="/" element={<DashboardPage />} />
            <Route path="/calendar" element={<CalendarPage />} />
            <Route path="/appointments" element={<AppointmentsPage />} />
            <Route path="/customers" element={<CustomersPage />} />
            <Route path="/notifications" element={<NotificationsPage />} />
            <Route
              path="/employees"
              element={
                <RequireAdmin>
                  <EmployeesPage />
                </RequireAdmin>
              }
            />
            <Route
              path="/services"
              element={
                <RequireAdmin>
                  <ServicesPage />
                </RequireAdmin>
              }
            />
            <Route
              path="/payments"
              element={
                <RequireAdmin>
                  <PaymentsPage />
                </RequireAdmin>
              }
            />
            <Route
              path="/settings"
              element={
                <RequireAdmin>
                  <SettingsPage />
                </RequireAdmin>
              }
            />
            <Route path="*" element={<NotFoundPage />} />
          </Route>
          <Route path="*" element={<NotFoundPage />} />
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  );
}

import { create } from "zustand";
import { authApi } from "@/api";
import { onUnauthorized } from "@/api/http";
import { setActiveTimeZone } from "@/lib/datetime";
import type { Role, SessionResponse } from "@/types/api";

interface AuthState {
  status: "loading" | "authenticated" | "unauthenticated";
  session: SessionResponse | null;
  login: (email: string, password: string, tenantSlug?: string) => Promise<void>;
  logout: () => Promise<void>;
  restore: () => Promise<void>;
  setSession: (session: SessionResponse) => void;
}

function applySession(session: SessionResponse): void {
  setActiveTimeZone(session.tenant.timezone);
}

export const useAuthStore = create<AuthState>((set) => ({
  status: "loading",
  session: null,
  async login(email, password, tenantSlug) {
    const result = await authApi.login(email, password, tenantSlug);
    const session: SessionResponse = {
      user: result.user,
      tenant: result.tenant,
      membership: result.membership,
    };
    applySession(session);
    set({ status: "authenticated", session });
  },
  async logout() {
    await authApi.logout();
    set({ status: "unauthenticated", session: null });
  },
  setSession(session) {
    applySession(session);
    set({ status: "authenticated", session });
  },
  async restore() {
    try {
      const session = await authApi.restore();
      if (session) {
        applySession(session);
        set({ status: "authenticated", session });
      } else {
        set({ status: "unauthenticated", session: null });
      }
    } catch {
      set({ status: "unauthenticated", session: null });
    }
  },
}));

onUnauthorized(() => {
  useAuthStore.setState({ status: "unauthenticated", session: null });
});

export function useRole(): Role | null {
  return useAuthStore((state) => state.session?.membership.role ?? null);
}

export function useIsAdmin(): boolean {
  return useAuthStore((state) => state.session?.membership.role === "ADMIN");
}

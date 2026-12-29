import {
  Bell,
  CalendarDays,
  ClipboardList,
  LayoutDashboard,
  Settings,
  Sparkles,
  UserRound,
  Users,
  Wallet,
  type LucideIcon,
} from "lucide-react";
import type { Role } from "@/types/api";

export interface NavItem {
  to: string;
  label: string;
  shortLabel?: string;
  icon: LucideIcon;
  roles: Role[];
  end?: boolean;
  primaryMobile?: boolean;
}

export const NAV_ITEMS: NavItem[] = [
  { to: "/", label: "Обзор", icon: LayoutDashboard, roles: ["ADMIN", "EMPLOYEE"], end: true, primaryMobile: true },
  { to: "/calendar", label: "Расписание", icon: CalendarDays, roles: ["ADMIN", "EMPLOYEE"], primaryMobile: true },
  { to: "/appointments", label: "Записи", icon: ClipboardList, roles: ["ADMIN", "EMPLOYEE"], primaryMobile: true },
  { to: "/customers", label: "Клиенты", icon: Users, roles: ["ADMIN", "EMPLOYEE"], primaryMobile: true },
  { to: "/employees", label: "Специалисты", icon: UserRound, roles: ["ADMIN"] },
  { to: "/services", label: "Услуги", icon: Sparkles, roles: ["ADMIN"] },
  { to: "/payments", label: "Финансы", icon: Wallet, roles: ["ADMIN"] },
  { to: "/notifications", label: "Уведомления", shortLabel: "Мои уведомления", icon: Bell, roles: ["ADMIN", "EMPLOYEE"] },
  { to: "/settings", label: "Настройки", icon: Settings, roles: ["ADMIN"] },
];

export function navForRole(role: Role | null): NavItem[] {
  if (!role) return [];
  return NAV_ITEMS.filter((item) => item.roles.includes(role));
}

export const ROUTE_TITLES: Record<string, string> = {
  "/": "Обзор",
  "/calendar": "Расписание",
  "/appointments": "Записи",
  "/customers": "Клиенты",
  "/employees": "Специалисты",
  "/services": "Услуги и цены",
  "/payments": "Финансы",
  "/notifications": "Уведомления",
  "/settings": "Настройки",
};

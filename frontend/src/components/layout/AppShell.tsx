import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { useQueryClient } from "@tanstack/react-query";
import { ChevronRight, LogOut, MoreHorizontal, Plus, RotateCcw, Settings, Sparkles } from "lucide-react";
import { IS_DEMO } from "@/api";
import { resetDemoState } from "@/demo/engine";
import { ROLE_LABEL } from "@/lib/labels";
import { useToast } from "@/lib/toast";
import { cn } from "@/lib/utils";
import { useAuthStore } from "@/store/auth";
import { useUiStore } from "@/store/ui";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { Button } from "@/components/ui/Button";
import { Avatar, Badge } from "@/components/ui/Misc";
import { Modal } from "@/components/ui/Modal";
import { Brand, BrandMark } from "./BrandMark";
import { InboxBell } from "./InboxBell";
import { navForRole, type NavItem } from "./nav";

function isItemActive(item: NavItem, pathname: string): boolean {
  if (item.end) return pathname === item.to;
  return pathname === item.to || pathname.startsWith(`${item.to}/`);
}

function titleFor(pathname: string, items: NavItem[]): string {
  const match = [...items]
    .sort((a, b) => b.to.length - a.to.length)
    .find((item) => (item.end ? pathname === item.to : pathname === item.to || pathname.startsWith(`${item.to}/`)));
  return match?.label ?? "Баланс CRM";
}

export function AppShell() {
  const session = useAuthStore((state) => state.session);
  const logout = useAuthStore((state) => state.logout);
  const openNewAppointment = useUiStore((state) => state.openNewAppointment);
  const location = useLocation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const toast = useToast();
  const [moreOpen, setMoreOpen] = useState(false);
  const [resetOpen, setResetOpen] = useState(false);
  const [resetting, setResetting] = useState(false);

  useEffect(() => {
    if (!session) return;
    const path = location.pathname === "/" ? "/" : location.pathname;
    const label = titleFor(path, navForRole(session.membership.role));
    document.title = `${label} — Баланс CRM`;
  }, [location.pathname, session]);

  if (!session) return null;

  const role = session.membership.role;
  const items = navForRole(role);
  const primary = items.filter((item) => item.primaryMobile).slice(0, 4);
  const moreItems = items.filter((item) => !primary.includes(item));
  const pageTitle = titleFor(location.pathname, items);
  const isMoreActive = moreItems.some((item) => isItemActive(item, location.pathname));

  const handleLogout = async () => {
    await logout();
    queryClient.clear();
    navigate("/login", { replace: true });
  };

  const handleResetDemo = async () => {
    setResetting(true);
    try {
      resetDemoState();
      queryClient.clear();
      toast.success("Демо-данные сброшены", "Войдите снова, чтобы продолжить");
      setResetOpen(false);
      window.location.assign(`${import.meta.env.BASE_URL}`);
    } finally {
      setResetting(false);
    }
  };

  const userMenu = (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger asChild>
        <button
          type="button"
          aria-label="Меню пользователя"
          className="flex h-10 items-center gap-2.5 rounded-xl border border-ink-950/[0.07] bg-white pl-1 pr-1 text-left transition hover:border-ink-950/15 sm:pl-1.5 md:pr-3"
        >
          <Avatar last={session.user.full_name.split(" ").slice(1).join(" ") || session.user.full_name} first={session.user.full_name.split(" ")[0]} size="sm" color="#0f8460" />
          <span className="hidden min-w-0 md:block">
            <span className="block max-w-[150px] truncate text-[12.5px] font-bold leading-tight text-ink-900">{session.user.full_name}</span>
            <span className="block text-[11px] leading-tight text-ink-400">{ROLE_LABEL[role]}</span>
          </span>
        </button>
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content
          align="end"
          sideOffset={10}
          className="z-50 w-64 overflow-hidden rounded-2xl border border-ink-950/[0.07] bg-white p-1.5 shadow-pop outline-none data-[state=open]:animate-scale-in"
        >
          <div className="px-3 pb-2.5 pt-2">
            <p className="truncate text-sm font-extrabold text-ink-950">{session.user.full_name}</p>
            <p className="truncate text-[12px] text-ink-500">{session.user.email}</p>
            <div className="mt-2 flex flex-wrap gap-1.5">
              <Badge tone="brand">{ROLE_LABEL[role]}</Badge>
              <Badge>{session.tenant.name}</Badge>
            </div>
          </div>
          <DropdownMenu.Separator className="my-1 h-px bg-ink-950/[0.06]" />
          {role === "ADMIN" ? (
            <DropdownMenu.Item
              onSelect={() => navigate("/settings")}
              className="flex cursor-pointer items-center gap-2.5 rounded-xl px-3 py-2.5 text-[13px] font-semibold text-ink-700 outline-none transition hover:bg-ink-50 focus:bg-ink-50"
            >
              <Settings className="h-4 w-4 text-ink-400" />
              Настройки организации
            </DropdownMenu.Item>
          ) : null}
          {IS_DEMO ? (
            <DropdownMenu.Item
              onSelect={() => setResetOpen(true)}
              className="flex cursor-pointer items-center gap-2.5 rounded-xl px-3 py-2.5 text-[13px] font-semibold text-ink-700 outline-none transition hover:bg-ink-50 focus:bg-ink-50"
            >
              <RotateCcw className="h-4 w-4 text-ink-400" />
              Сбросить демо-данные
            </DropdownMenu.Item>
          ) : null}
          <DropdownMenu.Item
            onSelect={() => void handleLogout()}
            className="flex cursor-pointer items-center gap-2.5 rounded-xl px-3 py-2.5 text-[13px] font-semibold text-rose-600 outline-none transition hover:bg-rose-50 focus:bg-rose-50"
          >
            <LogOut className="h-4 w-4" />
            Выйти из аккаунта
          </DropdownMenu.Item>
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );

  return (
    <div className="flex min-h-dvh">
      {/* Desktop sidebar */}
      <aside className="sticky top-0 z-30 hidden h-dvh w-[264px] shrink-0 flex-col overflow-hidden bg-ink-950 text-white lg:flex">
        <div className="pointer-events-none absolute inset-0 bg-noise opacity-60" aria-hidden="true" />
        <div className="relative flex h-full flex-col overflow-y-auto scrollbar-thin px-4 pb-4 pt-5">
          <div className="px-2">
            <Brand dark />
          </div>

          <div className="mt-5 rounded-2xl border border-white/[0.07] bg-white/[0.05] p-3.5">
            <p className="text-[10.5px] font-bold uppercase tracking-[0.1em] text-white/40">Организация</p>
            <p className="mt-1 text-[13.5px] font-bold leading-snug text-white">{session.tenant.name}</p>
            <div className="mt-2 flex items-center gap-2 text-[11.5px] text-white/50">
              <span className="inline-flex items-center gap-1 rounded-full bg-white/10 px-2 py-0.5 font-semibold text-white/80">
                {session.tenant.timezone.split("/").pop()?.replace("_", " ")}
              </span>
              <span>{session.tenant.currency}</span>
              {IS_DEMO ? <span className="rounded-full bg-brand-400/20 px-2 py-0.5 font-semibold text-brand-200">Демо</span> : null}
            </div>
          </div>

          <nav className="mt-5 flex flex-1 flex-col gap-0.5" aria-label="Основная навигация">
            <p className="mb-1.5 px-3 text-[10.5px] font-bold uppercase tracking-[0.1em] text-white/35">Рабочее пространство</p>
            {items.map((item) => {
              const Icon = item.icon;
              const active = isItemActive(item, location.pathname);
              return (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.end}
                  className={cn(
                    "group relative flex items-center gap-3 rounded-xl px-3 py-2.5 text-[13.5px] font-semibold transition",
                    active ? "bg-white text-ink-950 shadow-sm" : "text-white/65 hover:bg-white/[0.07] hover:text-white",
                  )}
                >
                  <Icon className={cn("h-[18px] w-[18px] shrink-0", active ? "text-brand-600" : "text-white/45 group-hover:text-white/80")} />
                  {item.label}
                  {active ? <span className="ml-auto h-1.5 w-1.5 rounded-full bg-brand-500" /> : null}
                </NavLink>
              );
            })}
          </nav>

          <div className="mt-5">
            <Button
              variant="secondary"
              className="w-full justify-start"
              icon={<Plus className="h-4 w-4" />}
              onClick={() => openNewAppointment()}
            >
              Новая запись
            </Button>
            <button
              type="button"
              onClick={() => void handleLogout()}
              className="mt-2 flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-left text-[13px] font-semibold text-white/55 transition hover:bg-white/[0.07] hover:text-white"
            >
              <span className="flex h-8 w-8 items-center justify-center rounded-full bg-white/10 text-[11px] font-extrabold text-white">
                {session.user.full_name.slice(0, 1)}
              </span>
              <span className="min-w-0 flex-1">
                <span className="block truncate text-[12.5px] font-bold text-white">{session.user.full_name}</span>
                <span className="block text-[11px] font-medium text-white/40">{ROLE_LABEL[role]}</span>
              </span>
              <LogOut className="h-4 w-4 shrink-0" />
            </button>
          </div>
        </div>
      </aside>

      {/* Main column */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 border-b border-ink-950/[0.06] bg-[#f4f6f5]/88 backdrop-blur-md">
          <div className="mx-auto flex h-16 w-full max-w-[1480px] items-center gap-3 px-4 sm:px-6 lg:px-8">
            <div className="flex min-w-0 flex-1 items-center gap-2.5">
              <span className="lg:hidden">
                <BrandMark size="sm" />
              </span>
              <h1 className="truncate text-[17px] font-extrabold tracking-tight text-ink-950 sm:text-lg">{pageTitle}</h1>
              {IS_DEMO ? (
                <span className="hidden items-center gap-1 rounded-full border border-brand-200/70 bg-brand-50 px-2.5 py-1 text-[11px] font-bold text-brand-700 sm:inline-flex">
                  <Sparkles className="h-3 w-3" />
                  Демо-режим
                </span>
              ) : null}
            </div>
            <div className="flex items-center gap-2">
              <Button
                variant="primary"
                size="md"
                className="hidden md:inline-flex"
                icon={<Plus className="h-4 w-4" />}
                onClick={() => openNewAppointment()}
              >
                Новая запись
              </Button>
              <InboxBell />
              {userMenu}
            </div>
          </div>
        </header>

        <main className="mx-auto w-full max-w-[1480px] flex-1 px-4 pb-28 pt-5 sm:px-6 sm:pt-6 lg:px-8 lg:pb-12 lg:pt-7">
          <Outlet />
        </main>
      </div>

      {/* Mobile bottom navigation */}
      <nav
        aria-label="Мобильная навигация"
        className="safe-bottom fixed inset-x-0 bottom-0 z-30 border-t border-ink-950/[0.07] bg-white/95 backdrop-blur-md lg:hidden"
      >
        <div className="mx-auto grid h-[62px] max-w-lg grid-cols-5">
          {primary.map((item) => {
            const Icon = item.icon;
            const active = isItemActive(item, location.pathname);
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                className={cn(
                  "flex flex-col items-center justify-center gap-1 text-[10.5px] font-semibold transition",
                  active ? "text-brand-700" : "text-ink-400 hover:text-ink-700",
                )}
              >
                <span className={cn("flex h-7 w-10 items-center justify-center rounded-full transition", active && "bg-brand-50")}>
                  <Icon className="h-[19px] w-[19px]" />
                </span>
                {item.label}
              </NavLink>
            );
          })}
          <button
            type="button"
            onClick={() => setMoreOpen(true)}
            className={cn(
              "flex flex-col items-center justify-center gap-1 text-[10.5px] font-semibold transition",
              isMoreActive ? "text-brand-700" : "text-ink-400 hover:text-ink-700",
            )}
          >
            <span className={cn("flex h-7 w-10 items-center justify-center rounded-full transition", isMoreActive && "bg-brand-50")}>
              <MoreHorizontal className="h-[19px] w-[19px]" />
            </span>
            Ещё
          </button>
        </div>
      </nav>

      <Modal open={moreOpen} onOpenChange={setMoreOpen} title="Ещё" description={session.tenant.name} size="sm">
        <div className="space-y-1">
          {moreItems.map((item) => {
            const Icon = item.icon;
            return (
              <button
                key={item.to}
                type="button"
                onClick={() => {
                  setMoreOpen(false);
                  navigate(item.to);
                }}
                className="flex w-full items-center gap-3 rounded-xl px-3 py-3 text-left text-[14px] font-semibold text-ink-800 transition hover:bg-ink-50"
              >
                <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-ink-50 text-ink-500">
                  <Icon className="h-[18px] w-[18px]" />
                </span>
                <span className="flex-1">{item.label}</span>
                <ChevronRight className="h-4 w-4 text-ink-300" />
              </button>
            );
          })}
        </div>
        <div className="mt-4 rounded-2xl border border-ink-950/[0.06] bg-ink-50/60 p-3.5">
          <div className="flex items-center gap-3">
            <Avatar last={session.user.full_name.split(" ").slice(1).join(" ") || session.user.full_name} first={session.user.full_name.split(" ")[0]} color="#0f8460" />
            <div className="min-w-0 flex-1">
              <p className="truncate text-[13.5px] font-bold text-ink-950">{session.user.full_name}</p>
              <p className="truncate text-[12px] text-ink-500">{ROLE_LABEL[role]} · {session.user.email}</p>
            </div>
          </div>
          <div className="mt-3 flex gap-2">
            {IS_DEMO ? (
              <Button
                variant="outline"
                size="sm"
                className="flex-1"
                icon={<RotateCcw className="h-3.5 w-3.5" />}
                onClick={() => {
                  setMoreOpen(false);
                  setResetOpen(true);
                }}
              >
                Сбросить демо
              </Button>
            ) : null}
            <Button
              variant="outline"
              size="sm"
              className="flex-1 text-rose-600 hover:border-rose-200 hover:bg-rose-50"
              icon={<LogOut className="h-3.5 w-3.5" />}
              onClick={() => void handleLogout()}
            >
              Выйти
            </Button>
          </div>
        </div>
      </Modal>

      <ConfirmDialog
        open={resetOpen}
        onOpenChange={setResetOpen}
        title="Сбросить демо-данные?"
        description="Все изменения, сделанные в демо-режиме (записи, клиенты, оплаты), будут удалены. Вы вернётесь на экран входа."
        confirmLabel="Сбросить и выйти"
        tone="danger"
        loading={resetting}
        onConfirm={handleResetDemo}
      />
    </div>
  );
}

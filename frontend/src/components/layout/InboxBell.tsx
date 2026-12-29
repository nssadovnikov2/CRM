import { useState } from "react";
import { useNavigate } from "react-router-dom";
import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell, CalendarCheck2, CheckCheck, ChevronRight, MailOpen } from "lucide-react";
import { notificationsApi } from "@/api";
import { formatDateTime } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { useUiStore } from "@/store/ui";
import { EmptyState, Spinner } from "@/components/ui/Misc";

export function InboxBell() {
  const [open, setOpen] = useState(false);
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const openAppointment = useUiStore((state) => state.openAppointment);

  const inboxQuery = useQuery({
    queryKey: ["me-notifications", "recent"],
    queryFn: () => notificationsApi.my({ page_size: 6 }),
    refetchInterval: 25000,
    staleTime: 10000,
  });

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ["me-notifications"] });
  };

  const readMutation = useMutation({
    mutationFn: (id: string) => notificationsApi.markRead(id),
    onSuccess: invalidate,
  });

  const readAllMutation = useMutation({
    mutationFn: () => notificationsApi.markAllRead(),
    onSuccess: () => {
      invalidate();
    },
  });

  const unread = inboxQuery.data?.unread_count ?? 0;
  const items = inboxQuery.data?.items ?? [];

  const handleItemClick = (id: string, appointmentId: string | null, readAt: string | null) => {
    if (!readAt) readMutation.mutate(id);
    setOpen(false);
    if (appointmentId) openAppointment(appointmentId);
  };

  return (
    <DropdownMenu.Root open={open} onOpenChange={setOpen}>
      <DropdownMenu.Trigger asChild>
        <button
          type="button"
          aria-label={`Уведомления${unread ? `, непрочитанных: ${unread}` : ""}`}
          className="relative flex h-10 w-10 items-center justify-center rounded-xl border border-ink-950/[0.07] bg-white text-ink-600 transition hover:border-ink-950/15 hover:text-ink-950"
        >
          <Bell className="h-[18px] w-[18px]" />
          {unread > 0 ? (
            <span className="absolute -right-1 -top-1 flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-rose-500 px-1 text-[10px] font-extrabold leading-none text-white ring-2 ring-white">
              {unread > 9 ? "9+" : unread}
            </span>
          ) : null}
        </button>
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content
          align="end"
          sideOffset={10}
          className="z-50 w-[min(92vw,390px)] overflow-hidden rounded-2xl border border-ink-950/[0.07] bg-white p-0 shadow-pop outline-none data-[state=open]:animate-scale-in"
        >
          <div className="flex items-center justify-between border-b border-ink-950/[0.06] px-4 py-3.5">
            <div>
              <p className="text-sm font-extrabold text-ink-950">Уведомления</p>
              <p className="mt-0.5 text-[12px] text-ink-500">
                {unread > 0 ? `${unread} непрочитанных` : "Все прочитано"}
              </p>
            </div>
            <button
              type="button"
              disabled={unread === 0 || readAllMutation.isPending}
              onClick={() => readAllMutation.mutate()}
              className="inline-flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-[12px] font-semibold text-brand-700 transition hover:bg-brand-50 disabled:cursor-not-allowed disabled:text-ink-300 disabled:hover:bg-transparent"
            >
              <CheckCheck className="h-3.5 w-3.5" />
              Прочитать все
            </button>
          </div>
          <div className="max-h-[380px] overflow-y-auto">
            {inboxQuery.isLoading ? (
              <div className="flex justify-center py-10">
                <Spinner />
              </div>
            ) : items.length === 0 ? (
              <EmptyState
                compact
                icon={<MailOpen className="h-5 w-5" />}
                title="Пока тихо"
                description="Здесь появятся уведомления о новых записях и изменениях в расписании."
              />
            ) : (
              <div className="divide-y divide-ink-950/[0.05]">
                {items.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => handleItemClick(item.id, item.appointment_id, item.read_at)}
                    className={cn(
                      "flex w-full items-start gap-3 px-4 py-3 text-left transition hover:bg-ink-50/70",
                      !item.read_at && "bg-brand-50/40",
                    )}
                  >
                    <span
                      className={cn(
                        "mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl",
                        item.read_at ? "bg-ink-100 text-ink-500" : "bg-brand-100 text-brand-700",
                      )}
                    >
                      <CalendarCheck2 className="h-4 w-4" />
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="flex items-start justify-between gap-2">
                        <span className={cn("text-[13px] leading-snug text-ink-900", !item.read_at ? "font-bold" : "font-semibold")}>
                          {item.subject}
                        </span>
                        {!item.read_at ? <span className="mt-1.5 h-2 w-2 shrink-0 rounded-full bg-brand-500" /> : null}
                      </span>
                      <span className="mt-0.5 block text-[12px] leading-snug text-ink-500">
                        {formatDateTime(item.created_at)}
                      </span>
                    </span>
                  </button>
                ))}
              </div>
            )}
          </div>
          <DropdownMenu.Item
            onSelect={() => {
              setOpen(false);
              navigate("/notifications");
            }}
            className="flex cursor-pointer items-center justify-center gap-1.5 border-t border-ink-950/[0.06] bg-ink-50/50 px-4 py-3 text-[12.5px] font-semibold text-ink-700 outline-none transition hover:bg-ink-50 focus:bg-ink-50"
          >
            Перейти ко всем уведомлениям
            <ChevronRight className="h-3.5 w-3.5" />
          </DropdownMenu.Item>
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}

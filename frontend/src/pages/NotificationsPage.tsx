import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import {
  AlertTriangle,
  Bell,
  BellRing,
  CheckCheck,
  ChevronRight,
  FileText,
  Inbox,
  Mail,
  MailOpen,
  Pencil,
  RefreshCw,
  RotateCcw,
  Save,
  Settings2,
} from "lucide-react";
import { notificationsApi } from "@/api";
import { errorMessage, fieldErrorFrom } from "@/api/errors";
import { Button } from "@/components/ui/Button";
import { FormError, Input, Select, Textarea } from "@/components/ui/Form";
import {
  Badge,
  EmptyState,
  NotificationStatusBadge,
  Segmented,
  Skeleton,
  Spinner,
  Switch,
} from "@/components/ui/Misc";
import { Drawer, Modal } from "@/components/ui/Modal";
import { Pagination } from "@/components/ui/Pagination";
import { CHANNEL_LABEL, useTenant } from "@/hooks/useCommon";
import { formatDateTime } from "@/lib/datetime";
import {
  NOTIFICATION_EVENT_LABEL,
  NOTIFICATION_STATUS_LABEL,
  PLACEHOLDER_LABEL,
} from "@/lib/labels";
import { useToast } from "@/lib/toast";
import { cn } from "@/lib/utils";
import { useAuthStore } from "@/store/auth";
import { useUiStore } from "@/store/ui";
import type {
  NotificationItem,
  NotificationTemplate,
} from "@/types/api";

type AdminTab = "journal" | "templates" | "inbox";

const STATUSES: NotificationItem["status"][] = ["PENDING", "PROCESSING", "SENT", "FAILED", "SKIPPED", "CANCELLED"];
const CHANNELS: NotificationItem["channel"][] = ["IN_APP", "EMAIL", "SMS", "TELEGRAM", "PUSH"];
const EVENTS = Object.keys(NOTIFICATION_EVENT_LABEL) as NotificationItem["event_type"][];
const JOURNAL_PAGE_SIZE = 15;
const INBOX_PAGE_SIZE = 20;

function recipientLabel(item: NotificationItem): string {
  if (item.recipient_address) return item.recipient_address;
  if (item.recipient_type === "USER") return "Сотрудник";
  return "Клиент";
}

export function NotificationsPage() {
  const isAdmin = useAuthStore((state) => state.session?.membership.role === "ADMIN");
  const [params, setParams] = useSearchParams();
  const rawTab = params.get("tab");
  const tab: AdminTab = !isAdmin ? "inbox" : rawTab === "templates" ? "templates" : rawTab === "inbox" ? "inbox" : "journal";
  const [detailId, setDetailId] = useState<string | null>(null);

  const setTab = (next: AdminTab) => {
    const np = new URLSearchParams();
    if (next !== "journal") np.set("tab", next);
    setParams(np, { replace: true });
  };

  return (
    <div className="space-y-4">
      {isAdmin ? (
        <div className="surface flex flex-col gap-3 p-3.5 sm:flex-row sm:items-center sm:justify-between sm:p-4">
          <div>
            <h2 className="text-[16px] font-extrabold tracking-tight text-ink-950">Центр уведомлений</h2>
            <p className="mt-0.5 text-[12.5px] text-ink-500">Журнал доставки, шаблоны сообщений и ваши личные уведомления</p>
          </div>
          <Segmented
            value={tab}
            onChange={setTab}
            options={[
              { value: "journal", label: "Журнал" },
              { value: "templates", label: "Шаблоны" },
              { value: "inbox", label: "Мои уведомления" },
            ]}
          />
        </div>
      ) : (
        <div className="rounded-3xl bg-ink-950 p-5 text-white sm:p-6">
          <p className="text-[11.5px] font-bold uppercase tracking-[0.1em] text-white/40">Личный кабинет специалиста</p>
          <h2 className="mt-1.5 text-[21px] font-extrabold tracking-tight">Мои уведомления</h2>
          <p className="mt-1.5 max-w-xl text-[13px] leading-relaxed text-white/60">
            Здесь появляются сообщения о новых записях к вам, переносах и отменах. Нажмите на уведомление, чтобы открыть запись.
          </p>
        </div>
      )}

      {tab === "journal" && isAdmin ? <JournalPanel onOpenDetail={setDetailId} /> : null}
      {tab === "templates" && isAdmin ? <TemplatesPanel /> : null}
      {tab === "inbox" ? (
        <InboxPanel
          isAdmin={isAdmin}
          onOpenDetail={isAdmin ? setDetailId : undefined}
        />
      ) : null}

      {detailId ? (
        <NotificationDetailDrawer
          id={detailId}
          onClose={() => setDetailId(null)}
          onOpenAppointment={() => {
            setDetailId(null);
          }}
        />
      ) : null}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Journal
// ---------------------------------------------------------------------------

function JournalPanel({ onOpenDetail }: { onOpenDetail: (id: string) => void }) {
  const [params, setParams] = useSearchParams();
  const timeZone = useAuthStore((state) => state.session?.tenant.timezone ?? "Europe/Moscow");
  const toast = useToast();
  const qc = useQueryClient();
  const [retrying, setRetrying] = useState<string | null>(null);

  const status = params.get("status") ?? "";
  const channel = params.get("channel") ?? "";
  const eventType = params.get("event") ?? "";
  const from = params.get("from") ?? "";
  const to = params.get("to") ?? "";
  const page = Math.max(1, Number(params.get("page") ?? "1") || 1);
  const hasFilters = Boolean(status || channel || eventType || from || to);

  const setParam = (key: string, value: string | number | null) => {
    const next = new URLSearchParams(params);
    if (value === null || value === "") next.delete(key);
    else next.set(key, String(value));
    if (key !== "page") next.delete("page");
    setParams(next, { replace: true });
  };
  const resetFilters = () => setParams(new URLSearchParams(), { replace: true });

  const query = useQuery({
    queryKey: ["notifications", "journal", { status, channel, eventType, from, to, page }],
    queryFn: () =>
      notificationsApi.list({
        status: status || undefined,
        channel: channel || undefined,
        event_type: eventType || undefined,
        date_from: from || undefined,
        date_to: to || undefined,
        page,
        page_size: JOURNAL_PAGE_SIZE,
      }),
    placeholderData: (previous) => previous,
    refetchInterval: 20000,
  });

  const retryMutation = useMutation({
    mutationFn: (id: string) => notificationsApi.retry(id),
    onSuccess: (_data, id) => {
      toast.success("Отправка поставлена в очередь", "Статус обновится после обработки очередью доставки");
      setRetrying(null);
      void qc.invalidateQueries({ queryKey: ["notifications"] });
      void qc.invalidateQueries({ queryKey: ["notification", id] });
    },
    onError: (err) => {
      toast.error("Не удалось повторить отправку", errorMessage(err));
      setRetrying(null);
    },
  });

  const items = query.data?.items ?? [];
  const total = query.data?.total ?? 0;

  const handleRetry = (id: string, event: React.MouseEvent) => {
    event.stopPropagation();
    setRetrying(id);
    retryMutation.mutate(id);
  };

  return (
    <div className="space-y-4">
      <div className="surface p-3.5 sm:p-4">
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
          <Select
            value={status}
            onChange={(event) => setParam("status", event.target.value)}
            options={[{ value: "", label: "Все статусы" }, ...STATUSES.map((item) => ({ value: item, label: NOTIFICATION_STATUS_LABEL[item] }))]}
          />
          <Select
            value={channel}
            onChange={(event) => setParam("channel", event.target.value)}
            options={[{ value: "", label: "Все каналы" }, ...CHANNELS.map((item) => ({ value: item, label: CHANNEL_LABEL[item] ?? item }))]}
          />
          <Select
            value={eventType}
            onChange={(event) => setParam("event", event.target.value)}
            options={[{ value: "", label: "Все события" }, ...EVENTS.map((item) => ({ value: item, label: NOTIFICATION_EVENT_LABEL[item] }))]}
          />
          <Input type="date" aria-label="Дата с" value={from} max={to || undefined} onChange={(event) => setParam("from", event.target.value)} />
          <Input type="date" aria-label="Дата по" value={to} min={from || undefined} onChange={(event) => setParam("to", event.target.value)} />
        </div>
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-[12.5px] text-ink-500">
          <div className="flex flex-wrap items-center gap-2">
            <Bell className="h-4 w-4 text-ink-400" />
            {query.isLoading ? (
              "Загружаем журнал…"
            ) : (
              <span>
                Всего уведомлений: <span className="font-bold text-ink-900">{total}</span>
              </span>
            )}
            {hasFilters ? (
              <button type="button" onClick={resetFilters} className="font-semibold text-brand-700 underline-offset-2 hover:underline">
                Сбросить фильтры
              </button>
            ) : null}
          </div>
          <div className="flex items-center gap-2 text-[12px] text-ink-400">
            {query.isFetching ? <Spinner className="h-4 w-4" /> : null}
            <button type="button" onClick={() => void query.refetch()} className="inline-flex items-center gap-1 font-semibold text-ink-500 transition hover:text-ink-900">
              <RefreshCw className="h-3.5 w-3.5" /> Обновить
            </button>
          </div>
        </div>
      </div>

      <div className="surface overflow-hidden">
        {query.isLoading && !query.data ? (
          <div className="space-y-2 p-4">
            {Array.from({ length: 6 }).map((_, index) => (
              <Skeleton key={index} className="h-15 w-full" />
            ))}
          </div>
        ) : query.isError ? (
          <EmptyState
            icon={<Bell className="h-5 w-5" />}
            title="Не удалось загрузить журнал"
            description={errorMessage(query.error)}
            action={<Button variant="outline" onClick={() => void query.refetch()}>Повторить</Button>}
          />
        ) : items.length === 0 ? (
          <EmptyState
            icon={<Inbox className="h-5 w-5" />}
            title={hasFilters ? "Уведомления не найдены" : "Журнал пока пуст"}
            description={
              hasFilters
                ? "Попробуйте изменить фильтры или период."
                : "Уведомления появятся здесь, как только будут созданы записи или отправлены сообщения."
            }
            action={hasFilters ? <Button variant="outline" onClick={resetFilters}>Сбросить фильтры</Button> : undefined}
          />
        ) : (
          <>
            <div className="hidden overflow-x-auto scrollbar-thin md:block">
              <table className="w-full min-w-[900px] text-left">
                <thead>
                  <tr className="table-head">
                    <th className="px-4 py-2.5">Создано</th>
                    <th className="px-4 py-2.5">Уведомление</th>
                    <th className="px-4 py-2.5">Получатель</th>
                    <th className="px-4 py-2.5">Канал</th>
                    <th className="px-4 py-2.5">Статус</th>
                    <th className="px-4 py-2.5 text-center">Попытки</th>
                    <th className="px-4 py-2.5 text-right">Действия</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-ink-950/[0.05]">
                  {items.map((item) => (
                    <tr key={item.id} onClick={() => onOpenDetail(item.id)} className="cursor-pointer transition hover:bg-brand-50/30">
                      <td className="whitespace-nowrap px-4 py-3 text-[12.5px] font-semibold text-ink-600">{formatDateTime(item.created_at, timeZone)}</td>
                      <td className="max-w-[300px] px-4 py-3">
                        <p className="truncate text-[13px] font-bold text-ink-900">{item.subject || "Без темы"}</p>
                        <p className="text-[11.5px] text-ink-400">{NOTIFICATION_EVENT_LABEL[item.event_type]}</p>
                      </td>
                      <td className="max-w-[210px] px-4 py-3">
                        <p className="truncate text-[12.5px] font-medium text-ink-700">{recipientLabel(item)}</p>
                        <p className="text-[11.5px] text-ink-400">{item.recipient_type === "USER" ? "Сотрудник" : "Клиент"}</p>
                      </td>
                      <td className="whitespace-nowrap px-4 py-3">
                        <Badge tone={item.channel === "EMAIL" ? "sky" : item.channel === "IN_APP" ? "brand" : "neutral"}>
                          {CHANNEL_LABEL[item.channel] ?? item.channel}
                        </Badge>
                      </td>
                      <td className="whitespace-nowrap px-4 py-3">
                        <NotificationStatusBadge status={item.status} />
                      </td>
                      <td className="px-4 py-3 text-center text-[13px] font-bold tabular-nums text-ink-700">{item.attempts}</td>
                      <td className="whitespace-nowrap px-4 py-3 text-right">
                        {item.status === "FAILED" ? (
                          <Button
                            variant="outline"
                            size="sm"
                            icon={<RotateCcw className="h-3.5 w-3.5" />}
                            loading={retrying === item.id && retryMutation.isPending}
                            onClick={(event) => handleRetry(item.id, event)}
                          >
                            Повторить
                          </Button>
                        ) : (
                          <ChevronRight className="ml-auto h-4 w-4 text-ink-300" />
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <ul className="divide-y divide-ink-950/[0.05] md:hidden">
              {items.map((item) => (
                <li key={item.id}>
                  <button type="button" onClick={() => onOpenDetail(item.id)} className="flex w-full items-start gap-3 px-4 py-3.5 text-left transition active:bg-ink-50">
                    <span className={cn("mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl", item.status === "FAILED" ? "bg-rose-50 text-rose-600" : "bg-ink-100 text-ink-500")}>
                      {item.channel === "IN_APP" ? <BellRing className="h-4 w-4" /> : <Mail className="h-4 w-4" />}
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-[13px] font-bold text-ink-900">{item.subject || "Без темы"}</span>
                      <span className="mt-0.5 block truncate text-[11.5px] text-ink-400">
                        {NOTIFICATION_EVENT_LABEL[item.event_type]} · {formatDateTime(item.created_at, timeZone)}
                      </span>
                      <span className="mt-1.5 flex flex-wrap items-center gap-1.5">
                        <NotificationStatusBadge status={item.status} />
                        <Badge>{CHANNEL_LABEL[item.channel] ?? item.channel}</Badge>
                        <span className="text-[11px] text-ink-400">попыток: {item.attempts}</span>
                      </span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>

            <Pagination page={page} pageSize={JOURNAL_PAGE_SIZE} total={total} onChange={(next) => setParam("page", next)} className="border-t border-ink-950/[0.06]" />
          </>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Detail drawer
// ---------------------------------------------------------------------------

function NotificationDetailDrawer({
  id,
  onClose,
  onOpenAppointment,
}: {
  id: string;
  onClose: () => void;
  onOpenAppointment: () => void;
}) {
  const timeZone = useAuthStore((state) => state.session?.tenant.timezone ?? "Europe/Moscow");
  const toast = useToast();
  const qc = useQueryClient();
  const openAppointment = useUiStore((state) => state.openAppointment);

  const query = useQuery({
    queryKey: ["notification", id],
    queryFn: () => notificationsApi.get(id),
  });

  const retryMutation = useMutation({
    mutationFn: () => notificationsApi.retry(id),
    onSuccess: () => {
      toast.success("Отправка поставлена в очередь", "Статус обновится после обработки");
      void qc.invalidateQueries({ queryKey: ["notification", id] });
      void qc.invalidateQueries({ queryKey: ["notifications"] });
    },
    onError: (err) => toast.error("Не удалось повторить отправку", errorMessage(err)),
  });

  const notification = query.data;

  if (query.isLoading) {
    return (
      <Drawer open onOpenChange={(open) => !open && onClose()} title="Загрузка уведомления…" width="md">
        <div className="flex justify-center py-16"><Spinner /></div>
      </Drawer>
    );
  }
  if (query.isError || !notification) {
    return (
      <Drawer open onOpenChange={(open) => !open && onClose()} title="Уведомление недоступно" width="md">
        <div className="flex flex-col items-center gap-3 py-12 text-center">
          <p className="text-[14px] font-semibold text-ink-800">{errorMessage(query.error)}</p>
          <Button variant="outline" onClick={onClose}>Закрыть</Button>
        </div>
      </Drawer>
    );
  }

  const payloadEntries = Object.entries(notification.payload ?? {}).filter(([, value]) => value !== null && value !== undefined && typeof value !== "object");

  return (
    <Drawer
      open
      onOpenChange={(open) => !open && onClose()}
      width="md"
      title={notification.subject || "Уведомление"}
      subtitle={
        <span className="flex flex-wrap items-center gap-2">
          <NotificationStatusBadge status={notification.status} />
          <Badge tone={notification.channel === "EMAIL" ? "sky" : "brand"}>{CHANNEL_LABEL[notification.channel] ?? notification.channel}</Badge>
          <span>{NOTIFICATION_EVENT_LABEL[notification.event_type]}</span>
        </span>
      }
    >
      <div className="space-y-5">
        {notification.status === "FAILED" ? (
          <div className="rounded-2xl border border-rose-200 bg-rose-50 p-4">
            <div className="flex items-start gap-3">
              <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-rose-600" />
              <div className="min-w-0 flex-1">
                <p className="text-[13.5px] font-extrabold text-rose-900">Отправка не удалась</p>
                <p className="mt-1 break-words text-[12.5px] leading-relaxed text-rose-800">
                  {notification.last_error ?? "Причина ошибки не сохранена"}
                </p>
                <div className="mt-3 flex flex-wrap items-center gap-2">
                  <Button
                    variant="primary"
                    size="sm"
                    icon={<RotateCcw className="h-3.5 w-3.5" />}
                    loading={retryMutation.isPending}
                    onClick={() => retryMutation.mutate()}
                  >
                    Повторить отправку
                  </Button>
                  <span className="text-[11.5px] text-rose-700/70">Попыток: {notification.attempts}</span>
                </div>
              </div>
            </div>
          </div>
        ) : null}

        <section className="rounded-2xl border border-ink-950/[0.07] bg-white">
          <div className="flex items-center justify-between border-b border-ink-950/[0.05] px-4 py-3">
            <h3 className="text-[13.5px] font-extrabold text-ink-950">Содержание</h3>
            {query.isFetching ? <Spinner className="h-4 w-4" /> : null}
          </div>
          <div className="space-y-3 px-4 py-4">
            <div>
              <p className="text-[11px] font-bold uppercase tracking-[0.06em] text-ink-400">Тема</p>
              <p className="mt-1 text-[13.5px] font-bold text-ink-900">{notification.subject}</p>
            </div>
            <div>
              <p className="text-[11px] font-bold uppercase tracking-[0.06em] text-ink-400">Текст</p>
              <p className="mt-1.5 whitespace-pre-line rounded-xl bg-ink-50/70 px-3.5 py-3 text-[13px] leading-relaxed text-ink-700">
                {notification.body}
              </p>
            </div>
          </div>
        </section>

        <section className="rounded-2xl border border-ink-950/[0.07] bg-white">
          <div className="border-b border-ink-950/[0.05] px-4 py-3">
            <h3 className="text-[13.5px] font-extrabold text-ink-950">Доставка</h3>
          </div>
          <dl className="grid gap-x-4 gap-y-3 px-4 py-4 sm:grid-cols-2">
            <Meta label="Получатель" value={notification.recipient_name ?? (notification.recipient_type === "USER" ? "Сотрудник" : "Клиент")} />
            <Meta label="Адрес" value={notification.recipient_address ?? "В приложении"} />
            <Meta label="Канал" value={CHANNEL_LABEL[notification.channel] ?? notification.channel} />
            <Meta label="Событие" value={NOTIFICATION_EVENT_LABEL[notification.event_type]} />
            <Meta label="Создано" value={formatDateTime(notification.created_at, timeZone)} />
            <Meta label="Запланировано" value={formatDateTime(notification.scheduled_for, timeZone)} />
            <Meta label="Отправлено" value={notification.sent_at ? formatDateTime(notification.sent_at, timeZone) : null} />
            <Meta label="Попыток" value={String(notification.attempts)} />
            {notification.next_attempt_at ? <Meta label="Следующая попытка" value={formatDateTime(notification.next_attempt_at, timeZone)} /> : null}
            {notification.read_at ? <Meta label="Прочитано" value={formatDateTime(notification.read_at, timeZone)} /> : null}
          </dl>
        </section>

        {notification.status === "PENDING" || notification.status === "PROCESSING" ? (
          <p className="rounded-2xl bg-sky-50 px-4 py-3 text-[12.5px] leading-relaxed text-sky-900">
            Уведомление находится в очереди доставки. Статус обновится автоматически после обработки фоновым воркером.
          </p>
        ) : null}
        {notification.status === "SKIPPED" ? (
          <p className="rounded-2xl bg-ink-50 px-4 py-3 text-[12.5px] leading-relaxed text-ink-600">
            Отправка пропущена: канал не настроен или получатель недоступен. {notification.last_error ? `Причина: ${notification.last_error}` : ""}
          </p>
        ) : null}
        {notification.status === "CANCELLED" ? (
          <p className="rounded-2xl bg-ink-50 px-4 py-3 text-[12.5px] leading-relaxed text-ink-600">
            Уведомление отменено и не будет отправлено (например, запись отменили или перенесли до отправки напоминания).
          </p>
        ) : null}

        {payloadEntries.length > 0 ? (
          <section className="rounded-2xl border border-ink-950/[0.07] bg-white">
            <div className="border-b border-ink-950/[0.05] px-4 py-3">
              <h3 className="text-[13.5px] font-extrabold text-ink-950">Данные шаблона</h3>
            </div>
            <dl className="divide-y divide-ink-950/[0.05]">
              {payloadEntries.map(([key, value]) => (
                <div key={key} className="flex items-start justify-between gap-4 px-4 py-2.5">
                  <dt className="font-mono text-[11.5px] text-ink-400">{key}</dt>
                  <dd className="max-w-[60%] break-words text-right text-[12.5px] font-semibold text-ink-800">
                    {String(value)}
                  </dd>
                </div>
              ))}
            </dl>
          </section>
        ) : null}

        {notification.appointment_id ? (
          <Button
            variant="outline"
            className="w-full"
            icon={<FileText className="h-4 w-4" />}
            onClick={() => {
              const appointmentId = notification.appointment_id;
              onOpenAppointment();
              onClose();
              if (appointmentId) openAppointment(appointmentId);
            }}
          >
            Открыть связанную запись
          </Button>
        ) : null}
      </div>
    </Drawer>
  );
}

function Meta({ label, value }: { label: string; value: string | null }) {
  return (
    <div>
      <dt className="text-[11px] font-bold uppercase tracking-[0.06em] text-ink-400">{label}</dt>
      <dd className="mt-0.5 text-[13px] font-semibold text-ink-800">{value ?? "—"}</dd>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Templates
// ---------------------------------------------------------------------------

const SAMPLE_VALUES: Record<string, string> = {
  customer_name: "Анна Ковалёва",
  service_name: "Классический массаж спины",
  starts_at_local: "25 декабря, 14:00",
  organization_name: "Массажный кабинет «Баланс»",
  employee_name: "Елена Соколова",
};

function renderPreview(template: string, values: Record<string, string>): string {
  return template.replace(/\{\{\s*([a-z_]+)\s*\}\}/g, (match, key: string) => values[key] ?? match);
}

function TemplatesPanel() {
  const qc = useQueryClient();
  const toast = useToast();
  const { data: tenant } = useTenant();
  const [editing, setEditing] = useState<NotificationTemplate | null>(null);
  const [togglingId, setTogglingId] = useState<string | null>(null);

  const query = useQuery({
    queryKey: ["notification-templates"],
    queryFn: () => notificationsApi.templates(),
    staleTime: 30000,
  });

  const toggleMutation = useMutation({
    mutationFn: ({ id, is_active }: { id: string; is_active: boolean }) => notificationsApi.updateTemplate(id, { is_active }),
    onSuccess: (updated) => {
      toast.success(updated.is_active ? "Шаблон включён" : "Шаблон отключён", updated.is_active ? undefined : "Уведомления по этому шаблону создаваться не будут");
      setTogglingId(null);
      void qc.invalidateQueries({ queryKey: ["notification-templates"] });
    },
    onError: (err) => {
      toast.error("Не удалось изменить шаблон", errorMessage(err));
      setTogglingId(null);
    },
  });

  const data = query.data;
  const templates = data?.items ?? [];

  const grouped = useMemo(() => {
    const map = new Map<NotificationItem["event_type"], NotificationTemplate[]>();
    for (const template of templates) {
      const list = map.get(template.code);
      if (list) list.push(template);
      else map.set(template.code, [template]);
    }
    return EVENTS.filter((event) => map.has(event)).map((event) => ({ event, items: map.get(event) ?? [] }));
  }, [templates]);

  const previewValues = useMemo(
    () => ({ ...SAMPLE_VALUES, organization_name: tenant?.name ?? SAMPLE_VALUES.organization_name }),
    [tenant?.name],
  );

  if (query.isLoading) {
    return (
      <div className="grid gap-4 lg:grid-cols-2">
        {Array.from({ length: 4 }).map((_, index) => (
          <div key={index} className="surface h-[210px] animate-pulse" />
        ))}
      </div>
    );
  }
  if (query.isError || !data) {
    return (
      <div className="surface">
        <EmptyState
          icon={<Bell className="h-5 w-5" />}
          title="Не удалось загрузить шаблоны"
          description={errorMessage(query.error)}
          action={<Button variant="outline" onClick={() => void query.refetch()}>Повторить</Button>}
        />
      </div>
    );
  }

  return (
    <div className="space-y-5">
      {/* Channel status */}
      <section className="surface p-4 sm:p-5">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <h2 className="text-[15px] font-extrabold tracking-tight text-ink-950">Каналы доставки</h2>
            <p className="mt-0.5 text-[12.5px] text-ink-500">Настроены на стороне сервера. Для ненастроенных каналов отправка пропускается.</p>
          </div>
          <span className="inline-flex items-center gap-1.5 rounded-full bg-ink-50 px-2.5 py-1 text-[11.5px] font-semibold text-ink-500">
            <Settings2 className="h-3.5 w-3.5" />
            Шаблонов: {templates.length}
          </span>
        </div>
        <div className="mt-3.5 flex flex-wrap gap-2">
          {data.channels.map((channel) => (
            <div
              key={channel.channel}
              className={cn(
                "inline-flex items-center gap-2 rounded-xl border px-3 py-2 text-[12.5px] font-bold",
                channel.configured ? "border-brand-200/70 bg-brand-50 text-brand-800" : "border-ink-950/10 bg-ink-50/60 text-ink-500",
              )}
            >
              <span className={cn("h-2 w-2 rounded-full", channel.configured ? "bg-brand-500" : "bg-ink-300")} />
              {CHANNEL_LABEL[channel.channel] ?? channel.channel}
              <span className={cn("text-[11px] font-semibold", channel.configured ? "text-brand-600" : "text-ink-400")}>
                {channel.configured ? "настроен" : "не настроен"}
              </span>
            </div>
          ))}
        </div>
        <div className="mt-3.5 rounded-xl bg-ink-50/60 px-3.5 py-3">
          <p className="text-[11px] font-bold uppercase tracking-[0.06em] text-ink-400">Доступные плейсхолдеры</p>
          <div className="mt-1.5 flex flex-wrap gap-1.5">
            {data.available_placeholders.map((placeholder) => (
              <code key={placeholder} className="rounded-md bg-white px-1.5 py-0.5 text-[11.5px] font-semibold text-ink-700 ring-1 ring-ink-950/[0.06]">
                {`{{${placeholder}}}`}
                <span className="ml-1 font-sans font-normal text-ink-400">{PLACEHOLDER_LABEL[placeholder] ?? ""}</span>
              </code>
            ))}
          </div>
        </div>
      </section>

      {grouped.map((group) => (
        <section key={group.event}>
          <div className="mb-2.5 flex items-center gap-2 px-1">
            <h2 className="text-[15px] font-extrabold tracking-tight text-ink-950">{NOTIFICATION_EVENT_LABEL[group.event]}</h2>
            <Badge>{group.items.length}</Badge>
          </div>
          <div className="grid gap-4 lg:grid-cols-2">
            {group.items.map((template) => (
              <TemplateCard
                key={template.id}
                template={template}
                previewValues={previewValues}
                toggling={togglingId === template.id && toggleMutation.isPending}
                onToggle={(value) => {
                  setTogglingId(template.id);
                  toggleMutation.mutate({ id: template.id, is_active: value });
                }}
                onEdit={() => setEditing(template)}
              />
            ))}
          </div>
        </section>
      ))}

      {editing ? (
        <TemplateEditorModal
          key={editing.id}
          template={editing}
          placeholders={data.available_placeholders}
          previewValues={previewValues}
          onClose={() => setEditing(null)}
        />
      ) : null}
    </div>
  );
}

function TemplateCard({
  template,
  previewValues,
  toggling,
  onToggle,
  onEdit,
}: {
  template: NotificationTemplate;
  previewValues: Record<string, string>;
  toggling: boolean;
  onToggle: (value: boolean) => void;
  onEdit: () => void;
}) {
  return (
    <article className={cn("surface flex flex-col p-4 sm:p-5", !template.is_active && "bg-ink-50/40")}>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-1.5">
            <Badge tone={template.channel === "EMAIL" ? "sky" : template.channel === "IN_APP" ? "brand" : "neutral"}>
              {CHANNEL_LABEL[template.channel] ?? template.channel}
            </Badge>
            {!template.is_active ? <Badge>Отключён</Badge> : null}
            {!template.channel_configured ? <Badge tone="amber">Канал не настроен</Badge> : null}
          </div>
          <h3 className={cn("mt-2 text-[14px] font-extrabold leading-snug", template.is_active ? "text-ink-950" : "text-ink-500")}>{template.subject}</h3>
        </div>
        <Switch checked={template.is_active} onChange={onToggle} disabled={toggling} label={template.is_active ? "Отключить шаблон" : "Включить шаблон"} />
      </div>

      <p className="mt-2 line-clamp-3 whitespace-pre-line text-[12.5px] leading-relaxed text-ink-500">{template.body}</p>

      {!template.channel_configured && template.is_active ? (
        <p className="mt-3 rounded-xl bg-amber-50 px-3 py-2 text-[12px] leading-snug text-amber-900">
          Канал «{CHANNEL_LABEL[template.channel] ?? template.channel}» не подключён: уведомления будут создаваться, но отправка будет пропущена.
        </p>
      ) : null}

      <div className="mt-4 flex items-center justify-between gap-2 border-t border-ink-950/[0.06] pt-3.5">
        <button type="button" onClick={onEdit} className="inline-flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-[12.5px] font-semibold text-brand-700 transition hover:bg-brand-50">
          <Pencil className="h-3.5 w-3.5" />
          Редактировать
        </button>
        <span className="text-[11px] text-ink-400">обновлён {formatDateTime(template.updated_at)}</span>
      </div>

      <div className="mt-3 rounded-xl border border-dashed border-ink-950/10 bg-ink-50/40 px-3.5 py-3">
        <p className="text-[10.5px] font-bold uppercase tracking-[0.08em] text-ink-400">Предпросмотр с примером данных</p>
        <p className="mt-1.5 text-[12.5px] font-bold text-ink-900">{renderPreview(template.subject, previewValues)}</p>
        <p className="mt-1 whitespace-pre-line text-[12px] leading-relaxed text-ink-600">{renderPreview(template.body, previewValues)}</p>
      </div>
    </article>
  );
}

function TemplateEditorModal({
  template,
  placeholders,
  previewValues,
  onClose,
}: {
  template: NotificationTemplate;
  placeholders: string[];
  previewValues: Record<string, string>;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const toast = useToast();
  const bodyRef = useRef<HTMLTextAreaElement>(null);
  const subjectRef = useRef<HTMLInputElement>(null);
  const [subject, setSubject] = useState(template.subject);
  const [body, setBody] = useState(template.body);
  const [isActive, setIsActive] = useState(template.is_active);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [previewMode, setPreviewMode] = useState<"edit" | "preview">("edit");

  const mutation = useMutation({
    mutationFn: () => notificationsApi.updateTemplate(template.id, { subject: subject.trim(), body: body.trim(), is_active: isActive }),
    onSuccess: () => {
      toast.success("Шаблон сохранён");
      void qc.invalidateQueries({ queryKey: ["notification-templates"] });
      onClose();
    },
    onError: (err) => {
      setError(errorMessage(err));
      setFieldErrors({ subject: fieldErrorFrom(err, "subject") ?? "", body: fieldErrorFrom(err, "body") ?? "" });
    },
  });

  const insertPlaceholder = (placeholder: string) => {
    const token = `{{${placeholder}}}`;
    if (previewMode !== "edit") setPreviewMode("edit");
    const activeElement = document.activeElement;
    if (activeElement === subjectRef.current && subjectRef.current) {
      const input = subjectRef.current;
      const start = input.selectionStart ?? subject.length;
      const end = input.selectionEnd ?? subject.length;
      const next = `${subject.slice(0, start)}${token}${subject.slice(end)}`;
      setSubject(next);
      window.requestAnimationFrame(() => {
        input.focus();
        input.setSelectionRange(start + token.length, start + token.length);
      });
      return;
    }
    const textarea = bodyRef.current;
    const start = textarea?.selectionStart ?? body.length;
    const end = textarea?.selectionEnd ?? body.length;
    const next = `${body.slice(0, start)}${token}${body.slice(end)}`;
    setBody(next);
    window.requestAnimationFrame(() => {
      textarea?.focus();
      textarea?.setSelectionRange(start + token.length, start + token.length);
    });
  };

  // Focus the body at the end when opening edit mode so placeholder insertion is predictable.
  useEffect(() => {
    if (previewMode === "edit") {
      const textarea = bodyRef.current;
      if (textarea && textarea.selectionStart === 0 && textarea.selectionEnd === 0) {
        textarea.setSelectionRange(textarea.value.length, textarea.value.length);
      }
    }
  }, [previewMode]);

  const submit = () => {
    setError(null);
    const errors: Record<string, string> = {};
    if (!subject.trim()) errors.subject = "Укажите тему уведомления";
    else if (subject.trim().length > 255) errors.subject = "Тема не должна превышать 255 символов";
    if (!body.trim()) errors.body = "Укажите текст уведомления";
    else if (body.trim().length > 10000) errors.body = "Текст не должен превышать 10 000 символов";
    setFieldErrors(errors);
    if (Object.keys(errors).length) return;
    mutation.mutate();
  };

  return (
    <Modal
      open
      onOpenChange={(next) => !next && onClose()}
      title="Редактирование шаблона"
      description={`${NOTIFICATION_EVENT_LABEL[template.code]} · ${CHANNEL_LABEL[template.channel] ?? template.channel}`}
      size="lg"
      footer={
        <>
          <Button variant="outline" onClick={onClose} disabled={mutation.isPending}>Отмена</Button>
          <Button variant="primary" icon={<Save className="h-4 w-4" />} loading={mutation.isPending} onClick={submit}>Сохранить шаблон</Button>
        </>
      }
    >
      <div className="space-y-4">
        {!template.channel_configured ? (
          <p className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-[12.5px] leading-snug text-amber-900">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            Канал «{CHANNEL_LABEL[template.channel] ?? template.channel}» не настроен на сервере — шаблон можно подготовить заранее, но отправка будет пропускаться до подключения канала.
          </p>
        ) : null}

        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap gap-1.5">
            {placeholders.map((placeholder) => (
              <button
                key={placeholder}
                type="button"
                onClick={() => insertPlaceholder(placeholder)}
                title={PLACEHOLDER_LABEL[placeholder]}
                className="rounded-lg bg-ink-50 px-2 py-1 text-[11.5px] font-semibold text-ink-600 ring-1 ring-ink-950/[0.06] transition hover:bg-brand-50 hover:text-brand-700 hover:ring-brand-200"
              >
                {`+ {{${placeholder}}}`}
              </button>
            ))}
          </div>
          <Segmented
            size="sm"
            value={previewMode}
            onChange={setPreviewMode}
            options={[
              { value: "edit", label: "Текст" },
              { value: "preview", label: "Предпросмотр" },
            ]}
          />
        </div>

        {previewMode === "edit" ? (
          <>
            <Input
              ref={subjectRef}
              label="Тема"
              required
              value={subject}
              error={fieldErrors.subject || undefined}
              hint="Для push и SMS тема может не отображаться получателю"
              onChange={(event) => setSubject(event.target.value)}
            />
            <Textarea
              ref={bodyRef}
              label="Текст уведомления"
              required
              rows={9}
              value={body}
              error={fieldErrors.body || undefined}
              hint="Плейсхолдеры вставляются в позицию курсора. Нажмите на чип выше, чтобы вставить."
              onChange={(event) => setBody(event.target.value)}
            />
          </>
        ) : (
          <div className="rounded-2xl border border-ink-950/[0.07] bg-ink-50/40 p-4">
            <p className="text-[10.5px] font-bold uppercase tracking-[0.08em] text-ink-400">Так увидит сообщение получатель</p>
            <p className="mt-2 text-[14px] font-extrabold text-ink-950">{renderPreview(subject, previewValues) || "—"}</p>
            <p className="mt-2 whitespace-pre-line rounded-xl bg-white px-3.5 py-3 text-[13px] leading-relaxed text-ink-700 ring-1 ring-ink-950/[0.06]">
              {renderPreview(body, previewValues) || "—"}
            </p>
          </div>
        )}

        <div className="rounded-2xl border border-ink-950/[0.07] bg-white p-3.5">
          <div className="flex items-center justify-between gap-3">
            <div>
              <p className="text-[13px] font-bold text-ink-900">Шаблон активен</p>
              <p className="mt-0.5 text-[12px] text-ink-500">Отключённый шаблон не создаёт уведомления по этому событию</p>
            </div>
            <Switch checked={isActive} onChange={setIsActive} label="Шаблон активен" />
          </div>
        </div>

        {error ? <FormError>{error}</FormError> : null}
      </div>
    </Modal>
  );
}

// ---------------------------------------------------------------------------
// Inbox
// ---------------------------------------------------------------------------

function InboxPanel({ isAdmin, onOpenDetail }: { isAdmin: boolean; onOpenDetail?: (id: string) => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const timeZone = useAuthStore((state) => state.session?.tenant.timezone ?? "Europe/Moscow");
  const openAppointment = useUiStore((state) => state.openAppointment);
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [page, setPage] = useState(1);

  const query = useQuery({
    queryKey: ["me-notifications", "page", { unreadOnly, page }],
    queryFn: () => notificationsApi.my({ unread_only: unreadOnly || undefined, page, page_size: INBOX_PAGE_SIZE }),
    placeholderData: (previous) => previous,
    refetchInterval: 25000,
  });

  const readMutation = useMutation({
    mutationFn: (id: string) => notificationsApi.markRead(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["me-notifications"] });
    },
  });

  const readAllMutation = useMutation({
    mutationFn: () => notificationsApi.markAllRead(),
    onSuccess: (result) => {
      toast.success("Все уведомления прочитаны", result.updated > 0 ? `Отмечено: ${result.updated}` : undefined);
      void qc.invalidateQueries({ queryKey: ["me-notifications"] });
    },
    onError: (err) => toast.error("Не удалось отметить уведомления", errorMessage(err)),
  });

  const data = query.data;
  const items = data?.items ?? [];
  const unread = data?.unread_count ?? 0;

  const handleClick = (item: NotificationItem) => {
    if (!item.read_at) readMutation.mutate(item.id);
    if (isAdmin && onOpenDetail) {
      onOpenDetail(item.id);
      return;
    }
    if (item.appointment_id) openAppointment(item.appointment_id);
  };

  return (
    <div className="space-y-4">
      <div className="surface flex flex-col gap-3 p-3.5 sm:flex-row sm:items-center sm:justify-between sm:p-4">
        <div className="flex flex-wrap items-center gap-3">
          <span className={cn("inline-flex items-center gap-2 rounded-xl px-3 py-2 text-[12.5px] font-bold", unread > 0 ? "bg-brand-50 text-brand-800" : "bg-ink-50 text-ink-500")}>
            {unread > 0 ? <BellRing className="h-4 w-4" /> : <MailOpen className="h-4 w-4" />}
            {unread > 0 ? `Непрочитанных: ${unread}` : "Все прочитано"}
          </span>
          <button
            type="button"
            onClick={() => {
              setUnreadOnly((value) => !value);
              setPage(1);
            }}
            className={cn(
              "rounded-xl border px-3 py-2 text-[12.5px] font-semibold transition",
              unreadOnly ? "border-brand-300 bg-brand-50 text-brand-800" : "border-ink-950/10 bg-white text-ink-600 hover:border-ink-950/20",
            )}
          >
            {unreadOnly ? "Показаны только непрочитанные" : "Только непрочитанные"}
          </button>
        </div>
        <div className="flex items-center gap-2">
          {query.isFetching ? <Spinner className="h-4 w-4" /> : null}
          <Button
            variant="outline"
            size="sm"
            icon={<CheckCheck className="h-3.5 w-3.5" />}
            disabled={unread === 0}
            loading={readAllMutation.isPending}
            onClick={() => readAllMutation.mutate()}
          >
            Прочитать все
          </Button>
        </div>
      </div>

      <div className="surface overflow-hidden">
        {query.isLoading && !data ? (
          <div className="space-y-2 p-4">
            {Array.from({ length: 5 }).map((_, index) => (
              <Skeleton key={index} className="h-16 w-full" />
            ))}
          </div>
        ) : query.isError ? (
          <EmptyState
            icon={<Bell className="h-5 w-5" />}
            title="Не удалось загрузить уведомления"
            description={errorMessage(query.error)}
            action={<Button variant="outline" onClick={() => void query.refetch()}>Повторить</Button>}
          />
        ) : items.length === 0 ? (
          <EmptyState
            icon={<MailOpen className="h-5 w-5" />}
            title={unreadOnly ? "Непрочитанных нет" : "Уведомлений пока нет"}
            description={
              unreadOnly
                ? "Все входящие сообщения прочитаны."
                : isAdmin
                  ? "Здесь появятся ваши уведомления о новых записях и изменениях в расписании."
                  : "Когда клиент запишется к вам или изменит запись, здесь появится уведомление."
            }
            action={unreadOnly ? <Button variant="outline" onClick={() => setUnreadOnly(false)}>Показать все</Button> : undefined}
          />
        ) : (
          <>
            <ul className={cn("divide-y divide-ink-950/[0.05] transition", query.isFetching && "opacity-70")}>
              {items.map((item) => {
                const unreadItem = !item.read_at;
                return (
                  <li key={item.id}>
                    <button
                      type="button"
                      onClick={() => handleClick(item)}
                      className={cn(
                        "flex w-full items-start gap-3 px-4 py-3.5 text-left transition hover:bg-ink-50/70 sm:px-5",
                        unreadItem && "bg-brand-50/40",
                      )}
                    >
                      <span
                        className={cn(
                          "mt-0.5 flex h-10 w-10 shrink-0 items-center justify-center rounded-xl",
                          unreadItem ? "bg-brand-100 text-brand-700" : "bg-ink-100 text-ink-500",
                        )}
                      >
                        <BellRing className="h-[18px] w-[18px]" />
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="flex items-start justify-between gap-3">
                          <span className={cn("text-[13.5px] leading-snug text-ink-900", unreadItem ? "font-extrabold" : "font-semibold")}>
                            {item.subject}
                          </span>
                          {unreadItem ? <span className="mt-1.5 h-2 w-2 shrink-0 rounded-full bg-brand-500" aria-label="Непрочитанное" /> : null}
                        </span>
                        <span className="mt-1 block text-[12px] text-ink-400">
                          {NOTIFICATION_EVENT_LABEL[item.event_type]} · {formatDateTime(item.created_at, timeZone)}
                        </span>
                        {item.appointment_id ? (
                          <span className="mt-1.5 inline-flex items-center gap-1 text-[12px] font-semibold text-brand-700">
                            {isAdmin ? "Открыть детали" : "Открыть запись"}
                            <ChevronRight className="h-3.5 w-3.5" />
                          </span>
                        ) : null}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
            <Pagination page={page} pageSize={INBOX_PAGE_SIZE} total={data?.total ?? 0} onChange={setPage} className="border-t border-ink-950/[0.06]" />
          </>
        )}
      </div>
      {isAdmin && data ? (
        <p className="px-1 text-[12px] text-ink-400">
          Показаны ваши личные уведомления в приложении. Все отправки клиентам и сотрудникам доступны во вкладке «Журнал».
        </p>
      ) : null}
    </div>
  );
}

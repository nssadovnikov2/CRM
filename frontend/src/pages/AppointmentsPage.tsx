import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { CalendarDays, ClipboardList, Plus, Search, X } from "lucide-react";
import { appointmentsApi } from "@/api";
import { Button } from "@/components/ui/Button";
import { Input, Select } from "@/components/ui/Form";
import {
  AppointmentStatusBadge,
  Avatar,
  EmptyState,
  PaymentStatusBadge,
  TableSkeleton,
} from "@/components/ui/Misc";
import { Pagination } from "@/components/ui/Pagination";
import { useDebounced, useEmployeesDirectory } from "@/hooks/useCommon";
import { dateKeyOf, formatDateKey, formatDateKeyShort, timeLabelOf, weekdayShort } from "@/lib/datetime";
import { APPOINTMENT_STATUS_LABEL } from "@/lib/labels";
import { shortNameOf } from "@/lib/people";
import { cn, formatMoney } from "@/lib/utils";
import { useAuthStore } from "@/store/auth";
import { useUiStore } from "@/store/ui";
import type { Appointment, AppointmentStatus } from "@/types/api";

const PAGE_SIZE = 12;
const STATUSES: AppointmentStatus[] = ["BOOKED", "CONFIRMED", "COMPLETED", "CANCELLED", "NO_SHOW"];

export function AppointmentsPage() {
  const [params, setParams] = useSearchParams();
  const openAppointment = useUiStore((state) => state.openAppointment);
  const openNewAppointment = useUiStore((state) => state.openNewAppointment);
  const timeZone = useAuthStore((state) => state.session?.tenant.timezone ?? "Europe/Moscow");
  const { employees, isAdmin } = useEmployeesDirectory();

  const q = params.get("q") ?? "";
  const status = params.get("status") ?? "";
  const employee = params.get("employee") ?? "";
  const from = params.get("from") ?? "";
  const to = params.get("to") ?? "";
  const sort = params.get("sort") === "starts_at" ? "starts_at" : "-starts_at";
  const page = Math.max(1, Number(params.get("page") ?? "1") || 1);
  const debouncedQ = useDebounced(q, 300);

  const setParam = (key: string, value: string | number | null) => {
    const next = new URLSearchParams(params);
    if (value === null || value === "" || (key === "page" && value === 1)) next.delete(key);
    else next.set(key, String(value));
    if (key !== "page") next.delete("page");
    setParams(next, { replace: true });
  };

  const hasFilters = Boolean(q || status || employee || from || to);

  const query = useQuery({
    queryKey: ["appointments", "list", { q: debouncedQ, status, employee, from, to, sort, page }],
    queryFn: () =>
      appointmentsApi.list({
        q: debouncedQ || undefined,
        status: status ? [status] : undefined,
        employee_id: employee || undefined,
        date_from: from || undefined,
        date_to: to || undefined,
        sort,
        page,
        page_size: PAGE_SIZE,
      }),
    placeholderData: (previous) => previous,
  });

  const resetFilters = () => {
    const next = new URLSearchParams();
    if (status) next.set("status", status);
    setParams(next, { replace: true });
  };

  const items = query.data?.items ?? [];
  const total = query.data?.total ?? 0;
  const statusOptions = useMemo(
    () => [{ value: "", label: "Все статусы" }, ...STATUSES.map((item) => ({ value: item, label: APPOINTMENT_STATUS_LABEL[item] }))],
    [],
  );

  return (
    <div className="space-y-4">
      {/* Filters */}
      <div className="surface p-3.5 sm:p-4">
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-[minmax(220px,1.4fr)_minmax(150px,0.8fr)_minmax(120px,0.6fr)_minmax(140px,0.8fr)_minmax(140px,0.8fr)_minmax(150px,0.8fr)]">
          <Input
            placeholder="Поиск: клиент, телефон, услуга…"
            leading={<Search className="h-4 w-4" />}
            value={q}
            onChange={(event) => setParam("q", event.target.value)}
            trailing={
              q ? (
                <button type="button" aria-label="Очистить поиск" onClick={() => setParam("q", "")} className="flex h-8 w-8 items-center justify-center rounded-lg text-ink-400 hover:bg-ink-50">
                  <X className="h-4 w-4" />
                </button>
              ) : undefined
            }
          />
          <Select value={status} onChange={(event) => setParam("status", event.target.value)} options={statusOptions} />
          {isAdmin ? (
            <Select
              value={employee}
              onChange={(event) => setParam("employee", event.target.value)}
              options={[{ value: "", label: "Все специалисты" }, ...employees.map((item) => ({ value: item.id, label: shortNameOf(item) }))]}
            />
          ) : (
            <div className="hidden xl:block" />
          )}
          <Input type="date" aria-label="Дата с" value={from} max={to || undefined} onChange={(event) => setParam("from", event.target.value)} />
          <Input type="date" aria-label="Дата по" value={to} min={from || undefined} onChange={(event) => setParam("to", event.target.value)} />
          <Select
            value={sort}
            onChange={(event) => setParam("sort", event.target.value === "-starts_at" ? "" : event.target.value)}
            options={[
              { value: "-starts_at", label: "Сначала новые" },
              { value: "starts_at", label: "Сначала ранние" },
            ]}
          />
        </div>
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2 text-[12.5px] text-ink-500">
            <ClipboardList className="h-4 w-4 text-ink-400" />
            {query.isLoading ? (
              "Загружаем записи…"
            ) : (
              <span>
                Найдено: <span className="font-bold text-ink-900">{total}</span>
              </span>
            )}
            {hasFilters ? (
              <button type="button" onClick={resetFilters} className="font-semibold text-brand-700 underline-offset-2 hover:underline">
                Сбросить фильтры
              </button>
            ) : null}
          </div>
          <Button variant="secondary" size="sm" icon={<Plus className="h-3.5 w-3.5" />} onClick={() => openNewAppointment()}>
            Новая запись
          </Button>
        </div>
      </div>

      {/* Table (desktop) */}
      <div className="surface hidden overflow-hidden md:block">
        {query.isLoading && !query.data ? (
          <TableSkeleton rows={6} cols={6} />
        ) : query.isError ? (
          <EmptyState
            icon={<ClipboardList className="h-5 w-5" />}
            title="Не удалось загрузить записи"
            description="Проверьте соединение с сервером и попробуйте ещё раз."
            action={
              <Button variant="outline" onClick={() => void query.refetch()}>
                Повторить
              </Button>
            }
          />
        ) : items.length === 0 ? (
          <EmptyState
            icon={<CalendarDays className="h-5 w-5" />}
            title={hasFilters ? "По фильтрам ничего не найдено" : "Записей пока нет"}
            description={
              hasFilters
                ? "Попробуйте изменить период, статус или строку поиска."
                : "Создайте первую запись — она появится в расписании и в этом списке."
            }
            action={
              hasFilters ? (
                <Button variant="outline" onClick={resetFilters}>
                  Сбросить фильтры
                </Button>
              ) : (
                <Button variant="secondary" icon={<Plus className="h-4 w-4" />} onClick={() => openNewAppointment()}>
                  Новая запись
                </Button>
              )
            }
          />
        ) : (
          <div className={cn("overflow-x-auto scrollbar-thin transition", query.isFetching && "opacity-70")}>
            <table className="w-full min-w-[900px] text-left">
              <thead>
                <tr className="table-head">
                  <th className="px-4 py-2.5">Дата и время</th>
                  <th className="px-4 py-2.5">Клиент</th>
                  <th className="px-4 py-2.5">Услуга</th>
                  <th className="px-4 py-2.5">Специалист</th>
                  <th className="px-4 py-2.5">Статус</th>
                  <th className="px-4 py-2.5 text-right">Сумма</th>
                  <th className="px-4 py-2.5">Оплата</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ink-950/[0.05]">
                {items.map((appointment) => (
                  <AppointmentRow key={appointment.id} appointment={appointment} timeZone={timeZone} onOpen={() => openAppointment(appointment.id)} />
                ))}
              </tbody>
            </table>
          </div>
        )}
        <Pagination page={page} pageSize={PAGE_SIZE} total={total} onChange={(next) => setParam("page", next)} className="border-t border-ink-950/[0.06]" />
      </div>

      {/* Cards (mobile) */}
      <div className="space-y-2.5 md:hidden">
        {query.isLoading && !query.data ? (
          Array.from({ length: 4 }).map((_, index) => <div key={index} className="surface h-[116px] animate-pulse" />)
        ) : query.isError ? (
          <div className="surface">
            <EmptyState
              icon={<ClipboardList className="h-5 w-5" />}
              title="Не удалось загрузить записи"
              description="Проверьте соединение и попробуйте ещё раз."
              action={
                <Button variant="outline" onClick={() => void query.refetch()}>
                  Повторить
                </Button>
              }
            />
          </div>
        ) : items.length === 0 ? (
          <div className="surface">
            <EmptyState
              icon={<CalendarDays className="h-5 w-5" />}
              title={hasFilters ? "Ничего не найдено" : "Записей пока нет"}
              description={hasFilters ? "Измените фильтры или поиск." : "Создайте первую запись."}
              action={
                hasFilters ? (
                  <Button variant="outline" onClick={resetFilters}>
                    Сбросить фильтры
                  </Button>
                ) : (
                  <Button variant="secondary" icon={<Plus className="h-4 w-4" />} onClick={() => openNewAppointment()}>
                    Новая запись
                  </Button>
                )
              }
            />
          </div>
        ) : (
          items.map((appointment) => {
            const dayKey = dateKeyOf(appointment.starts_at, timeZone);
            return (
              <button
                key={appointment.id}
                type="button"
                onClick={() => openAppointment(appointment.id)}
                className="surface flex w-full items-start gap-3 p-3.5 text-left transition active:bg-ink-50"
              >
                <div className="flex w-[54px] shrink-0 flex-col items-center rounded-xl bg-ink-50 px-1 py-2">
                  <span className="text-[10.5px] font-bold uppercase text-ink-400">{weekdayShort(dayKey)}</span>
                  <span className="text-[14px] font-extrabold tabular-nums leading-tight text-ink-950">{timeLabelOf(appointment.starts_at, timeZone)}</span>
                  <span className="text-[10.5px] font-semibold text-ink-400">{formatDateKeyShort(dayKey)}</span>
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-start justify-between gap-2">
                    <p className="truncate text-[14px] font-bold text-ink-950">{shortNameOf(appointment.customer)}</p>
                    <AppointmentStatusBadge status={appointment.status} />
                  </div>
                  <p className="mt-0.5 truncate text-[12.5px] text-ink-500">{appointment.service_name}</p>
                  <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
                    <span className="flex items-center gap-1.5 text-[12px] text-ink-500">
                      <Avatar last={appointment.employee.last_name} first={appointment.employee.first_name} color={appointment.employee.color} size="xs" />
                      {shortNameOf(appointment.employee)}
                    </span>
                    <span className="flex items-center gap-2">
                      <PaymentStatusBadge status={appointment.payment_summary.payment_status} />
                      <span className="text-[13px] font-extrabold text-ink-950">{formatMoney(appointment.total_due_minor, appointment.currency)}</span>
                    </span>
                  </div>
                </div>
              </button>
            );
          })
        )}
        <div className="surface">
          <Pagination page={page} pageSize={PAGE_SIZE} total={total} onChange={(next) => setParam("page", next)} />
        </div>
      </div>
    </div>
  );
}

function AppointmentRow({ appointment, timeZone, onOpen }: { appointment: Appointment; timeZone: string; onOpen: () => void }) {
  const dayKey = dateKeyOf(appointment.starts_at, timeZone);
  const summary = appointment.payment_summary;
  return (
    <tr onClick={onOpen} className="cursor-pointer transition hover:bg-brand-50/30">
      <td className="whitespace-nowrap px-4 py-3">
        <p className="text-[13.5px] font-bold tabular-nums text-ink-950">
          {timeLabelOf(appointment.starts_at, timeZone)}–{timeLabelOf(appointment.ends_at, timeZone)}
        </p>
        <p className="text-[11.5px] text-ink-400">
          {weekdayShort(dayKey)}, {formatDateKey(dayKey)}
        </p>
      </td>
      <td className="px-4 py-3">
        <div className="flex items-center gap-2.5">
          <Avatar last={appointment.customer.last_name} first={appointment.customer.first_name} size="sm" />
          <div className="min-w-0">
            <p className="truncate text-[13px] font-bold text-ink-900">{shortNameOf(appointment.customer)}</p>
            <p className="truncate text-[11.5px] text-ink-400">{appointment.customer.phone ?? "телефон не указан"}</p>
          </div>
        </div>
      </td>
      <td className="max-w-[220px] px-4 py-3">
        <p className="truncate text-[13px] font-semibold text-ink-800">{appointment.service_name}</p>
        <p className="text-[11.5px] text-ink-400">{appointment.duration_minutes} мин</p>
      </td>
      <td className="whitespace-nowrap px-4 py-3">
        <div className="flex items-center gap-2">
          <Avatar last={appointment.employee.last_name} first={appointment.employee.first_name} color={appointment.employee.color} size="xs" />
          <span className="text-[13px] font-medium text-ink-700">{shortNameOf(appointment.employee)}</span>
        </div>
      </td>
      <td className="whitespace-nowrap px-4 py-3">
        <AppointmentStatusBadge status={appointment.status} />
      </td>
      <td className="whitespace-nowrap px-4 py-3 text-right">
        <p className="text-[13.5px] font-extrabold tabular-nums text-ink-950">{formatMoney(appointment.total_due_minor, appointment.currency)}</p>
        {appointment.discount_amount_minor > 0 ? (
          <p className="text-[11.5px] text-ink-400 line-through">{formatMoney(appointment.base_price_minor, appointment.currency)}</p>
        ) : null}
      </td>
      <td className="whitespace-nowrap px-4 py-3">
        <PaymentStatusBadge status={summary.payment_status} />
        {summary.balance_minor > 0 && summary.payment_status !== "NOT_REQUIRED" ? (
          <p className="mt-1 text-[11.5px] font-semibold text-amber-700">остаток {formatMoney(summary.balance_minor, appointment.currency)}</p>
        ) : null}
      </td>
    </tr>
  );
}

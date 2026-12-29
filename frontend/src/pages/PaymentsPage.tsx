import { useMemo } from "react";
import { useQueries, useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { ArrowDownLeft, ArrowUpRight, ChevronRight, ReceiptText, RotateCcw, Wallet } from "lucide-react";
import { appointmentsApi, paymentsApi } from "@/api";
import { fetchAllPages } from "@/api/pagination";
import { errorMessage } from "@/api/errors";
import { Button } from "@/components/ui/Button";
import { Input, Select } from "@/components/ui/Form";
import { Badge, EmptyState, Skeleton, Spinner } from "@/components/ui/Misc";
import { Pagination } from "@/components/ui/Pagination";
import { addDaysKey, formatDateKey, formatDateTime, todayKey } from "@/lib/datetime";
import { PAYMENT_METHOD_LABEL } from "@/lib/labels";
import { shortNameOf } from "@/lib/people";
import { cn, formatMoney, pluralize } from "@/lib/utils";
import { useAuthStore } from "@/store/auth";
import { useUiStore } from "@/store/ui";
import type { Payment, PaymentMethod } from "@/types/api";

const PAGE_SIZE = 15;
const METHODS: PaymentMethod[] = ["CARD", "CASH", "TRANSFER", "OTHER"];

const METHOD_BAR: Record<PaymentMethod, string> = {
  CARD: "bg-brand-600",
  CASH: "bg-brand-300",
  TRANSFER: "bg-sky-500",
  OTHER: "bg-ink-300",
};

export function PaymentsPage() {
  const [params, setParams] = useSearchParams();
  const timeZone = useAuthStore((state) => state.session?.tenant.timezone ?? "Europe/Moscow");
  const currency = useAuthStore((state) => state.session?.tenant.currency ?? "RUB");
  const openAppointment = useUiStore((state) => state.openAppointment);
  const today = todayKey(timeZone);

  const defaultFrom = addDaysKey(today, -29);
  const from = params.get("from") ?? defaultFrom;
  const to = params.get("to") ?? today;
  const method = params.get("method") ?? "";
  const kind = params.get("kind") ?? "";
  const page = Math.max(1, Number(params.get("page") ?? "1") || 1);
  const hasCustomPeriod = params.has("from") || params.has("to");

  const setParam = (key: string, value: string | number | null) => {
    const next = new URLSearchParams(params);
    if (value === null || value === "") next.delete(key);
    else next.set(key, String(value));
    if (key !== "page") next.delete("page");
    setParams(next, { replace: true });
  };

  const resetFilters = () => setParams(new URLSearchParams(), { replace: true });

  const listQuery = useQuery({
    queryKey: ["payments", "list", { from, to, method, kind, page }],
    queryFn: () =>
      paymentsApi.list({
        date_from: from || undefined,
        date_to: to || undefined,
        method: method ? [method] : undefined,
        kind: kind ? [kind] : undefined,
        page,
        page_size: PAGE_SIZE,
      }),
    placeholderData: (previous) => previous,
  });

  const summaryQuery = useQuery({
    queryKey: ["payments", "summary", { from, to, method, kind }],
    queryFn: () =>
      fetchAllPages<Payment>((currentPage, pageSize) =>
        paymentsApi.list({
          date_from: from || undefined,
          date_to: to || undefined,
          method: method ? [method] : undefined,
          kind: kind ? [kind] : undefined,
          page: currentPage,
          page_size: pageSize,
        }),
      ),
  });

  const items = listQuery.data?.items ?? [];
  const total = listQuery.data?.total ?? 0;

  const appointmentIds = useMemo(() => [...new Set(items.map((item) => item.appointment_id))], [items]);
  const appointmentQueries = useQueries({
    queries: appointmentIds.map((id) => ({
      queryKey: ["appointment", id],
      queryFn: () => appointmentsApi.get(id),
      staleTime: 30000,
    })),
  });
  const appointmentMap = useMemo(() => {
    const map = new Map<string, { customerName: string; serviceName: string; startsAt: string }>();
    appointmentQueries.forEach((query, index) => {
      if (query.data) {
        map.set(appointmentIds[index], {
          customerName: shortNameOf(query.data.customer),
          serviceName: query.data.service_name,
          startsAt: query.data.starts_at,
        });
      }
    });
    return map;
  }, [appointmentQueries, appointmentIds]);

  const summary = useMemo(() => {
    const list = summaryQuery.data ?? [];
    let received = 0;
    let refunded = 0;
    const byMethod = new Map<PaymentMethod, number>();
    for (const payment of list) {
      if (payment.kind === "RECEIVED") {
        received += payment.amount_minor;
        byMethod.set(payment.method, (byMethod.get(payment.method) ?? 0) + payment.amount_minor);
      } else {
        refunded += payment.amount_minor;
      }
    }
    return { received, refunded, net: received - refunded, count: list.length, byMethod };
  }, [summaryQuery.data]);

  const methodBreakdown = METHODS.map((item) => ({ method: item, value: summary.byMethod.get(item) ?? 0 })).filter((item) => item.value > 0);
  const maxMethodValue = Math.max(1, ...methodBreakdown.map((item) => item.value));

  return (
    <div className="space-y-4">
      {/* Filters */}
      <div className="surface p-3.5 sm:p-4">
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-[repeat(4,minmax(0,1fr))_auto]">
          <Input label="Период с" type="date" value={from} max={to || undefined} onChange={(event) => setParam("from", event.target.value)} />
          <Input label="Период по" type="date" value={to} min={from || undefined} onChange={(event) => setParam("to", event.target.value)} />
          <Select
            label="Способ оплаты"
            value={method}
            onChange={(event) => setParam("method", event.target.value)}
            options={[{ value: "", label: "Все способы" }, ...METHODS.map((item) => ({ value: item, label: PAYMENT_METHOD_LABEL[item] }))]}
          />
          <Select
            label="Тип операции"
            value={kind}
            onChange={(event) => setParam("kind", event.target.value)}
            options={[
              { value: "", label: "Поступления и возвраты" },
              { value: "RECEIVED", label: "Только поступления" },
              { value: "REFUND", label: "Только возвраты" },
            ]}
          />
          <div className="flex items-end">
            <Button variant="outline" className="w-full" onClick={resetFilters} disabled={!hasCustomPeriod && !method && !kind && page === 1}>
              За 30 дней
            </Button>
          </div>
        </div>
      </div>

      {/* Summary */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <SummaryCard label="Поступило" value={formatMoney(summary.received, currency)} hint={hasCustomPeriod ? `${formatDateKey(from)} — ${formatDateKey(to)}` : "за последние 30 дней"} tone="brand" loading={summaryQuery.isLoading} icon={<ArrowDownLeft className="h-[18px] w-[18px]" />} />
        <SummaryCard label="Возвраты" value={formatMoney(summary.refunded, currency)} hint="оформлены по платежам" tone="violet" loading={summaryQuery.isLoading} icon={<ArrowUpRight className="h-[18px] w-[18px]" />} />
        <SummaryCard label="Чистая выручка" value={formatMoney(summary.net, currency)} hint="поступления минус возвраты" tone="ink" loading={summaryQuery.isLoading} icon={<Wallet className="h-[18px] w-[18px]" />} />
        <SummaryCard label="Операций" value={String(summary.count)} hint={pluralize(summary.count, "платёж", "платежа", "платежей")} tone="sky" loading={summaryQuery.isLoading} icon={<ReceiptText className="h-[18px] w-[18px]" />} />
      </div>

      <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_320px]">
        {/* Journal */}
        <div className="min-w-0 space-y-3">
          <div className="surface overflow-hidden">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-ink-950/[0.06] px-4 py-3.5 sm:px-5">
              <div>
                <h2 className="text-[16px] font-extrabold tracking-tight text-ink-950">Журнал платежей</h2>
                <p className="mt-0.5 text-[12.5px] text-ink-500">Нажмите на строку, чтобы открыть запись и оформить возврат</p>
              </div>
              {listQuery.isFetching ? <Spinner className="h-4 w-4" /> : null}
            </div>

            {listQuery.isLoading && !listQuery.data ? (
              <div className="space-y-2 p-4">
                {Array.from({ length: 6 }).map((_, index) => (
                  <Skeleton key={index} className="h-14 w-full" />
                ))}
              </div>
            ) : listQuery.isError ? (
              <EmptyState
                icon={<Wallet className="h-5 w-5" />}
                title="Не удалось загрузить платежи"
                description={errorMessage(listQuery.error)}
                action={<Button variant="outline" onClick={() => void listQuery.refetch()}>Повторить</Button>}
              />
            ) : items.length === 0 ? (
              <EmptyState
                icon={<ReceiptText className="h-5 w-5" />}
                title="Платежей за период нет"
                description="Измените период или фильтры. Оплаты принимаются в карточке записи."
                action={<Button variant="outline" onClick={resetFilters}>Показать за 30 дней</Button>}
              />
            ) : (
              <>
                {/* Desktop table */}
                <div className="hidden overflow-x-auto scrollbar-thin md:block">
                  <table className="w-full min-w-[760px] text-left">
                    <thead>
                      <tr className="table-head">
                        <th className="px-4 py-2.5">Дата</th>
                        <th className="px-4 py-2.5">Операция</th>
                        <th className="px-4 py-2.5">Клиент и услуга</th>
                        <th className="px-4 py-2.5">Способ</th>
                        <th className="px-4 py-2.5 text-right">Сумма</th>
                        <th className="w-8 px-2 py-2.5" />
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-ink-950/[0.05]">
                      {items.map((payment) => {
                        const info = appointmentMap.get(payment.appointment_id);
                        const isRefund = payment.kind === "REFUND";
                        return (
                          <tr
                            key={payment.id}
                            onClick={() => openAppointment(payment.appointment_id)}
                            className="cursor-pointer transition hover:bg-brand-50/30"
                          >
                            <td className="whitespace-nowrap px-4 py-3 text-[12.5px] font-semibold text-ink-700">{formatDateTime(payment.paid_at, timeZone)}</td>
                            <td className="whitespace-nowrap px-4 py-3">
                              {isRefund ? <Badge tone="violet">Возврат</Badge> : <Badge tone="brand">Поступление</Badge>}
                            </td>
                            <td className="px-4 py-3">
                              {info ? (
                                <>
                                  <p className="text-[13px] font-bold text-ink-900">{info.customerName}</p>
                                  <p className="text-[11.5px] text-ink-400">{info.serviceName}</p>
                                </>
                              ) : (
                                <div className="space-y-1.5">
                                  <Skeleton className="h-3.5 w-32" />
                                  <Skeleton className="h-3 w-24" />
                                </div>
                              )}
                              {payment.note ? <p className="mt-0.5 max-w-[240px] truncate text-[11.5px] text-ink-500">{payment.note}</p> : null}
                            </td>
                            <td className="whitespace-nowrap px-4 py-3 text-[12.5px] text-ink-600">{PAYMENT_METHOD_LABEL[payment.method]}</td>
                            <td className={cn("whitespace-nowrap px-4 py-3 text-right text-[14px] font-extrabold tabular-nums", isRefund ? "text-violet-700" : "text-ink-950")}>
                              {isRefund ? "−" : "+"}
                              {formatMoney(payment.amount_minor, currency)}
                            </td>
                            <td className="px-2 py-3 text-ink-300">
                              <ChevronRight className="h-4 w-4" />
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
                {/* Mobile cards */}
                <ul className="divide-y divide-ink-950/[0.05] md:hidden">
                  {items.map((payment) => {
                    const info = appointmentMap.get(payment.appointment_id);
                    const isRefund = payment.kind === "REFUND";
                    return (
                      <li key={payment.id}>
                        <button
                          type="button"
                          onClick={() => openAppointment(payment.appointment_id)}
                          className="flex w-full items-center gap-3 px-4 py-3 text-left transition active:bg-ink-50"
                        >
                          <span className={cn("flex h-9 w-9 shrink-0 items-center justify-center rounded-xl", isRefund ? "bg-violet-50 text-violet-600" : "bg-brand-50 text-brand-700")}>
                            {isRefund ? <RotateCcw className="h-4 w-4" /> : <ArrowDownLeft className="h-4 w-4" />}
                          </span>
                          <span className="min-w-0 flex-1">
                            <span className="block truncate text-[13px] font-bold text-ink-900">
                              {info ? info.customerName : isRefund ? "Возврат" : "Поступление"}
                            </span>
                            <span className="block truncate text-[11.5px] text-ink-400">
                              {formatDateTime(payment.paid_at, timeZone)} · {PAYMENT_METHOD_LABEL[payment.method]}
                            </span>
                          </span>
                          <span className={cn("shrink-0 text-[14px] font-extrabold tabular-nums", isRefund ? "text-violet-700" : "text-ink-950")}>
                            {isRefund ? "−" : "+"}
                            {formatMoney(payment.amount_minor, currency)}
                          </span>
                        </button>
                      </li>
                    );
                  })}
                </ul>
                <Pagination page={page} pageSize={PAGE_SIZE} total={total} onChange={(next) => setParam("page", next)} className="border-t border-ink-950/[0.06]" />
              </>
            )}
          </div>
        </div>

        {/* Method breakdown */}
        <aside className="space-y-4">
          <section className="surface p-4 sm:p-5">
            <h2 className="text-[15px] font-extrabold tracking-tight text-ink-950">Структура поступлений</h2>
            <p className="mt-0.5 text-[12.5px] text-ink-500">По способам оплаты за выбранный период</p>
            {summaryQuery.isLoading ? (
              <div className="mt-4 space-y-3">
                {Array.from({ length: 3 }).map((_, index) => (
                  <Skeleton key={index} className="h-10 w-full" />
                ))}
              </div>
            ) : methodBreakdown.length === 0 ? (
              <p className="mt-4 rounded-xl bg-ink-50/70 px-3.5 py-3 text-[12.5px] text-ink-500">Поступлений за период нет.</p>
            ) : (
              <ul className="mt-4 space-y-3.5">
                {methodBreakdown.map((item) => {
                  const share = summary.received > 0 ? Math.round((item.value / summary.received) * 100) : 0;
                  return (
                    <li key={item.method}>
                      <div className="flex items-center justify-between gap-2 text-[12.5px]">
                        <span className="font-semibold text-ink-700">{PAYMENT_METHOD_LABEL[item.method]}</span>
                        <span className="font-extrabold text-ink-900">{formatMoney(item.value, currency)}</span>
                      </div>
                      <div className="mt-1.5 flex items-center gap-2">
                        <div className="h-2 flex-1 overflow-hidden rounded-full bg-ink-100">
                          <div className={cn("h-full rounded-full", METHOD_BAR[item.method])} style={{ width: `${Math.max(4, Math.round((item.value / maxMethodValue) * 100))}%` }} />
                        </div>
                        <span className="w-9 text-right text-[11.5px] font-bold tabular-nums text-ink-500">{share}%</span>
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>

          <section className="rounded-2xl border border-brand-200/70 bg-brand-50/50 p-4">
            <div className="flex items-start gap-3">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-white text-brand-700">
                <RotateCcw className="h-4 w-4" />
              </span>
              <div>
                <p className="text-[13px] font-extrabold text-brand-900">Возвраты — в карточке записи</p>
                <p className="mt-1 text-[12px] leading-relaxed text-brand-900/70">
                  Откройте нужный платёж в журнале и нажмите «Возврат» рядом с поступлением. Вернуть можно только оплаченную сумму, а запись сохранит историю событий.
                </p>
              </div>
            </div>
          </section>
        </aside>
      </div>
    </div>
  );
}

function SummaryCard({
  label,
  value,
  hint,
  tone,
  loading,
  icon,
}: {
  label: string;
  value: string;
  hint: string;
  tone: "brand" | "violet" | "ink" | "sky";
  loading: boolean;
  icon: React.ReactNode;
}) {
  const toneStyle = {
    brand: "bg-brand-50 text-brand-700",
    violet: "bg-violet-50 text-violet-700",
    ink: "bg-ink-100 text-ink-700",
    sky: "bg-sky-50 text-sky-700",
  }[tone];
  return (
    <div className="surface p-4 sm:p-5">
      <div className="flex items-start justify-between gap-2">
        <p className="text-[12px] font-bold uppercase tracking-[0.06em] text-ink-400">{label}</p>
        <span className={cn("flex h-9 w-9 shrink-0 items-center justify-center rounded-xl", toneStyle)}>{icon}</span>
      </div>
      {loading ? (
        <Skeleton className="mt-3 h-8 w-28" />
      ) : (
        <p className="mt-2.5 truncate text-[22px] font-extrabold leading-tight tracking-tight text-ink-950 sm:text-[25px]">{value}</p>
      )}
      <p className="mt-1.5 text-[12px] leading-snug text-ink-500">{hint}</p>
    </div>
  );
}

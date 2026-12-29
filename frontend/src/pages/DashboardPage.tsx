import { useMemo } from "react";
import { useQueries, useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  ArrowRight,
  CalendarCheck2,
  CalendarPlus,
  ChartColumnBig,
  Clock3,
  Plus,
  UserCheck,
  Wallet,
} from "lucide-react";
import { appointmentsApi, employeesApi, paymentsApi } from "@/api";
import { fetchAllPages } from "@/api/pagination";
import { Button } from "@/components/ui/Button";
import { AppointmentStatusBadge, Avatar, EmptyState, PaymentStatusBadge, SectionHeader, Skeleton } from "@/components/ui/Misc";
import { useEmployeesDirectory } from "@/hooks/useCommon";
import {
  addDaysKey,
  dateKeyOf,
  formatDateKeyShort,
  formatDateLong,
  timeLabelOf,
  todayKey,
  weekdayShort,
} from "@/lib/datetime";
import { APPOINTMENT_STATUS_LABEL, PAYMENT_METHOD_LABEL } from "@/lib/labels";
import { shortNameOf } from "@/lib/people";
import { intervalsForDate } from "@/lib/schedule";
import { cn, formatMoney, plural, pluralize } from "@/lib/utils";
import { useAuthStore } from "@/store/auth";
import { useUiStore } from "@/store/ui";
import type { Appointment, PaymentMethod } from "@/types/api";

const METHOD_COLORS: Record<PaymentMethod, string> = {
  CARD: "bg-brand-600",
  CASH: "bg-brand-300",
  TRANSFER: "bg-sky-500",
  OTHER: "bg-ink-300",
};

const METHOD_PIE_COLORS: Record<PaymentMethod, string> = {
  CARD: "#0f8460",
  CASH: "#79d8b3",
  TRANSFER: "#2563eb",
  OTHER: "#a8c0b9",
};

const METHOD_ORDER: PaymentMethod[] = ["CARD", "CASH", "TRANSFER", "OTHER"];

export function DashboardPage() {
  const session = useAuthStore((state) => state.session);
  const openNewAppointment = useUiStore((state) => state.openNewAppointment);
  const openAppointment = useUiStore((state) => state.openAppointment);
  const timeZone = session?.tenant.timezone ?? "Europe/Moscow";
  const currency = session?.tenant.currency ?? "RUB";
  const isAdmin = session?.membership.role === "ADMIN";
  const today = todayKey(timeZone);
  const firstName = session?.user.full_name.split(" ")[0] ?? session?.user.full_name ?? "";

  const todayAppointmentsQuery = useQuery({
    queryKey: ["dashboard", "today-appointments", today],
    queryFn: () =>
      fetchAllPages<Appointment>((page, pageSize) =>
        appointmentsApi.list({ date_from: today, date_to: today, page, page_size: pageSize, sort: "starts_at" }),
      ),
  });

  const upcomingQuery = useQuery({
    queryKey: ["dashboard", "upcoming", today],
    queryFn: () =>
      fetchAllPages<Appointment>((page, pageSize) =>
        appointmentsApi.list({
          date_from: today,
          date_to: addDaysKey(today, 7),
          page,
          page_size: pageSize,
          sort: "starts_at",
        }),
      ),
  });

  const todayPaymentsQuery = useQuery({
    queryKey: ["dashboard", "payments-today", today],
    queryFn: () =>
      fetchAllPages((page, pageSize) => paymentsApi.list({ date_from: today, date_to: today, page, page_size: pageSize })),
  });

  const chartPaymentsQuery = useQuery({
    queryKey: ["dashboard", "payments-14", today],
    queryFn: () =>
      fetchAllPages((page, pageSize) =>
        paymentsApi.list({ date_from: addDaysKey(today, -13), date_to: today, page, page_size: pageSize }),
      ),
  });

  const structurePaymentsQuery = useQuery({
    queryKey: ["dashboard", "payments-30", today],
    queryFn: () =>
      fetchAllPages((page, pageSize) =>
        paymentsApi.list({ date_from: addDaysKey(today, -29), date_to: today, page, page_size: pageSize }),
      ),
  });

  const { employees, isAdmin: directoryIsAdmin, selfEmployeeId } = useEmployeesDirectory();
  const loadEmployees = useMemo(() => {
    if (directoryIsAdmin) return employees;
    if (selfEmployeeId) return employees;
    return [];
  }, [directoryIsAdmin, employees, selfEmployeeId]);
  void isAdmin;

  const scheduleQueries = useQueries({
    queries: loadEmployees.map((employee) => ({
      queryKey: ["schedule", employee.id],
      queryFn: () => employeesApi.schedule(employee.id),
      staleTime: 60000,
    })),
  });

  const todayAppointments = todayAppointmentsQuery.data ?? [];
  const upcoming = upcomingQuery.data ?? [];
  const todayPayments = todayPaymentsQuery.data ?? [];

  const revenueToday = todayPayments.reduce(
    (sum, payment) => sum + (payment.kind === "RECEIVED" ? payment.amount_minor : -payment.amount_minor),
    0,
  );
  const receiptsToday = todayPayments.filter((payment) => payment.kind === "RECEIVED").length;
  const todayCompleted = todayAppointments.filter((item) => item.status === "COMPLETED").length;
  const todayCancelled = todayAppointments.filter((item) => item.status === "CANCELLED").length;
  const nowMs = Date.now();
  const nextAppointments = useMemo(
    () =>
      upcoming
        .filter((item) => (item.status === "BOOKED" || item.status === "CONFIRMED") && new Date(item.starts_at).getTime() >= nowMs - 15 * 60000)
        .sort((a, b) => a.starts_at.localeCompare(b.starts_at))
        .slice(0, 6),
    [upcoming, nowMs],
  );
  const pendingConfirm = upcoming.filter((item) => item.status === "BOOKED" && new Date(item.starts_at).getTime() >= nowMs).length;
  const balanceDueToday = todayAppointments
    .filter((item) => item.status !== "CANCELLED")
    .reduce((sum, item) => sum + item.payment_summary.balance_minor, 0);

  const chartData = useMemo(() => {
    const buckets = new Map<string, number>();
    for (let index = 0; index < 14; index += 1) buckets.set(addDaysKey(today, index - 13), 0);
    for (const payment of chartPaymentsQuery.data ?? []) {
      const key = dateKeyOf(payment.paid_at, timeZone);
      if (!buckets.has(key)) continue;
      const delta = payment.kind === "RECEIVED" ? payment.amount_minor : -payment.amount_minor;
      buckets.set(key, (buckets.get(key) ?? 0) + delta);
    }
    return [...buckets.entries()].map(([key, value]) => ({
      key,
      label: formatDateKeyShort(key),
      net_minor: value,
    }));
  }, [chartPaymentsQuery.data, timeZone, today]);

  const structureData = useMemo(() => {
    const totals = new Map<PaymentMethod, number>();
    for (const payment of structurePaymentsQuery.data ?? []) {
      if (payment.kind !== "RECEIVED") continue;
      totals.set(payment.method, (totals.get(payment.method) ?? 0) + payment.amount_minor);
    }
    const items = METHOD_ORDER.map((method) => ({ method, value: totals.get(method) ?? 0 })).filter((item) => item.value > 0);
    const total = items.reduce((sum, item) => sum + item.value, 0);
    return { items, total };
  }, [structurePaymentsQuery.data]);

  const loadRows = loadEmployees.map((employee, index) => {
    const schedule = scheduleQueries[index]?.data;
    const day = schedule ? intervalsForDate(schedule, today) : null;
    const own = todayAppointments.filter(
      (item) => item.employee_id === employee.id && item.status !== "CANCELLED" && item.status !== "NO_SHOW",
    );
    const busyMinutes = own.reduce((sum, item) => sum + item.duration_minutes, 0);
    const workMinutes = day?.workMinutes ?? 0;
    const percent = workMinutes > 0 ? Math.min(100, Math.round((busyMinutes / workMinutes) * 100)) : 0;
    const dayOff = Boolean(schedule) && day !== null && workMinutes === 0;
    return { employee, schedule, workMinutes, busyMinutes, percent, dayOff, count: own.length };
  });

  const kpis = [
    {
      label: "Выручка сегодня",
      value: formatMoney(revenueToday, currency),
      hint:
        receiptsToday > 0
          ? `${pluralize(receiptsToday, "поступление", "поступления", "поступлений")} за день`
          : "поступлений пока нет",
      icon: Wallet,
      iconStyle: "bg-brand-50 text-brand-700",
    },
    {
      label: "Записей сегодня",
      value: String(todayAppointments.length),
      hint: `завершено ${todayCompleted} · отменено ${todayCancelled}`,
      icon: CalendarCheck2,
      iconStyle: "bg-sky-50 text-sky-700",
    },
    {
      label: "Ждут подтверждения",
      value: String(pendingConfirm),
      hint: "на ближайшие 7 дней",
      icon: UserCheck,
      iconStyle: "bg-amber-50 text-amber-700",
    },
    {
      label: "К оплате сегодня",
      value: formatMoney(balanceDueToday, currency),
      hint: "остаток по записям на сегодня",
      icon: Clock3,
      iconStyle: "bg-violet-50 text-violet-700",
    },
  ];

  const loadingCore = todayAppointmentsQuery.isLoading || todayPaymentsQuery.isLoading;
  const todayLabel = formatDateLong(new Date(), timeZone);

  return (
    <div className="space-y-6">
      {/* Greeting */}
      <div className="flex flex-col gap-4 rounded-3xl bg-ink-950 p-5 text-white sm:p-7 lg:flex-row lg:items-center lg:justify-between">
        <div className="relative z-10">
          <p className="text-[12px] font-semibold uppercase tracking-[0.1em] text-white/45">{todayLabel}</p>
          <h1 className="mt-1.5 text-[24px] font-extrabold leading-tight tracking-tight sm:text-[30px]">
            Здравствуйте, {firstName}!
          </h1>
          <p className="mt-2 max-w-xl text-[13.5px] leading-relaxed text-white/60">
            {todayAppointmentsQuery.isLoading
              ? "Загружаем расписание на сегодня…"
              : todayAppointments.length === 0
                ? "На сегодня записей нет. Хорошее время, чтобы запланировать загрузку или связаться с клиентами."
                : `Сегодня ${pluralize(todayAppointments.length, "запись", "записи", "записей")}: ${todayCompleted} ${plural(todayCompleted, "завершена", "завершены", "завершено")}, ${todayAppointments.length - todayCompleted - todayCancelled} ${plural(todayAppointments.length - todayCompleted - todayCancelled, "активна", "активны", "активно")}.`}
          </p>
        </div>
        <div className="flex shrink-0 flex-wrap gap-2">
          <Button variant="secondary" icon={<Plus className="h-4 w-4" />} onClick={() => openNewAppointment()} className="md:hidden">
            Новая запись
          </Button>
          <Link
            to="/calendar"
            className="inline-flex h-10 items-center gap-2 rounded-xl border border-white/15 bg-white/[0.06] px-4 text-sm font-semibold text-white transition hover:bg-white/[0.12]"
          >
            Открыть расписание
            <ArrowRight className="h-4 w-4" />
          </Link>
        </div>
      </div>

      {/* KPI */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {kpis.map((kpi) => {
          const Icon = kpi.icon;
          return (
            <div key={kpi.label} className="surface p-4 sm:p-5">
              <div className="flex items-start justify-between gap-2">
                <p className="text-[12px] font-bold uppercase tracking-[0.06em] text-ink-400">{kpi.label}</p>
                <span className={cn("flex h-9 w-9 shrink-0 items-center justify-center rounded-xl", kpi.iconStyle)}>
                  <Icon className="h-[18px] w-[18px]" />
                </span>
              </div>
              {loadingCore ? (
                <Skeleton className="mt-3 h-8 w-24" />
              ) : (
                <p className="mt-2.5 truncate text-[22px] font-extrabold leading-tight tracking-tight text-ink-950 sm:text-[26px]">
                  {kpi.value}
                </p>
              )}
              <p className="mt-1.5 text-[12px] leading-snug text-ink-500">{kpi.hint}</p>
            </div>
          );
        })}
      </div>

      <div className="grid gap-5 xl:grid-cols-3">
        {/* Revenue chart */}
        <section className="surface p-4 sm:p-5 xl:col-span-2">
          <SectionHeader
            title="Выручка за 14 дней"
            description="Поступления минус возвраты по дням"
            action={
              <span className="inline-flex items-center gap-1.5 rounded-full bg-ink-50 px-2.5 py-1 text-[11.5px] font-semibold text-ink-500">
                <ChartColumnBig className="h-3.5 w-3.5" />
                {formatMoney(chartData.reduce((sum, item) => sum + item.net_minor, 0), currency)}
              </span>
            }
          />
          <div className="mt-4 h-[240px] sm:h-[270px]">
            {chartPaymentsQuery.isLoading ? (
              <div className="flex h-full items-end gap-2 px-2">
                {Array.from({ length: 14 }).map((_, index) => (
                  <Skeleton key={index} className="flex-1" style={{ height: `${30 + ((index * 37) % 60)}%` }} />
                ))}
              </div>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={chartData} margin={{ top: 8, right: 4, left: -14, bottom: 0 }} barCategoryGap="28%">
                  <CartesianGrid vertical={false} stroke="#e8eeec" strokeDasharray="4 4" />
                  <XAxis
                    dataKey="label"
                    tickLine={false}
                    axisLine={false}
                    tick={{ fontSize: 11, fill: "#779c92" }}
                    interval="preserveStartEnd"
                    minTickGap={14}
                  />
                  <YAxis
                    tickLine={false}
                    axisLine={false}
                    width={62}
                    tick={{ fontSize: 11, fill: "#779c92" }}
                    tickFormatter={(value) => formatMoney(Number(value), currency, true)}
                  />
                  <Tooltip
                    cursor={{ fill: "rgba(15, 132, 96, 0.06)" }}
                    contentStyle={{
                      borderRadius: 14,
                      border: "1px solid #e8eeec",
                      boxShadow: "0 18px 48px -12px rgba(15, 28, 26, 0.28)",
                      fontSize: 12,
                      fontFamily: "inherit",
                      padding: "8px 12px",
                    }}
                    formatter={(value) => [formatMoney(Number(value), currency), "Чистая выручка"]}
                    labelFormatter={(label) => `Дата: ${String(label)}`}
                  />
                  <Bar dataKey="net_minor" fill="#1ba476" radius={[6, 6, 0, 0]} maxBarSize={34} />
                </BarChart>
              </ResponsiveContainer>
            )}
          </div>
        </section>

        {/* Upcoming appointments */}
        <section className="surface flex flex-col">
          <div className="flex items-start justify-between gap-2 p-4 pb-3 sm:p-5 sm:pb-3">
            <div>
              <h2 className="text-[17px] font-extrabold tracking-tight text-ink-950">Ближайшие записи</h2>
              <p className="mt-0.5 text-[13px] text-ink-500">Следующие визиты на 7 дней</p>
            </div>
            <CalendarPlus className="h-5 w-5 text-ink-300" />
          </div>
          <div className="flex-1 px-2 pb-2 sm:px-3 sm:pb-3">
            {upcomingQuery.isLoading ? (
              <div className="space-y-2 px-2 py-1">
                {Array.from({ length: 4 }).map((_, index) => (
                  <Skeleton key={index} className="h-16 w-full" />
                ))}
              </div>
            ) : nextAppointments.length === 0 ? (
              <EmptyState
                compact
                icon={<CalendarPlus className="h-5 w-5" />}
                title="Ближайших записей нет"
                description="Создайте запись — она сразу появится в расписании и у специалиста."
                action={
                  <Button size="sm" variant="secondary" icon={<Plus className="h-3.5 w-3.5" />} onClick={() => openNewAppointment()}>
                    Новая запись
                  </Button>
                }
              />
            ) : (
              <ul className="space-y-1">
                {nextAppointments.map((appointment) => {
                  const dayKey = dateKeyOf(appointment.starts_at, timeZone);
                  const isToday = dayKey === today;
                  const isTomorrow = dayKey === addDaysKey(today, 1);
                  return (
                    <li key={appointment.id}>
                      <button
                        type="button"
                        onClick={() => openAppointment(appointment.id)}
                        className="flex w-full items-center gap-3 rounded-2xl px-2.5 py-2.5 text-left transition hover:bg-ink-50/80"
                      >
                        <div
                          className={cn(
                            "flex w-[54px] shrink-0 flex-col items-center rounded-xl px-1 py-1.5",
                            isToday ? "bg-brand-600 text-white" : "bg-ink-50 text-ink-800",
                          )}
                        >
                          <span className="text-[13px] font-extrabold leading-tight">{timeLabelOf(appointment.starts_at, timeZone)}</span>
                          <span className={cn("text-[10.5px] font-semibold leading-tight", isToday ? "text-white/75" : "text-ink-400")}>
                            {isToday ? "сегодня" : isTomorrow ? "завтра" : `${weekdayShort(dayKey)}, ${formatDateKeyShort(dayKey)}`}
                          </span>
                        </div>
                        <div className="min-w-0 flex-1">
                          <p className="truncate text-[13.5px] font-bold text-ink-950">{shortNameOf(appointment.customer)}</p>
                          <p className="truncate text-[12px] text-ink-500">{appointment.service_name}</p>
                          <p className="mt-0.5 truncate text-[11.5px] text-ink-400">
                            {shortNameOf(appointment.employee)} · {formatMoney(appointment.total_due_minor, appointment.currency)}
                          </p>
                        </div>
                        <div className="flex shrink-0 flex-col items-end gap-1">
                          <AppointmentStatusBadge status={appointment.status} />
                        </div>
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </section>
      </div>

      <div className="grid gap-5 xl:grid-cols-3">
        {/* Workload */}
        <section className="surface p-4 sm:p-5 xl:col-span-2">
          <SectionHeader title="Загрузка специалистов сегодня" description="Занятое время относительно рабочего графика на день" />
          <div className="mt-4 space-y-4">
            {loadEmployees.length === 0 ? (
              <p className="text-[13px] text-ink-500">Нет данных о специалистах.</p>
            ) : (
              loadRows.map((row) => {
                const scheduleLoading = !row.schedule;
                return (
                  <div key={row.employee.id} className="flex items-center gap-3 sm:gap-4">
                    <Avatar last={row.employee.last_name} first={row.employee.first_name} color={row.employee.color} />
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
                        <p className="truncate text-[13.5px] font-bold text-ink-900">{shortNameOf(row.employee)}</p>
                        <p className="text-[12px] font-semibold text-ink-500">
                          {scheduleLoading
                            ? "Загрузка…"
                            : row.dayOff
                              ? "Выходной"
                              : row.workMinutes === 0
                                ? "Нет графика на день"
                                : `${Math.round((row.busyMinutes / 60) * 10) / 10} ч из ${Math.round((row.workMinutes / 60) * 10) / 10} ч · ${row.count} ${plural(row.count, "запись", "записи", "записей")}`}
                        </p>
                      </div>
                      <div className="mt-1.5 h-2 overflow-hidden rounded-full bg-ink-100">
                        <div
                          className={cn(
                            "h-full rounded-full transition-all",
                            row.percent >= 85 ? "bg-amber-500" : row.percent >= 50 ? "bg-brand-500" : "bg-brand-300",
                          )}
                          style={{ width: `${row.dayOff ? 0 : row.percent}%` }}
                        />
                      </div>
                    </div>
                    <span className="w-11 shrink-0 text-right text-[13px] font-extrabold tabular-nums text-ink-800">
                      {scheduleLoading || row.dayOff || row.workMinutes === 0 ? "—" : `${row.percent}%`}
                    </span>
                  </div>
                );
              })
            )}
          </div>
        </section>

        {/* Payments structure */}
        <section className="surface p-4 sm:p-5">
          <SectionHeader title="Структура оплат" description="Поступления по способам за 30 дней" />
          {structurePaymentsQuery.isLoading ? (
            <div className="mt-4 flex items-center gap-4">
              <Skeleton className="h-36 w-36 rounded-full" />
              <div className="flex-1 space-y-2">
                <Skeleton className="h-4 w-full" />
                <Skeleton className="h-4 w-3/4" />
                <Skeleton className="h-4 w-2/3" />
              </div>
            </div>
          ) : structureData.total === 0 ? (
            <div className="mt-4">
              <EmptyState compact icon={<Wallet className="h-5 w-5" />} title="Оплат пока нет" description="Как только появятся поступления, здесь будет видна их структура по способам оплаты." />
            </div>
          ) : (
            <div className="mt-3 flex flex-col items-center gap-4 sm:flex-row xl:flex-col 2xl:flex-row">
              <div className="relative h-[160px] w-[160px] shrink-0">
                <ResponsiveContainer width="100%" height="100%">
                  <PieChart>
                    <Pie
                      data={structureData.items}
                      dataKey="value"
                      nameKey="method"
                      innerRadius={52}
                      outerRadius={78}
                      paddingAngle={3}
                      stroke="none"
                    >
                      {structureData.items.map((item) => (
                        <Cell key={item.method} fill={METHOD_PIE_COLORS[item.method]} />
                      ))}
                    </Pie>
                    <Tooltip
                      contentStyle={{
                        borderRadius: 14,
                        border: "1px solid #e8eeec",
                        fontSize: 12,
                        fontFamily: "inherit",
                      }}
                      formatter={(value, name) => [
                        formatMoney(Number(value), currency),
                        PAYMENT_METHOD_LABEL[name as PaymentMethod] ?? String(name),
                      ]}
                    />
                  </PieChart>
                </ResponsiveContainer>
                <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
                  <span className="text-[10.5px] font-bold uppercase tracking-[0.08em] text-ink-400">Всего</span>
                  <span className="text-[14px] font-extrabold text-ink-950">{formatMoney(structureData.total, currency, true)}</span>
                </div>
              </div>
              <ul className="w-full flex-1 space-y-2.5">
                {structureData.items.map((item) => {
                  const share = Math.round((item.value / structureData.total) * 100);
                  return (
                    <li key={item.method}>
                      <div className="flex items-center justify-between gap-2 text-[12.5px]">
                        <span className="flex items-center gap-2 font-semibold text-ink-700">
                          <span className={cn("h-2.5 w-2.5 rounded-full", METHOD_COLORS[item.method])} />
                          {PAYMENT_METHOD_LABEL[item.method]}
                        </span>
                        <span className="font-bold text-ink-900">{share}%</span>
                      </div>
                      <div className="mt-1 flex items-center justify-between gap-2">
                        <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-ink-100">
                          <div className={cn("h-full rounded-full", METHOD_COLORS[item.method])} style={{ width: `${share}%` }} />
                        </div>
                        <span className="w-[88px] text-right text-[12px] font-semibold tabular-nums text-ink-600">
                          {formatMoney(item.value, currency)}
                        </span>
                      </div>
                    </li>
                  );
                })}
              </ul>
            </div>
          )}
        </section>
      </div>

      {todayAppointmentsQuery.isError ? (
        <p className="text-[13px] text-rose-600">
          Не удалось загрузить записи на сегодня. Обновите страницу. {APPOINTMENT_STATUS_LABEL.BOOKED ? "" : ""}
        </p>
      ) : null}
      {todayPayments.length > 0 && todayAppointments.length > 0 ? (
        <div className="flex flex-wrap items-center gap-2 text-[12px] text-ink-400">
          <PaymentStatusBadge status="PAID" />
          <span>Оплата фиксируется в карточке записи, а возвраты доступны администратору.</span>
        </div>
      ) : null}
    </div>
  );
}

import { useMemo, useRef } from "react";
import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { AlertCircle, CalendarDays, ChevronLeft, ChevronRight, Plus } from "lucide-react";
import { appointmentsApi } from "@/api";
import { fetchAllPages } from "@/api/pagination";
import { Button, IconButton } from "@/components/ui/Button";
import { Avatar, EmptyState, Segmented, Spinner } from "@/components/ui/Misc";
import { Select } from "@/components/ui/Form";
import { useEmployeesDirectory } from "@/hooks/useCommon";
import {
  addDaysKey,
  addMonths,
  dateKeyOf,
  formatDateKey,
  formatDateLong,
  minutesOfDay,
  monthMatrix,
  monthName,
  parseDateKey,
  timeLabelOf,
  todayKey,
  weekdayShort,
  weekKeys,
  zonedToUtcIso,
} from "@/lib/datetime";
import { APPOINTMENT_STATUS_LABEL } from "@/lib/labels";
import { shortNameOf } from "@/lib/people";
import { cn, formatMoney, plural } from "@/lib/utils";
import { useAuthStore } from "@/store/auth";
import { useUiStore } from "@/store/ui";
import type { Appointment } from "@/types/api";

type View = "day" | "week" | "month";

const VIEW_OPTIONS: Array<{ value: View; label: string }> = [
  { value: "day", label: "День" },
  { value: "week", label: "Неделя" },
  { value: "month", label: "Месяц" },
];

const START_HOUR = 8;
const END_HOUR = 21;
const HOUR_HEIGHT = 64;
const TOTAL_HEIGHT = (END_HOUR - START_HOUR) * HOUR_HEIGHT;
const HOURS = Array.from({ length: END_HOUR - START_HOUR + 1 }, (_, index) => START_HOUR + index);

const BLOCK_STYLE: Record<Appointment["status"], string> = {
  BOOKED: "border-sky-300/80 bg-sky-50 text-sky-950 hover:bg-sky-100",
  CONFIRMED: "border-brand-300/80 bg-brand-50 text-brand-950 hover:bg-brand-100",
  COMPLETED: "border-ink-200 bg-ink-100 text-ink-800 hover:bg-ink-200/70",
  CANCELLED: "border-rose-200 bg-rose-50/80 text-rose-700 line-through decoration-rose-400 hover:bg-rose-100",
  NO_SHOW: "border-amber-300/80 bg-amber-50 text-amber-900 hover:bg-amber-100",
};
const BLOCK_ACCENT: Record<Appointment["status"], string> = {
  BOOKED: "bg-sky-500",
  CONFIRMED: "bg-brand-500",
  COMPLETED: "bg-ink-400",
  CANCELLED: "bg-rose-400",
  NO_SHOW: "bg-amber-500",
};

function useCalendarParams() {
  const [params, setParams] = useSearchParams();
  const timeZone = useAuthStore((state) => state.session?.tenant.timezone ?? "Europe/Moscow");
  const today = todayKey(timeZone);
  const rawView = params.get("view");
  const view: View = rawView === "week" || rawView === "month" ? rawView : "day";
  const dateParam = params.get("date");
  const date = dateParam && /^\d{4}-\d{2}-\d{2}$/.test(dateParam) ? dateParam : today;
  const employee = params.get("employee") ?? "all";

  const update = (next: { view?: View; date?: string; employee?: string }, replace = false) => {
    const merged = new URLSearchParams(params);
    if (next.view) merged.set("view", next.view);
    if (next.date) merged.set("date", next.date);
    if (next.employee) {
      if (next.employee === "all") merged.delete("employee");
      else merged.set("employee", next.employee);
    }
    setParams(merged, { replace });
  };

  return { view, date, employee, update, today, timeZone };
}

export function CalendarPage() {
  const { view, date, employee, update, today, timeZone } = useCalendarParams();
  const openNewAppointment = useUiStore((state) => state.openNewAppointment);
  const openAppointment = useUiStore((state) => state.openAppointment);
  const { employees, isLoading: employeesLoading, isAdmin } = useEmployeesDirectory();

  const selectedEmployee = employee !== "all" && employees.some((item) => item.id === employee) ? employee : "all";
  const visibleEmployees = useMemo(
    () => (selectedEmployee === "all" ? employees : employees.filter((item) => item.id === selectedEmployee)),
    [employees, selectedEmployee],
  );

  const range = useMemo(() => {
    if (view === "day") return { from: date, to: date };
    if (view === "week") {
      const keys = weekKeys(date);
      return { from: keys[0], to: keys[6] };
    }
    const matrix = monthMatrix(parseDateKey(date).year, parseDateKey(date).month);
    return { from: matrix[0], to: matrix[matrix.length - 1] };
  }, [view, date]);

  const appointmentsQuery = useQuery({
    queryKey: ["appointments", "calendar", view, range.from, range.to, selectedEmployee],
    queryFn: () =>
      fetchAllPages<Appointment>((page, pageSize) =>
        appointmentsApi.list({
          date_from: range.from,
          date_to: range.to,
          employee_id: selectedEmployee === "all" ? undefined : selectedEmployee,
          page,
          page_size: pageSize,
          sort: "starts_at",
        }),
      ),
    staleTime: 10000,
  });

  const appointments = appointmentsQuery.data ?? [];

  const byDate = useMemo(() => {
    const map = new Map<string, Appointment[]>();
    for (const appointment of appointments) {
      const key = dateKeyOf(appointment.starts_at, timeZone);
      const list = map.get(key);
      if (list) list.push(appointment);
      else map.set(key, [appointment]);
    }
    for (const list of map.values()) list.sort((a, b) => a.starts_at.localeCompare(b.starts_at));
    return map;
  }, [appointments, timeZone]);

  const step = (delta: number) => {
    if (view === "day") update({ date: addDaysKey(date, delta) });
    else if (view === "week") update({ date: addDaysKey(date, delta * 7) });
    else {
      const p = parseDateKey(date);
      const next = addMonths(p.year, p.month, delta);
      update({ date: `${next.year}-${String(next.month).padStart(2, "0")}-01` });
    }
  };

  const periodLabel = useMemo(() => {
    if (view === "day") return formatDateLong(new Date(zonedToUtcIso(date, "12:00", timeZone)), timeZone);
    if (view === "week") {
      const keys = weekKeys(date);
      const a = parseDateKey(keys[0]);
      const b = parseDateKey(keys[6]);
      if (a.month === b.month) return `${a.day}–${b.day} ${monthName(a.month, "genitive")} ${a.year}`;
      return `${a.day} ${monthName(a.month, "genitive")} — ${b.day} ${monthName(b.month, "genitive")} ${b.year}`;
    }
    const p = parseDateKey(date);
    return `${monthName(p.month)} ${p.year}`;
  }, [view, date, timeZone]);

  if (employeesLoading) {
    return (
      <div className="flex min-h-[320px] items-center justify-center">
        <Spinner className="h-6 w-6" />
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {/* Toolbar */}
      <div className="surface flex flex-col gap-3 p-3.5 sm:p-4 xl:flex-row xl:items-center xl:justify-between">
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1">
            <IconButton label="Предыдущий период" variant="outline" size="icon-sm" onClick={() => step(-1)}>
              <ChevronLeft className="h-4 w-4" />
            </IconButton>
            <IconButton label="Следующий период" variant="outline" size="icon-sm" onClick={() => step(1)}>
              <ChevronRight className="h-4 w-4" />
            </IconButton>
          </div>
          <Button variant="outline" size="sm" onClick={() => update({ date: today })}>
            Сегодня
          </Button>
          <h2 className="ml-1 text-[16px] font-extrabold capitalize tracking-tight text-ink-950 sm:text-[18px]">{periodLabel}</h2>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Segmented value={view} onChange={(next) => update({ view: next })} options={VIEW_OPTIONS} />
          {isAdmin && employees.length > 0 ? (
            <Select
              value={selectedEmployee}
              onChange={(event) => update({ employee: event.target.value })}
              options={[
                { value: "all", label: "Все специалисты" },
                ...employees.map((item) => ({ value: item.id, label: shortNameOf(item) })),
              ]}
              className="h-10 min-w-[180px] rounded-xl"
              wrapperClassName="min-w-[170px]"
            />
          ) : null}
          <Button
            variant="secondary"
            size="md"
            icon={<Plus className="h-4 w-4" />}
            onClick={() =>
              openNewAppointment({
                dateKey: date,
                employeeId: selectedEmployee !== "all" ? selectedEmployee : visibleEmployees.length === 1 ? visibleEmployees[0].id : undefined,
              })
            }
          >
            Новая запись
          </Button>
        </div>
      </div>

      {appointmentsQuery.isError ? (
        <div className="surface flex items-center gap-3 p-4 text-[13px] text-rose-700">
          <AlertCircle className="h-5 w-5 shrink-0" />
          <span>Не удалось загрузить расписание. Проверьте соединение и обновите страницу.</span>
          <Button variant="outline" size="sm" className="ml-auto" onClick={() => void appointmentsQuery.refetch()}>
            Повторить
          </Button>
        </div>
      ) : null}

      {view === "month" ? (
        <MonthView
          date={date}
          today={today}
          byDate={byDate}
          loading={appointmentsQuery.isLoading}
          onOpen={openAppointment}
          onCreate={(dateKey) =>
            openNewAppointment({
              dateKey,
              employeeId: selectedEmployee !== "all" ? selectedEmployee : undefined,
            })
          }
          onPickDay={(key) => update({ view: "day", date: key })}
        />
      ) : view === "week" ? (
        <WeekView
          date={date}
          today={today}
          timeZone={timeZone}
          byDate={byDate}
          loading={appointmentsQuery.isLoading}
          onOpen={openAppointment}
          onCreate={(dateKey, time) =>
            openNewAppointment({
              dateKey,
              startsAt: zonedToUtcIso(dateKey, time, timeZone),
              employeeId: selectedEmployee !== "all" ? selectedEmployee : undefined,
            })
          }
        />
      ) : (
        <DayView
          date={date}
          today={today}
          timeZone={timeZone}
          employees={visibleEmployees}
          appointments={byDate.get(date) ?? []}
          loading={appointmentsQuery.isLoading}
          onOpen={openAppointment}
          onCreate={(employeeId, time) =>
            openNewAppointment({
              dateKey: date,
              employeeId,
              startsAt: zonedToUtcIso(date, time, timeZone),
            })
          }
        />
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Day view
// ---------------------------------------------------------------------------

function DayView({
  date,
  today,
  timeZone,
  employees,
  appointments,
  loading,
  onOpen,
  onCreate,
}: {
  date: string;
  today: string;
  timeZone: string;
  employees: { id: string; last_name: string; first_name: string; middle_name: string | null; color: string }[];
  appointments: Appointment[];
  loading: boolean;
  onOpen: (id: string) => void;
  onCreate: (employeeId: string, time: string) => void;
}) {
  const gridRef = useRef<HTMLDivElement>(null);

  if (employees.length === 0) {
    return (
      <div className="surface">
        <EmptyState
          icon={<CalendarDays className="h-5 w-5" />}
          title="Нет специалистов для отображения"
          description="Добавьте специалиста в разделе «Специалисты» или выберите другого в фильтре."
        />
      </div>
    );
  }

  const handleSlotClick = (event: React.MouseEvent<HTMLDivElement>, employeeId: string) => {
    const rect = event.currentTarget.getBoundingClientRect();
    const y = event.clientY - rect.top;
    const rawMinutes = START_HOUR * 60 + (y / HOUR_HEIGHT) * 60;
    const snapped = Math.floor(rawMinutes / 15) * 15;
    const clamped = Math.max(START_HOUR * 60, Math.min((END_HOUR - 1) * 60, snapped));
    const hh = String(Math.floor(clamped / 60)).padStart(2, "0");
    const mm = String(clamped % 60).padStart(2, "0");
    onCreate(employeeId, `${hh}:${mm}`);
  };

  const nowMinutes = minutesOfDay(new Date(), timeZone);
  const showNow = date === today && nowMinutes >= START_HOUR * 60 && nowMinutes <= END_HOUR * 60;

  return (
    <div className="surface overflow-hidden">
      {loading ? (
        <div className="flex items-center justify-center py-24">
          <Spinner className="h-6 w-6" />
        </div>
      ) : (
        <div className="overflow-x-auto scrollbar-thin">
          <div style={{ minWidth: employees.length > 2 ? `${72 + employees.length * 190}px` : undefined }}>
            {/* Header */}
            <div
              className="sticky top-0 z-10 grid border-b border-ink-950/[0.07] bg-white/95 backdrop-blur"
              style={{ gridTemplateColumns: `64px repeat(${employees.length}, minmax(0, 1fr))` }}
            >
              <div className="border-r border-ink-950/[0.06] px-2 py-3 text-center text-[10.5px] font-bold uppercase tracking-[0.08em] text-ink-400">
                Время
              </div>
              {employees.map((employee) => {
                const count = appointments.filter((item) => item.employee_id === employee.id && item.status !== "CANCELLED").length;
                return (
                  <div key={employee.id} className="flex items-center gap-2.5 border-r border-ink-950/[0.06] px-3 py-2.5 last:border-r-0">
                    <Avatar last={employee.last_name} first={employee.first_name} color={employee.color} size="sm" />
                    <div className="min-w-0">
                      <p className="truncate text-[13px] font-bold text-ink-900">{shortNameOf(employee)}</p>
                      <p className="text-[11px] text-ink-400">{plural(count, "запись", "записи", "записей")}</p>
                    </div>
                  </div>
                );
              })}
            </div>

            {/* Grid */}
            <div
              ref={gridRef}
              className="relative grid"
              style={{ gridTemplateColumns: `64px repeat(${employees.length}, minmax(0, 1fr))`, height: TOTAL_HEIGHT }}
            >
              {/* Time gutter */}
              <div className="relative border-r border-ink-950/[0.06] bg-ink-50/40">
                {HOURS.slice(0, -1).map((hour) => (
                  <div
                    key={hour}
                    className="absolute right-2 -translate-y-1/2 text-[11px] font-semibold tabular-nums text-ink-400"
                    style={{ top: (hour - START_HOUR) * HOUR_HEIGHT }}
                  >
                    {String(hour).padStart(2, "0")}:00
                  </div>
                ))}
              </div>

              {/* Employee columns */}
              {employees.map((employee) => {
                const own = appointments.filter((item) => item.employee_id === employee.id);
                const laidOut = layoutDayAppointments(own, timeZone);
                return (
                  <div
                    key={employee.id}
                    className="group relative border-r border-ink-950/[0.06] last:border-r-0"
                    onClick={(event) => {
                      if ((event.target as HTMLElement).closest("[data-appointment]")) return;
                      handleSlotClick(event, employee.id);
                    }}
                    title="Нажмите на свободное время, чтобы создать запись"
                  >
                    {HOURS.map((hour) => (
                      <div
                        key={hour}
                        className="pointer-events-none absolute inset-x-0 border-t border-ink-950/[0.045]"
                        style={{ top: (hour - START_HOUR) * HOUR_HEIGHT }}
                      />
                    ))}
                    {HOURS.slice(0, -1).map((hour) => (
                      <div
                        key={`half-${hour}`}
                        className="pointer-events-none absolute inset-x-0 border-t border-dashed border-ink-950/[0.035]"
                        style={{ top: (hour - START_HOUR) * HOUR_HEIGHT + HOUR_HEIGHT / 2 }}
                      />
                    ))}

                    {showNow ? (
                      <div
                        className="pointer-events-none absolute inset-x-0 z-10 flex items-center"
                        style={{ top: ((nowMinutes - START_HOUR * 60) / 60) * HOUR_HEIGHT }}
                      >
                        <span className="-ml-[5px] h-2.5 w-2.5 rounded-full bg-rose-500" />
                        <span className="h-px flex-1 bg-rose-500" />
                      </div>
                    ) : null}

                    {laidOut.map(({ appointment, top, height, left, width }) => (
                      <AppointmentBlock
                        key={appointment.id}
                        appointment={appointment}
                        top={top}
                        height={height}
                        left={left}
                        width={width}
                        timeZone={timeZone}
                        onOpen={onOpen}
                      />
                    ))}
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function layoutDayAppointments(appointments: Appointment[], timeZone: string) {
  const items = appointments
    .map((appointment) => {
      const startMin = minutesOfDay(appointment.starts_at, timeZone);
      const endMin = minutesOfDay(appointment.ends_at, timeZone);
      return { appointment, startMin, endMin, top: ((startMin - START_HOUR * 60) / 60) * HOUR_HEIGHT, height: Math.max(((endMin - startMin) / 60) * HOUR_HEIGHT, 24), left: 0, width: 1 };
    })
    .filter((item) => item.endMin > START_HOUR * 60 && item.startMin < END_HOUR * 60);

  // Assign lanes to overlapping appointments.
  const sorted = [...items].sort((a, b) => a.startMin - b.startMin || b.endMin - a.endMin);
  const lanes: number[] = [];
  for (const item of sorted) {
    let lane = 0;
    while (lane < lanes.length && lanes[lane] > item.startMin) lane += 1;
    lanes[lane] = item.endMin;
    (item as { lane?: number }).lane = lane;
  }
  const clusters: typeof sorted[] = [];
  let current: typeof sorted = [];
  let clusterEnd = -Infinity;
  for (const item of sorted) {
    if (current.length === 0 || item.startMin < clusterEnd) {
      current.push(item);
      clusterEnd = Math.max(clusterEnd, item.endMin);
    } else {
      clusters.push(current);
      current = [item];
      clusterEnd = item.endMin;
    }
  }
  if (current.length) clusters.push(current);

  for (const cluster of clusters) {
    const laneCount = Math.max(...cluster.map((item) => ((item as { lane?: number }).lane ?? 0) + 1));
    for (const item of cluster) {
      const lane = (item as { lane?: number }).lane ?? 0;
      item.left = lane / laneCount;
      item.width = 1 / laneCount;
    }
  }
  return sorted.map(({ appointment, top, height, left, width }) => ({ appointment, top, height, left, width }));
}

function AppointmentBlock({
  appointment,
  top,
  height,
  left,
  width,
  timeZone,
  onOpen,
}: {
  appointment: Appointment;
  top: number;
  height: number;
  left: number;
  width: number;
  timeZone: string;
  onOpen: (id: string) => void;
}) {
  const compact = height < 46;
  return (
    <button
      type="button"
      data-appointment
      onClick={(event) => {
        event.stopPropagation();
        onOpen(appointment.id);
      }}
      className={cn(
        "absolute z-[5] overflow-hidden rounded-xl border px-2 py-1 text-left shadow-sm transition",
        BLOCK_STYLE[appointment.status],
      )}
      style={{
        top: top + 1,
        height: Math.max(height - 2, 22),
        left: `calc(${left * 100}% + 3px)`,
        width: `calc(${width * 100}% - 6px)`,
      }}
      title={`${timeLabelOf(appointment.starts_at, timeZone)}–${timeLabelOf(appointment.ends_at, timeZone)} · ${shortNameOf(appointment.customer)} · ${appointment.service_name}`}
    >
      <span className={cn("absolute inset-y-0 left-0 w-1", BLOCK_ACCENT[appointment.status])} />
      <span className="block pl-1.5">
        <span className="flex items-baseline gap-1.5">
          <span className="text-[11.5px] font-extrabold tabular-nums leading-tight">
            {timeLabelOf(appointment.starts_at, timeZone)}
          </span>
          {!compact ? (
            <span className="truncate text-[11px] font-semibold opacity-60">{timeLabelOf(appointment.ends_at, timeZone)}</span>
          ) : null}
        </span>
        <span className={cn("block truncate text-[12.5px] font-bold leading-tight", compact && "text-[11.5px]")}>
          {shortNameOf(appointment.customer)}
        </span>
        {!compact ? (
          <span className="mt-0.5 block truncate text-[11px] font-medium opacity-70">{appointment.service_name}</span>
        ) : null}
        {height >= 86 ? (
          <span className="mt-1 flex items-center gap-1.5 text-[10.5px] font-bold opacity-60">
            <span>{formatMoney(appointment.total_due_minor, appointment.currency)}</span>
            <span>·</span>
            <span className="truncate">{APPOINTMENT_STATUS_LABEL[appointment.status]}</span>
          </span>
        ) : null}
      </span>
    </button>
  );
}

// ---------------------------------------------------------------------------
// Week view
// ---------------------------------------------------------------------------

function WeekView({
  date,
  today,
  timeZone,
  byDate,
  loading,
  onOpen,
  onCreate,
}: {
  date: string;
  today: string;
  timeZone: string;
  byDate: Map<string, Appointment[]>;
  loading: boolean;
  onOpen: (id: string) => void;
  onCreate: (dateKey: string, time: string) => void;
}) {
  const keys = weekKeys(date);
  const nowMinutes = minutesOfDay(new Date(), timeZone);

  const handleSlotClick = (event: React.MouseEvent<HTMLDivElement>, dateKey: string) => {
    if ((event.target as HTMLElement).closest("[data-appointment]")) return;
    const rect = event.currentTarget.getBoundingClientRect();
    const y = event.clientY - rect.top;
    const rawMinutes = START_HOUR * 60 + (y / HOUR_HEIGHT) * 60;
    const snapped = Math.floor(rawMinutes / 15) * 15;
    const clamped = Math.max(START_HOUR * 60, Math.min((END_HOUR - 1) * 60, snapped));
    onCreate(dateKey, `${String(Math.floor(clamped / 60)).padStart(2, "0")}:${String(clamped % 60).padStart(2, "0")}`);
  };

  if (loading) {
    return (
      <div className="surface flex items-center justify-center py-24">
        <Spinner className="h-6 w-6" />
      </div>
    );
  }

  return (
    <div className="surface overflow-hidden">
      <div className="overflow-x-auto scrollbar-thin">
        <div className="min-w-[860px]">
          <div
            className="sticky top-0 z-10 grid border-b border-ink-950/[0.07] bg-white/95 backdrop-blur"
            style={{ gridTemplateColumns: "64px repeat(7, minmax(0, 1fr))" }}
          >
            <div className="border-r border-ink-950/[0.06]" />
            {keys.map((key) => {
              const isToday = key === today;
              const count = (byDate.get(key) ?? []).filter((item) => item.status !== "CANCELLED").length;
              return (
                <div
                  key={key}
                  className={cn("border-r border-ink-950/[0.06] px-2 py-2.5 text-center last:border-r-0", isToday && "bg-brand-50/50")}
                >
                  <p className={cn("text-[11px] font-bold uppercase tracking-[0.08em]", isToday ? "text-brand-700" : "text-ink-400")}>
                    {weekdayShort(key)}
                  </p>
                  <p className="mt-0.5 flex items-center justify-center gap-1.5">
                    <span
                      className={cn(
                        "inline-flex h-7 min-w-7 items-center justify-center rounded-full px-1.5 text-[14px] font-extrabold tabular-nums",
                        isToday ? "bg-brand-600 text-white" : "text-ink-900",
                      )}
                    >
                      {parseDateKey(key).day}
                    </span>
                    {count > 0 ? <span className="text-[11px] font-semibold text-ink-400">{count}</span> : null}
                  </p>
                </div>
              );
            })}
          </div>

          <div className="relative grid" style={{ gridTemplateColumns: "64px repeat(7, minmax(0, 1fr))", height: TOTAL_HEIGHT }}>
            <div className="relative border-r border-ink-950/[0.06] bg-ink-50/40">
              {HOURS.slice(0, -1).map((hour) => (
                <div
                  key={hour}
                  className="absolute right-2 -translate-y-1/2 text-[11px] font-semibold tabular-nums text-ink-400"
                  style={{ top: (hour - START_HOUR) * HOUR_HEIGHT }}
                >
                  {String(hour).padStart(2, "0")}:00
                </div>
              ))}
            </div>

            {keys.map((key) => {
              const laidOut = layoutDayAppointments(byDate.get(key) ?? [], timeZone);
              const isToday = key === today;
              const showNow = isToday && nowMinutes >= START_HOUR * 60 && nowMinutes <= END_HOUR * 60;
              return (
                <div
                  key={key}
                  className={cn("relative cursor-cell border-r border-ink-950/[0.06] last:border-r-0", isToday && "bg-brand-50/20")}
                  onClick={(event) => handleSlotClick(event, key)}
                  title="Нажмите на свободное время, чтобы создать запись"
                >
                  {HOURS.map((hour) => (
                    <div
                      key={hour}
                      className="pointer-events-none absolute inset-x-0 border-t border-ink-950/[0.045]"
                      style={{ top: (hour - START_HOUR) * HOUR_HEIGHT }}
                    />
                  ))}
                  {HOURS.slice(0, -1).map((hour) => (
                    <div
                      key={`half-${hour}`}
                      className="pointer-events-none absolute inset-x-0 border-t border-dashed border-ink-950/[0.035]"
                      style={{ top: (hour - START_HOUR) * HOUR_HEIGHT + HOUR_HEIGHT / 2 }}
                    />
                  ))}
                  {showNow ? (
                    <div
                      className="pointer-events-none absolute inset-x-0 z-10 flex items-center"
                      style={{ top: ((nowMinutes - START_HOUR * 60) / 60) * HOUR_HEIGHT }}
                    >
                      <span className="-ml-[5px] h-2.5 w-2.5 rounded-full bg-rose-500" />
                      <span className="h-px flex-1 bg-rose-500" />
                    </div>
                  ) : null}
                  {laidOut.map(({ appointment, top, height, left, width }) => (
                    <AppointmentBlock
                      key={appointment.id}
                      appointment={appointment}
                      top={top}
                      height={height}
                      left={left}
                      width={width}
                      timeZone={timeZone}
                      onOpen={onOpen}
                    />
                  ))}
                  {laidOut.length === 0 && !isToday ? (
                    <span className="pointer-events-none absolute inset-x-0 top-1/2 -translate-y-1/2 text-center text-[11px] font-medium text-ink-300">
                      свободно
                    </span>
                  ) : null}
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Month view
// ---------------------------------------------------------------------------

function MonthView({
  date,
  today,
  byDate,
  loading,
  onOpen,
  onCreate,
  onPickDay,
}: {
  date: string;
  today: string;
  byDate: Map<string, Appointment[]>;
  loading: boolean;
  onOpen: (id: string) => void;
  onCreate: (dateKey: string) => void;
  onPickDay: (dateKey: string) => void;
}) {
  const p = parseDateKey(date);
  const matrix = monthMatrix(p.year, p.month);
  const weekdays = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"];

  return (
    <div className="surface overflow-hidden">
      <div className="grid grid-cols-7 border-b border-ink-950/[0.07] bg-ink-50/60">
        {weekdays.map((name) => (
          <div key={name} className="px-2 py-2.5 text-center text-[11px] font-bold uppercase tracking-[0.08em] text-ink-400">
            {name}
          </div>
        ))}
      </div>
      {loading ? (
        <div className="flex items-center justify-center py-24">
          <Spinner className="h-6 w-6" />
        </div>
      ) : (
        <div className="grid grid-cols-7">
          {matrix.map((key) => {
            const day = parseDateKey(key);
            const inMonth = day.month === p.month;
            const isToday = key === today;
            const items = byDate.get(key) ?? [];
            const active = items.filter((item) => item.status !== "CANCELLED");
            const visible = items.slice(0, 3);
            const hidden = items.length - visible.length;
            return (
              <div
                key={key}
                className={cn(
                  "group relative min-h-[104px] border-b border-r border-ink-950/[0.06] p-1.5 transition sm:min-h-[128px] sm:p-2",
                  !inMonth && "bg-ink-50/40",
                  isToday && "bg-brand-50/40",
                )}
              >
                <div className="flex items-center justify-between gap-1">
                  <button
                    type="button"
                    onClick={() => onPickDay(key)}
                    className={cn(
                      "inline-flex h-7 min-w-7 items-center justify-center rounded-full px-1.5 text-[12.5px] font-extrabold tabular-nums transition hover:bg-ink-100",
                      isToday ? "bg-brand-600 text-white hover:bg-brand-700" : inMonth ? "text-ink-800" : "text-ink-300",
                    )}
                    title="Открыть день"
                  >
                    {day.day}
                  </button>
                  <button
                    type="button"
                    onClick={() => onCreate(key)}
                    aria-label={`Создать запись на ${formatDateKey(key)}`}
                    className="flex h-6 w-6 items-center justify-center rounded-lg text-ink-400 opacity-0 transition hover:bg-brand-50 hover:text-brand-700 focus:opacity-100 group-hover:opacity-100"
                  >
                    <Plus className="h-3.5 w-3.5" />
                  </button>
                </div>
                <div className="mt-1 space-y-1">
                  {visible.map((appointment) => (
                    <button
                      key={appointment.id}
                      type="button"
                      onClick={() => onOpen(appointment.id)}
                      className={cn(
                        "flex w-full items-center gap-1.5 truncate rounded-lg border px-1.5 py-1 text-left text-[11px] font-semibold leading-tight transition",
                        BLOCK_STYLE[appointment.status],
                      )}
                    >
                      <span className={cn("h-1.5 w-1.5 shrink-0 rounded-full", BLOCK_ACCENT[appointment.status])} />
                      <span className="shrink-0 tabular-nums opacity-70">{timeLabelOf(appointment.starts_at)}</span>
                      <span className="truncate">{shortNameOf(appointment.customer)}</span>
                    </button>
                  ))}
                  {hidden > 0 ? (
                    <button
                      type="button"
                      onClick={() => onPickDay(key)}
                      className="w-full rounded-lg px-1.5 py-0.5 text-left text-[11px] font-bold text-ink-400 transition hover:bg-ink-50 hover:text-ink-700"
                    >
                      +{hidden} {plural(hidden, "запись", "записи", "записей")}
                    </button>
                  ) : null}
                </div>
                {active.length > 0 ? (
                  <span className="pointer-events-none absolute bottom-1.5 right-2 hidden text-[10px] font-bold uppercase tracking-wide text-ink-300 sm:block">
                    {active.length}
                  </span>
                ) : null}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

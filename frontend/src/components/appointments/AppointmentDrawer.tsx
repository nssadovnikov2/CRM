import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  ArrowDownLeft,
  ArrowUpRight,
  CalendarClock,
  Check,
  CheckCheck,
  CircleDollarSign,
  Clock,
  FileText,
  Mail,
  Pencil,
  Phone,
  RotateCcw,
  UserX,
  XCircle,
} from "lucide-react";
import { ApiError, errorMessage, fieldErrorFrom } from "@/api/errors";
import { appointmentsApi, availabilityApi, paymentsApi } from "@/api";
import { fetchAllPages } from "@/api/pagination";
import { Button } from "@/components/ui/Button";
import { ReasonDialog } from "@/components/ui/ConfirmDialog";
import { FormError, Input, Select, Textarea } from "@/components/ui/Form";
import { AppointmentStatusBadge, Avatar, PaymentStatusBadge, Spinner } from "@/components/ui/Misc";
import { Drawer } from "@/components/ui/Modal";
import { useAllServices, useEmployeesDirectory } from "@/hooks/useCommon";
import { dateKeyOf, formatDateLong, formatDateTime, timeLabelOf, zonedToUtcIso } from "@/lib/datetime";
import { APPOINTMENT_STATUS_LABEL, DISCOUNT_TYPE_LABEL, PAYMENT_METHOD_LABEL } from "@/lib/labels";
import { fullNameOf, shortNameOf } from "@/lib/people";
import { useToast } from "@/lib/toast";
import { cn, formatMoney, toMajorInput, toMinor } from "@/lib/utils";
import { useAuthStore } from "@/store/auth";
import { useUiStore } from "@/store/ui";
import type {
  Appointment,
  AppointmentEvent,
  AppointmentEventType,
  DiscountType,
  Payment,
  PaymentMethod,
} from "@/types/api";

const EVENT_META: Record<AppointmentEventType, { label: string; dot: string }> = {
  CREATED: { label: "Запись создана", dot: "bg-sky-500" },
  UPDATED: { label: "Запись изменена", dot: "bg-ink-400" },
  RESCHEDULED: { label: "Запись перенесена", dot: "bg-violet-500" },
  CONFIRMED: { label: "Запись подтверждена", dot: "bg-brand-500" },
  CANCELLED: { label: "Запись отменена", dot: "bg-rose-500" },
  COMPLETED: { label: "Визит завершён", dot: "bg-ink-700" },
  NO_SHOW: { label: "Клиент не пришёл", dot: "bg-amber-500" },
  PAYMENT_RECORDED: { label: "Принята оплата", dot: "bg-brand-500" },
  REFUND_RECORDED: { label: "Оформлен возврат", dot: "bg-violet-500" },
};

function invalidateAppointmentData(qc: ReturnType<typeof useQueryClient>, id: string): void {
  const keys: string[][] = [
    ["appointment", id],
    ["appointment-events", id],
    ["appointment-payments", id],
    ["appointments"],
    ["payments"],
    ["customers"],
    ["customer"],
    ["me-notifications"],
    ["notifications"],
    ["availability"],
    ["dashboard"],
  ];
  keys.forEach((queryKey) => void qc.invalidateQueries({ queryKey }));
}

function isTerminal(status: Appointment["status"]): boolean {
  return status === "COMPLETED" || status === "CANCELLED" || status === "NO_SHOW";
}

function describeEvent(event: AppointmentEvent, currency: string): string | null {
  const changes = event.changes;
  if (!changes) return null;
  if (event.type === "PAYMENT_RECORDED" || event.type === "REFUND_RECORDED") {
    const amount = changes.amount_minor;
    if (typeof amount === "number") {
      return `${formatMoney(amount, currency)}${event.type === "REFUND_RECORDED" ? " возвращено клиенту" : " получено"}`;
    }
  }
  if (event.type === "RESCHEDULED") {
    const startsAt = changes.starts_at as { from?: string; to?: string } | undefined;
    if (startsAt?.from && startsAt.to) {
      return `Новое время: ${formatDateTime(startsAt.to)} (было ${formatDateTime(startsAt.from)})`;
    }
  }
  return null;
}

export function AppointmentDrawer() {
  const activeId = useUiStore((state) => state.activeAppointmentId);
  const close = useUiStore((state) => state.closeAppointment);
  if (!activeId) return null;
  return <AppointmentDrawerContent key={activeId} id={activeId} onClose={close} />;
}

function AppointmentDrawerContent({ id, onClose }: { id: string; onClose: () => void }) {
  const session = useAuthStore((state) => state.session);
  const toast = useToast();
  const qc = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [cancelOpen, setCancelOpen] = useState(false);
  const [noShowOpen, setNoShowOpen] = useState(false);

  const appointmentQuery = useQuery({
    queryKey: ["appointment", id],
    queryFn: () => appointmentsApi.get(id),
  });
  const eventsQuery = useQuery({
    queryKey: ["appointment-events", id],
    queryFn: () => appointmentsApi.events(id),
    enabled: Boolean(appointmentQuery.data),
  });
  const paymentsQuery = useQuery({
    queryKey: ["appointment-payments", id],
    queryFn: () =>
      fetchAllPages<Payment>((page, pageSize) => paymentsApi.list({ appointment_id: id, page, page_size: pageSize })),
    enabled: Boolean(appointmentQuery.data),
  });

  const refresh = () => invalidateAppointmentData(qc, id);

  const confirmMutation = useMutation({
    mutationFn: () => appointmentsApi.confirm(id),
    onSuccess: () => {
      toast.success("Запись подтверждена");
      refresh();
    },
    onError: (error) => toast.error("Не удалось подтвердить запись", errorMessage(error)),
  });
  const completeMutation = useMutation({
    mutationFn: () => appointmentsApi.complete(id),
    onSuccess: () => {
      toast.success("Визит завершён", "Теперь можно принять оплату, если она ещё не внесена");
      refresh();
    },
    onError: (error) => toast.error("Не удалось завершить визит", errorMessage(error)),
  });
  const cancelMutation = useMutation({
    mutationFn: (reason: string) => appointmentsApi.cancel(id, reason || null),
    onSuccess: () => {
      toast.success("Запись отменена");
      setCancelOpen(false);
      refresh();
    },
    onError: (error) => {
      toast.error("Не удалось отменить запись", errorMessage(error));
    },
  });
  const noShowMutation = useMutation({
    mutationFn: (comment: string) => appointmentsApi.noShow(id, comment || null),
    onSuccess: () => {
      toast.success("Отмечена неявка клиента");
      setNoShowOpen(false);
      refresh();
    },
    onError: (error) => {
      toast.error("Не удалось отметить неявку", errorMessage(error));
    },
  });

  const appointment = appointmentQuery.data;

  if (appointmentQuery.isLoading) {
    return (
      <Drawer open onOpenChange={(open) => !open && onClose()} title="Загрузка записи…" width="lg">
        <div className="flex justify-center py-16">
          <Spinner />
        </div>
      </Drawer>
    );
  }

  if (appointmentQuery.isError || !appointment) {
    return (
      <Drawer open onOpenChange={(open) => !open && onClose()} title="Запись недоступна" width="lg">
        <div className="flex flex-col items-center gap-3 py-12 text-center">
          <span className="flex h-12 w-12 items-center justify-center rounded-2xl bg-rose-50 text-rose-500">
            <AlertCircle className="h-6 w-6" />
          </span>
          <p className="text-[14px] font-semibold text-ink-800">{errorMessage(appointmentQuery.error)}</p>
          <Button variant="outline" onClick={onClose}>
            Закрыть
          </Button>
        </div>
      </Drawer>
    );
  }

  const actions = new Set(appointment.allowed_actions);
  const customer = appointment.customer;
  const employee = appointment.employee;
  const timeZone = session?.tenant.timezone;

  return (
    <>
      <Drawer
        open
        onOpenChange={(open) => !open && onClose()}
        width="lg"
        title={fullNameOf(customer)}
        subtitle={
          <span className="flex flex-wrap items-center gap-2">
            <AppointmentStatusBadge status={appointment.status} />
            <span className="text-[12px] text-ink-400">Запись № {appointment.id.slice(0, 8)}</span>
          </span>
        }
      >
        <div className="space-y-6">
          {/* Hero */}
          <div className="relative overflow-hidden rounded-2xl bg-ink-950 p-5 text-white">
            <div className="pointer-events-none absolute inset-0 bg-noise opacity-70" aria-hidden="true" />
            <div className="relative">
              <p className="text-[12px] font-semibold uppercase tracking-[0.1em] text-white/45">
                {formatDateLong(appointment.starts_at, timeZone)}
              </p>
              <div className="mt-1.5 flex flex-wrap items-end gap-x-3 gap-y-1">
                <p className="text-[28px] font-extrabold leading-none tracking-tight">
                  {timeLabelOf(appointment.starts_at, timeZone)}–{timeLabelOf(appointment.ends_at, timeZone)}
                </p>
                <p className="pb-0.5 text-[13px] font-medium text-white/55">
                  {appointment.duration_minutes} мин · {appointment.service_name}
                </p>
              </div>
              <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-center gap-2.5">
                  <Avatar last={employee.last_name} first={employee.first_name} color={employee.color} size="sm" />
                  <div className="leading-tight">
                    <p className="text-[13px] font-bold">{shortNameOf(employee)}</p>
                    <p className="text-[11.5px] text-white/50">Специалист</p>
                  </div>
                </div>
                <div className="text-right leading-tight">
                  <p className="text-[17px] font-extrabold">{formatMoney(appointment.total_due_minor, appointment.currency)}</p>
                  <p className="text-[11.5px] text-white/50">
                    {appointment.discount_amount_minor > 0
                      ? `со скидкой ${formatMoney(appointment.discount_amount_minor, appointment.currency)}`
                      : "без скидки"}
                  </p>
                </div>
              </div>
            </div>
          </div>

          {/* Actions */}
          {!editing ? (
            <div className="flex flex-wrap gap-2">
              {actions.has("CONFIRM") ? (
                <Button variant="secondary" icon={<Check className="h-4 w-4" />} loading={confirmMutation.isPending} onClick={() => confirmMutation.mutate()}>
                  Подтвердить
                </Button>
              ) : null}
              {actions.has("COMPLETE") ? (
                <Button variant="primary" icon={<CheckCheck className="h-4 w-4" />} loading={completeMutation.isPending} onClick={() => completeMutation.mutate()}>
                  Завершить визит
                </Button>
              ) : null}
              {actions.has("NO_SHOW") ? (
                <Button variant="outline" icon={<UserX className="h-4 w-4" />} onClick={() => setNoShowOpen(true)}>
                  Неявка
                </Button>
              ) : null}
              {actions.has("EDIT") || actions.has("EDIT_COMMENTS") ? (
                <Button variant="outline" icon={<Pencil className="h-4 w-4" />} onClick={() => setEditing(true)}>
                  {actions.has("EDIT") ? "Изменить" : "Комментарии"}
                </Button>
              ) : null}
              {actions.has("CANCEL") ? (
                <Button
                  variant="outline"
                  icon={<XCircle className="h-4 w-4" />}
                  className="text-rose-600 hover:border-rose-200 hover:bg-rose-50 hover:text-rose-700"
                  onClick={() => setCancelOpen(true)}
                >
                  Отменить запись
                </Button>
              ) : null}
              {!actions.has("EDIT") && !actions.has("EDIT_COMMENTS") && actions.size === 0 ? (
                <p className="text-[12.5px] text-ink-400">Для этой записи нет доступных действий.</p>
              ) : null}
            </div>
          ) : null}

          {editing ? (
            <EditPanel
              appointment={appointment}
              onCancel={() => setEditing(false)}
              onSaved={() => {
                setEditing(false);
                refresh();
              }}
            />
          ) : (
            <>
              {/* Details */}
              <section className="rounded-2xl border border-ink-950/[0.07] bg-white">
                <div className="border-b border-ink-950/[0.05] px-4 py-3">
                  <h3 className="text-[13.5px] font-extrabold text-ink-950">Детали визита</h3>
                </div>
                <dl className="divide-y divide-ink-950/[0.05]">
                  <DetailRow icon={<CalendarClock className="h-4 w-4" />} label="Дата и время">
                    {formatDateLong(appointment.starts_at, timeZone)}, {timeLabelOf(appointment.starts_at, timeZone)}–{timeLabelOf(appointment.ends_at, timeZone)}
                  </DetailRow>
                  <DetailRow icon={<Clock className="h-4 w-4" />} label="Услуга">
                    <span className="font-semibold text-ink-900">{appointment.service_name}</span>
                    <span className="mt-0.5 block text-[12px] text-ink-400">
                      {appointment.duration_minutes} мин
                      {appointment.buffer_before_minutes + appointment.buffer_after_minutes > 0
                        ? ` · подготовка ${appointment.buffer_before_minutes} мин, перерыв ${appointment.buffer_after_minutes} мин`
                        : ""}
                    </span>
                  </DetailRow>
                  <DetailRow icon={<Phone className="h-4 w-4" />} label="Клиент">
                    <span className="font-semibold text-ink-900">{fullNameOf(customer)}</span>
                    <span className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[12.5px]">
                      {customer.phone ? (
                        <a href={`tel:${customer.phone.replace(/[^\d+]/g, "")}`} className="inline-flex items-center gap-1 text-brand-700 hover:underline">
                          <Phone className="h-3 w-3" />
                          {customer.phone}
                        </a>
                      ) : null}
                      {customer.email ? (
                        <a href={`mailto:${customer.email}`} className="inline-flex items-center gap-1 text-brand-700 hover:underline">
                          <Mail className="h-3 w-3" />
                          {customer.email}
                        </a>
                      ) : (
                        <span className="text-ink-400">контакты не указаны</span>
                      )}
                    </span>
                  </DetailRow>
                  <DetailRow icon={<CircleDollarSign className="h-4 w-4" />} label="Стоимость">
                    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[13px]">
                      <span>База: {formatMoney(appointment.base_price_minor, appointment.currency)}</span>
                      {appointment.discount_amount_minor > 0 ? (
                        <span className="text-brand-700">
                          Скидка ({appointment.discount_type === "PERCENT" ? `${appointment.discount_value}%` : "фикс."}): −
                          {formatMoney(appointment.discount_amount_minor, appointment.currency)}
                        </span>
                      ) : null}
                      <span className="font-bold text-ink-900">Итого: {formatMoney(appointment.total_due_minor, appointment.currency)}</span>
                    </div>
                  </DetailRow>
                  {appointment.client_comment ? (
                    <DetailRow icon={<FileText className="h-4 w-4" />} label="Комментарий клиента">
                      <p className="whitespace-pre-line text-[13px] leading-relaxed text-ink-700">{appointment.client_comment}</p>
                    </DetailRow>
                  ) : null}
                  {appointment.internal_note ? (
                    <DetailRow icon={<FileText className="h-4 w-4" />} label="Внутренняя заметка">
                      <p className="whitespace-pre-line rounded-lg bg-amber-50 px-2.5 py-2 text-[13px] leading-relaxed text-amber-900">
                        {appointment.internal_note}
                      </p>
                    </DetailRow>
                  ) : null}
                  {appointment.status === "CANCELLED" ? (
                    <DetailRow icon={<XCircle className="h-4 w-4" />} label="Отмена">
                      <p className="text-[13px] text-ink-700">
                        {appointment.cancelled_at ? formatDateTime(appointment.cancelled_at, timeZone) : "—"}
                        {appointment.cancellation_reason ? ` · ${appointment.cancellation_reason}` : " · причина не указана"}
                      </p>
                    </DetailRow>
                  ) : null}
                </dl>
              </section>

              {/* Payments */}
              <PaymentSection
                appointment={appointment}
                payments={paymentsQuery.data ?? []}
                paymentsLoading={paymentsQuery.isLoading}
                onChanged={refresh}
              />

              {/* History */}
              <section>
                <div className="mb-3 flex items-center justify-between">
                  <h3 className="text-[13.5px] font-extrabold text-ink-950">История записи</h3>
                  {eventsQuery.isFetching ? <Spinner className="h-4 w-4" /> : null}
                </div>
                {eventsQuery.isLoading ? (
                  <div className="flex justify-center py-6">
                    <Spinner />
                  </div>
                ) : eventsQuery.isError ? (
                  <FormError>{errorMessage(eventsQuery.error)}</FormError>
                ) : (
                  <ol className="relative space-y-0">
                    {[...(eventsQuery.data ?? [])].reverse().map((event, index, arr) => {
                      const meta = EVENT_META[event.type];
                      const detail = describeEvent(event, appointment.currency);
                      const isLast = index === arr.length - 1;
                      return (
                        <li key={event.id} className="relative flex gap-3 pb-4">
                          {!isLast ? <span className="absolute left-[5px] top-4 h-full w-px bg-ink-950/[0.08]" aria-hidden="true" /> : null}
                          <span className={cn("relative mt-1.5 h-[11px] w-[11px] shrink-0 rounded-full ring-4 ring-white", meta.dot)} />
                          <div className="min-w-0 flex-1">
                            <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
                              <p className="text-[13px] font-bold text-ink-900">
                                {meta.label}
                                {event.from_status && event.to_status && event.from_status !== event.to_status ? (
                                  <span className="ml-1.5 text-[12px] font-medium text-ink-400">
                                    {APPOINTMENT_STATUS_LABEL[event.from_status]} → {APPOINTMENT_STATUS_LABEL[event.to_status]}
                                  </span>
                                ) : null}
                              </p>
                              <p className="whitespace-nowrap text-[11.5px] text-ink-400">{formatDateTime(event.created_at, timeZone)}</p>
                            </div>
                            {detail ? <p className="mt-0.5 text-[12.5px] font-semibold text-brand-700">{detail}</p> : null}
                            {event.comment ? <p className="mt-0.5 whitespace-pre-line text-[12.5px] leading-snug text-ink-600">{event.comment}</p> : null}
                            {event.actor_full_name ? <p className="mt-0.5 text-[11.5px] text-ink-400">{event.actor_full_name}</p> : null}
                          </div>
                        </li>
                      );
                    })}
                  </ol>
                )}
              </section>
            </>
          )}
        </div>
      </Drawer>

      <ReasonDialog
        open={cancelOpen}
        onOpenChange={setCancelOpen}
        title="Отменить запись?"
        description="Запись получит статус «Отменена». Запланированные напоминания будут сняты с отправки."
        label="Причина отмены"
        placeholder="Например, клиент заболел"
        confirmLabel="Отменить запись"
        tone="danger"
        loading={cancelMutation.isPending}
        onConfirm={async (value) => {
          await cancelMutation.mutateAsync(value);
        }}
      />
      <ReasonDialog
        open={noShowOpen}
        onOpenChange={setNoShowOpen}
        title="Отметить неявку?"
        description="Запись получит статус «Неявка». Это повлияет на статистику клиента."
        label="Комментарий"
        placeholder="Например, клиент не предупредил"
        confirmLabel="Отметить неявку"
        tone="danger"
        loading={noShowMutation.isPending}
        onConfirm={async (value) => {
          await noShowMutation.mutateAsync(value);
        }}
      />
    </>
  );
}

function DetailRow({ icon, label, children }: { icon: React.ReactNode; label: string; children: React.ReactNode }) {
  return (
    <div className="flex gap-3 px-4 py-3">
      <span className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-ink-50 text-ink-400">{icon}</span>
      <div className="min-w-0 flex-1">
        <dt className="text-[11.5px] font-bold uppercase tracking-[0.06em] text-ink-400">{label}</dt>
        <dd className="mt-0.5 text-[13px] leading-snug text-ink-700">{children}</dd>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Payments
// ---------------------------------------------------------------------------

function PaymentSection({
  appointment,
  payments,
  paymentsLoading,
  onChanged,
}: {
  appointment: Appointment;
  payments: Payment[];
  paymentsLoading: boolean;
  onChanged: () => void;
}) {
  const isAdmin = useAuthStore((state) => state.session?.membership.role === "ADMIN");
  const toast = useToast();
  const [amount, setAmount] = useState("");
  const [method, setMethod] = useState<PaymentMethod>("CARD");
  const [note, setNote] = useState("");
  const [payError, setPayError] = useState<string | null>(null);
  const [payFieldErrors, setPayFieldErrors] = useState<Record<string, string>>({});
  const [refundPaymentId, setRefundPaymentId] = useState<string | null>(null);

  const summary = appointment.payment_summary;
  const canAccept = appointment.status !== "CANCELLED" && summary.balance_minor > 0;
  const netPaid = summary.paid_minor - summary.refunded_minor;

  const payMutation = useMutation({
    mutationFn: (payload: { amountMinor: number }) =>
      appointmentsApi.recordPayment(appointment.id, {
        amount_minor: payload.amountMinor,
        method,
        note: note.trim() ? note.trim() : null,
      }),
    onSuccess: () => {
      toast.success("Оплата принята", `${formatMoney(toMinor(amount) || 0, appointment.currency)} · ${PAYMENT_METHOD_LABEL[method]}`);
      setAmount("");
      setNote("");
      setPayError(null);
      setPayFieldErrors({});
      onChanged();
    },
    onError: (error) => {
      setPayError(errorMessage(error));
    },
  });

  const submitPayment = () => {
    setPayError(null);
    const errors: Record<string, string> = {};
    const minor = toMinor(amount);
    if (!amount.trim()) errors.amount_minor = "Укажите сумму";
    else if (!Number.isFinite(minor) || minor <= 0) errors.amount_minor = "Сумма должна быть больше нуля";
    else if (minor > summary.balance_minor) errors.amount_minor = `Не больше остатка (${formatMoney(summary.balance_minor, appointment.currency)})`;
    setPayFieldErrors(errors);
    if (Object.keys(errors).length > 0) return;
    payMutation.mutate({ amountMinor: minor });
  };

  const sortedPayments = useMemo(
    () => [...payments].sort((a, b) => b.paid_at.localeCompare(a.paid_at) || b.created_at.localeCompare(a.created_at)),
    [payments],
  );
  const currency = appointment.currency;

  return (
    <section className="rounded-2xl border border-ink-950/[0.07] bg-white">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-ink-950/[0.05] px-4 py-3">
        <h3 className="text-[13.5px] font-extrabold text-ink-950">Оплата</h3>
        <PaymentStatusBadge status={summary.payment_status} />
      </div>

      <div className="space-y-4 p-4">
        <div className="grid grid-cols-3 gap-2">
          <SummaryTile label="Начислено" value={formatMoney(summary.total_due_minor, currency)} />
          <SummaryTile label="Оплачено" value={formatMoney(netPaid, currency)} tone="brand" />
          <SummaryTile label="Остаток" value={formatMoney(summary.balance_minor, currency)} tone={summary.balance_minor > 0 ? "amber" : "default"} />
        </div>
        {summary.refunded_minor > 0 ? (
          <p className="text-[12px] text-ink-500">
            Поступило {formatMoney(summary.paid_minor, currency)} · возвращено {formatMoney(summary.refunded_minor, currency)}
          </p>
        ) : null}

        {paymentsLoading ? (
          <div className="flex justify-center py-3">
            <Spinner />
          </div>
        ) : sortedPayments.length === 0 ? (
          <p className="rounded-xl bg-ink-50/70 px-3 py-2.5 text-[12.5px] text-ink-500">Платежей по этой записи пока нет.</p>
        ) : (
          <ul className="divide-y divide-ink-950/[0.05] rounded-xl border border-ink-950/[0.06]">
            {sortedPayments.map((payment) => {
              const isRefund = payment.kind === "REFUND";
              const canRefund = isAdmin && !isRefund && netPaid > 0;
              return (
                <li key={payment.id} className="px-3 py-2.5">
                  <div className="flex items-start gap-3">
                    <span
                      className={cn(
                        "mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg",
                        isRefund ? "bg-violet-50 text-violet-600" : "bg-brand-50 text-brand-700",
                      )}
                    >
                      {isRefund ? <ArrowUpRight className="h-4 w-4" /> : <ArrowDownLeft className="h-4 w-4" />}
                    </span>
                    <div className="min-w-0 flex-1">
                      <p className="text-[13px] font-bold text-ink-900">
                        {isRefund ? "Возврат" : "Поступление"} · {PAYMENT_METHOD_LABEL[payment.method]}
                      </p>
                      <p className="text-[11.5px] text-ink-400">{formatDateTime(payment.paid_at)}</p>
                      {payment.note ? <p className="mt-0.5 text-[12.5px] leading-snug text-ink-600">{payment.note}</p> : null}
                    </div>
                    <div className="flex shrink-0 flex-col items-end gap-1">
                      <span className={cn("text-[13.5px] font-extrabold", isRefund ? "text-violet-700" : "text-ink-950")}>
                        {isRefund ? "−" : "+"}
                        {formatMoney(payment.amount_minor, currency)}
                      </span>
                      {canRefund ? (
                        <button
                          type="button"
                          onClick={() => setRefundPaymentId(refundPaymentId === payment.id ? null : payment.id)}
                          className="inline-flex items-center gap-1 rounded-lg px-1.5 py-0.5 text-[11.5px] font-semibold text-ink-500 transition hover:bg-ink-50 hover:text-ink-900"
                        >
                          <RotateCcw className="h-3 w-3" />
                          Возврат
                        </button>
                      ) : null}
                    </div>
                  </div>
                  {refundPaymentId === payment.id ? (
                    <RefundForm
                      payment={payment}
                      appointmentId={appointment.id}
                      currency={currency}
                      maxRefundMinor={Math.min(payment.amount_minor, netPaid)}
                      onCancel={() => setRefundPaymentId(null)}
                      onDone={() => {
                        setRefundPaymentId(null);
                        onChanged();
                      }}
                    />
                  ) : null}
                </li>
              );
            })}
          </ul>
        )}

        {canAccept ? (
          <div className="rounded-xl border border-ink-950/[0.07] bg-ink-50/40 p-3.5">
            <div className="mb-2.5 flex items-center justify-between gap-2">
              <p className="text-[12.5px] font-extrabold text-ink-900">Принять оплату</p>
              <button
                type="button"
                onClick={() => {
                  setAmount(toMajorInput(summary.balance_minor));
                  setPayFieldErrors((prev) => ({ ...prev, amount_minor: "" }));
                }}
                className="rounded-lg px-2 py-1 text-[11.5px] font-semibold text-brand-700 transition hover:bg-brand-50"
              >
                Вся сумма · {formatMoney(summary.balance_minor, currency)}
              </button>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <Input
                label="Сумма"
                inputMode="decimal"
                placeholder={toMajorInput(summary.balance_minor)}
                value={amount}
                error={payFieldErrors.amount_minor || undefined}
                onChange={(event) => {
                  setAmount(event.target.value);
                  if (payError) setPayError(null);
                }}
                trailing={<span className="pr-2 text-xs font-semibold text-ink-400">{currency === "RUB" ? "₽" : currency}</span>}
              />
              <Select
                label="Способ"
                value={method}
                onChange={(event) => setMethod(event.target.value as PaymentMethod)}
                options={Object.entries(PAYMENT_METHOD_LABEL).map(([value, label]) => ({ value, label }))}
              />
            </div>
            <Input
              label="Комментарий"
              className="mt-3"
              placeholder="Необязательно"
              value={note}
              onChange={(event) => setNote(event.target.value)}
            />
            {payError ? (
              <div className="mt-3">
                <FormError>{payError}</FormError>
              </div>
            ) : null}
            <Button className="mt-3 w-full" loading={payMutation.isPending} onClick={submitPayment} icon={<CircleDollarSign className="h-4 w-4" />}>
              Принять оплату
            </Button>
          </div>
        ) : appointment.status === "CANCELLED" ? (
          <p className="rounded-xl bg-ink-50/70 px-3 py-2.5 text-[12.5px] text-ink-500">
            Запись отменена — принимать оплату нельзя. Ранее внесённую предоплату можно вернуть.
          </p>
        ) : summary.balance_minor === 0 && summary.total_due_minor > 0 ? (
          <p className="rounded-xl bg-brand-50 px-3 py-2.5 text-[12.5px] font-medium text-brand-800">Запись оплачена полностью.</p>
        ) : null}
      </div>
    </section>
  );
}

function SummaryTile({ label, value, tone = "default" }: { label: string; value: string; tone?: "default" | "brand" | "amber" }) {
  return (
    <div
      className={cn(
        "rounded-xl px-3 py-2.5",
        tone === "brand" ? "bg-brand-50" : tone === "amber" ? "bg-amber-50" : "bg-ink-50/80",
      )}
    >
      <p className="text-[10.5px] font-bold uppercase tracking-[0.06em] text-ink-400">{label}</p>
      <p
        className={cn(
          "mt-0.5 truncate text-[14px] font-extrabold",
          tone === "brand" ? "text-brand-800" : tone === "amber" ? "text-amber-900" : "text-ink-900",
        )}
      >
        {value}
      </p>
    </div>
  );
}

function RefundForm({
  payment,
  appointmentId,
  currency,
  maxRefundMinor,
  onCancel,
  onDone,
}: {
  payment: Payment;
  appointmentId: string;
  currency: string;
  maxRefundMinor: number;
  onCancel: () => void;
  onDone: () => void;
}) {
  const toast = useToast();
  const [amount, setAmount] = useState(toMajorInput(maxRefundMinor));
  const [method, setMethod] = useState<PaymentMethod>(payment.method);
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  const refundMutation = useMutation({
    mutationFn: (payload: { amountMinor: number }) =>
      paymentsApi.refund(payment.id, {
        amount_minor: payload.amountMinor,
        method,
        note: note.trim() ? note.trim() : null,
      }),
    onSuccess: (_data, payload) => {
      toast.success("Возврат оформлен", `${formatMoney(payload.amountMinor, currency)} · ${PAYMENT_METHOD_LABEL[method]}`);
      void appointmentId;
      onDone();
    },
    onError: (err) => {
      if (err instanceof ApiError) {
        const fieldError = fieldErrorFrom(err, "amount_minor");
        if (fieldError) setFieldErrors({ amount_minor: fieldError });
      }
      setError(errorMessage(err));
    },
  });

  const submit = () => {
    setError(null);
    const errors: Record<string, string> = {};
    const minor = toMinor(amount);
    if (!amount.trim()) errors.amount_minor = "Укажите сумму";
    else if (!Number.isFinite(minor) || minor <= 0) errors.amount_minor = "Сумма должна быть больше нуля";
    else if (minor > maxRefundMinor) errors.amount_minor = `Не больше ${formatMoney(maxRefundMinor, currency)}`;
    setFieldErrors(errors);
    if (Object.keys(errors).length > 0) return;
    refundMutation.mutate({ amountMinor: minor });
  };

  return (
    <div className="mt-3 rounded-xl border border-violet-200/70 bg-violet-50/50 p-3.5">
      <p className="text-[12.5px] font-extrabold text-violet-900">Возврат по платежу {formatMoney(payment.amount_minor, currency)}</p>
      <p className="mt-0.5 text-[11.5px] text-violet-800/70">Доступно к возврату: {formatMoney(maxRefundMinor, currency)}</p>
      <div className="mt-3 grid grid-cols-2 gap-3">
        <Input
          label="Сумма возврата"
          inputMode="decimal"
          value={amount}
          error={fieldErrors.amount_minor || undefined}
          onChange={(event) => {
            setAmount(event.target.value);
            if (error) setError(null);
          }}
        />
        <Select
          label="Способ"
          value={method}
          onChange={(event) => setMethod(event.target.value as PaymentMethod)}
          options={Object.entries(PAYMENT_METHOD_LABEL).map(([value, label]) => ({ value, label }))}
        />
      </div>
      <Input label="Комментарий" className="mt-3" placeholder="Необязательно" value={note} onChange={(event) => setNote(event.target.value)} />
      {error ? (
        <div className="mt-3">
          <FormError>{error}</FormError>
        </div>
      ) : null}
      <div className="mt-3 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button variant="outline" size="sm" onClick={onCancel} disabled={refundMutation.isPending}>
          Отмена
        </Button>
        <Button variant="primary" size="sm" loading={refundMutation.isPending} onClick={submit}>
          Оформить возврат
        </Button>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Edit panel
// ---------------------------------------------------------------------------

function EditPanel({
  appointment,
  onCancel,
  onSaved,
}: {
  appointment: Appointment;
  onCancel: () => void;
  onSaved: () => void;
}) {
  const session = useAuthStore((state) => state.session);
  const toast = useToast();
  const terminal = isTerminal(appointment.status);
  const { data: allServices = [] } = useAllServices(true);
  const { employees, isAdmin, selfEmployeeId } = useEmployeesDirectory();
  const timeZone = session?.tenant.timezone ?? "Europe/Moscow";

  const originalDate = dateKeyOf(appointment.starts_at, timeZone);
  const originalTime = timeLabelOf(appointment.starts_at, timeZone);

  const [serviceId, setServiceId] = useState(appointment.service_id);
  const [employeeId, setEmployeeId] = useState(appointment.employee_id);
  const [dateKey, setDateKey] = useState(originalDate);
  const [time, setTime] = useState(originalTime);
  const [discountType, setDiscountType] = useState<DiscountType>(appointment.discount_type);
  const [discountValue, setDiscountValue] = useState(
    appointment.discount_type === "FIXED" ? toMajorInput(appointment.discount_value) : String(appointment.discount_value),
  );
  const [clientComment, setClientComment] = useState(appointment.client_comment ?? "");
  const [internalNote, setInternalNote] = useState(appointment.internal_note ?? "");
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  const serviceOptions = useMemo(() => {
    return allServices
      .filter((service) => service.is_active || service.id === appointment.service_id)
      .filter((service) => isAdmin || service.id === appointment.service_id || service.employee_ids.includes(selfEmployeeId ?? ""))
      .map((service) => ({
        value: service.id,
        label: `${service.name} · ${formatMoney(service.price_minor, service.currency)} · ${service.duration_minutes} мин`,
      }));
  }, [allServices, appointment.service_id, isAdmin, selfEmployeeId]);

  const selectedService = allServices.find((service) => service.id === serviceId);

  const employeeOptions = useMemo(() => {
    return employees
      .filter((employee) => employee.id === appointment.employee_id || !selectedService || selectedService.employee_ids.includes(employee.id))
      .map((employee) => ({ value: employee.id, label: shortNameOf(employee) }));
  }, [employees, selectedService, appointment.employee_id]);

  const availabilityQuery = useQuery({
    queryKey: ["availability", serviceId, employeeId, dateKey],
    queryFn: () => availabilityApi.slots({ service_id: serviceId, employee_id: employeeId, date_from: dateKey, date_to: dateKey }),
    enabled: !terminal && Boolean(serviceId && employeeId && dateKey),
    staleTime: 0,
  });

  const slotTimes = useMemo(() => {
    const day = availabilityQuery.data?.days[0];
    return (day?.slots ?? []).map((slot) => timeLabelOf(slot.start_at, timeZone));
  }, [availabilityQuery.data, timeZone]);

  const timeOptions = useMemo(() => {
    const sameContext = dateKey === originalDate && serviceId === appointment.service_id && employeeId === appointment.employee_id;
    const times = [...slotTimes];
    if (sameContext && !times.includes(originalTime)) times.unshift(originalTime);
    if (dateKey === originalDate && !times.includes(originalTime) && time === originalTime && !terminal) times.unshift(originalTime);
    return times;
  }, [slotTimes, dateKey, originalDate, originalTime, serviceId, employeeId, appointment.service_id, appointment.employee_id, time, terminal]);

  const effectiveTime = time && timeOptions.includes(time) ? time : "";

  const basePrice = selectedService?.price_minor ?? appointment.base_price_minor;
  const discountPreview = useMemo(() => {
    if (discountType === "NONE") return { amount: 0, total: basePrice };
    if (discountType === "PERCENT") {
      const value = Math.max(0, Math.min(100, Math.floor(Number(discountValue) || 0)));
      const amount = Math.floor((basePrice * value) / 100);
      return { amount, total: basePrice - amount };
    }
    const amount = Math.min(toMinor(discountValue), basePrice);
    return { amount, total: basePrice - amount };
  }, [basePrice, discountType, discountValue]);

  const updateMutation = useMutation({
    mutationFn: (payload: Parameters<typeof appointmentsApi.update>[1]) => appointmentsApi.update(appointment.id, payload),
    onSuccess: () => {
      toast.success("Запись обновлена");
      onSaved();
    },
    onError: (err) => {
      setError(errorMessage(err));
      setFieldErrors({
        service_id: fieldErrorFrom(err, "service_id") ?? "",
        employee_id: fieldErrorFrom(err, "employee_id") ?? "",
        starts_at: fieldErrorFrom(err, "starts_at") ?? "",
        "discount.value": fieldErrorFrom(err, "discount.value") ?? "",
      });
    },
  });

  const submit = () => {
    setError(null);
    const errors: Record<string, string> = {};
    let discount: { type: DiscountType; value: number } | null = null;
    if (!terminal) {
      if (discountType === "NONE") discount = null;
      else if (discountType === "PERCENT") {
        const value = Number(discountValue.replace(",", "."));
        if (!Number.isFinite(value) || !Number.isInteger(value) || value < 0 || value > 100) {
          errors["discount.value"] = "Процент скидки — целое число от 0 до 100";
        } else discount = { type: "PERCENT", value };
      } else {
        const minor = toMinor(discountValue);
        if (!Number.isFinite(minor) || minor < 0) errors["discount.value"] = "Укажите корректную сумму скидки";
        else if (minor > basePrice) errors["discount.value"] = `Скидка не может превышать стоимость услуги (${formatMoney(basePrice, appointment.currency)})`;
        else discount = { type: "FIXED", value: minor };
      }
      if (!serviceId) errors.service_id = "Выберите услугу";
      if (!employeeId) errors.employee_id = "Выберите специалиста";
      if (!dateKey) errors.starts_at = "Укажите дату";
      if (!effectiveTime) errors.starts_at = "Выберите время";
    }
    setFieldErrors(errors);
    if (Object.keys(errors).length > 0) return;

    if (terminal) {
      updateMutation.mutate({ client_comment: clientComment.trim() || null, internal_note: internalNote.trim() || null });
      return;
    }

    const startsAtIso = zonedToUtcIso(dateKey, effectiveTime, timeZone);
    updateMutation.mutate({
      service_id: serviceId,
      employee_id: employeeId,
      starts_at: startsAtIso,
      discount,
      client_comment: clientComment.trim() || null,
      internal_note: internalNote.trim() || null,
    });
  };

  return (
    <section className="rounded-2xl border border-brand-200/70 bg-brand-50/30 p-4">
      <div className="mb-3 flex items-center justify-between gap-2">
        <h3 className="text-[13.5px] font-extrabold text-ink-950">{terminal ? "Комментарии к записи" : "Изменить запись"}</h3>
        {terminal ? <span className="text-[11.5px] text-ink-400">Запись в статусе «{APPOINTMENT_STATUS_LABEL[appointment.status]}»</span> : null}
      </div>

      {!terminal ? (
        <div className="space-y-3.5">
          <Select
            label="Услуга"
            value={serviceId}
            error={fieldErrors.service_id || undefined}
            onChange={(event) => {
              const nextServiceId = event.target.value;
              setServiceId(nextServiceId);
              const nextService = allServices.find((service) => service.id === nextServiceId);
              if (nextService && employeeId && !nextService.employee_ids.includes(employeeId)) {
                const fallback = nextService.employee_ids.find((empId) => employees.some((employee) => employee.id === empId));
                setEmployeeId(fallback ?? "");
              }
            }}
            options={serviceOptions}
          />
          <div className="grid gap-3.5 sm:grid-cols-2">
            <Select
              label="Специалист"
              value={employeeId}
              disabled={!isAdmin}
              error={fieldErrors.employee_id || undefined}
              onChange={(event) => setEmployeeId(event.target.value)}
              options={employeeOptions}
            />
            <Input
              label="Дата"
              type="date"
              value={dateKey}
              error={fieldErrors.starts_at || undefined}
              onChange={(event) => {
                setDateKey(event.target.value);
                if (event.target.value !== originalDate) setTime("");
              }}
            />
          </div>
          <Select
            label="Время начала"
            value={effectiveTime}
            error={fieldErrors.starts_at || undefined}
            placeholder={availabilityQuery.isFetching ? "Загружаем свободное время…" : "Выберите время"}
            onChange={(event) => setTime(event.target.value)}
            options={timeOptions.map((value) => ({ value, label: value }))}
            hint={
              availabilityQuery.isError
                ? "Не удалось загрузить доступное время. Попробуйте выбрать другую дату."
                : !availabilityQuery.isFetching && timeOptions.length === 0
                  ? "На эту дату нет свободного времени у специалиста."
                  : time && !effectiveTime && !availabilityQuery.isFetching
                    ? "Выбранное время недоступно — выберите другое."
                    : undefined
            }
          />

          <div className="grid gap-3.5 sm:grid-cols-2">
            <Select
              label="Скидка"
              value={discountType}
              onChange={(event) => {
                const next = event.target.value as DiscountType;
                setDiscountType(next);
                setDiscountValue(next === "NONE" ? "0" : next === "PERCENT" ? (appointment.discount_type === "PERCENT" ? String(appointment.discount_value) : "0") : appointment.discount_type === "FIXED" ? toMajorInput(appointment.discount_value) : "0");
              }}
              options={[
                { value: "NONE", label: DISCOUNT_TYPE_LABEL.NONE },
                { value: "PERCENT", label: DISCOUNT_TYPE_LABEL.PERCENT },
                { value: "FIXED", label: DISCOUNT_TYPE_LABEL.FIXED },
              ]}
            />
            {discountType !== "NONE" ? (
              <Input
                label={discountType === "PERCENT" ? "Процент скидки" : `Сумма скидки, ${appointment.currency === "RUB" ? "₽" : appointment.currency}`}
                inputMode="decimal"
                value={discountValue}
                error={fieldErrors["discount.value"] || undefined}
                onChange={(event) => setDiscountValue(event.target.value)}
                trailing={
                  discountType === "PERCENT" ? <span className="pr-3 text-xs font-semibold text-ink-400">%</span> : undefined
                }
              />
            ) : (
              <div className="flex items-end pb-1">
                <p className="text-[12.5px] text-ink-500">Стоимость услуги: {formatMoney(basePrice, appointment.currency)}</p>
              </div>
            )}
          </div>
          <div className="rounded-xl bg-white px-3.5 py-2.5 text-[12.5px] text-ink-600 ring-1 ring-ink-950/[0.06]">
            Скидка: <span className="font-bold text-ink-900">{formatMoney(discountPreview.amount, appointment.currency)}</span> · Итого к оплате:{" "}
            <span className="font-extrabold text-ink-950">{formatMoney(discountPreview.total, appointment.currency)}</span>
          </div>
        </div>
      ) : null}

      <div className="mt-3.5 space-y-3.5">
        <Textarea
          label="Комментарий клиента"
          value={clientComment}
          maxLength={2000}
          onChange={(event) => setClientComment(event.target.value)}
          placeholder="Пожелания клиента к визиту"
        />
        <Textarea
          label="Внутренняя заметка"
          value={internalNote}
          maxLength={5000}
          onChange={(event) => setInternalNote(event.target.value)}
          placeholder="Видна только сотрудникам"
        />
      </div>

      {error ? (
        <div className="mt-3.5">
          <FormError>{error}</FormError>
        </div>
      ) : null}

      <div className="mt-4 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button variant="outline" onClick={onCancel} disabled={updateMutation.isPending}>
          Отмена
        </Button>
        <Button variant="primary" loading={updateMutation.isPending} onClick={submit}>
          Сохранить изменения
        </Button>
      </div>
    </section>
  );
}

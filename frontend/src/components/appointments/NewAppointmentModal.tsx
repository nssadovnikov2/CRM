import { useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarDays, Check, Search, UserRound, X } from "lucide-react";
import { ApiError, errorMessage, fieldErrorFrom } from "@/api/errors";
import { appointmentsApi, availabilityApi, customersApi } from "@/api";
import { Button } from "@/components/ui/Button";
import { FormError, FormRow, Input, Select, Textarea } from "@/components/ui/Form";
import { Avatar, Spinner } from "@/components/ui/Misc";
import { Modal } from "@/components/ui/Modal";
import { useAllServices, useDebounced, useEmployeesDirectory, useTenant } from "@/hooks/useCommon";
import {
  addDaysKey,
  dateKeyOf,
  formatDateKey,
  formatDateTime,
  timeLabelOf,
  todayKey,
  zonedToUtcIso,
} from "@/lib/datetime";
import { DISCOUNT_TYPE_LABEL } from "@/lib/labels";
import { fullNameOf, shortNameOf } from "@/lib/people";
import { useToast } from "@/lib/toast";
import { cn, formatMoney, pluralize, toMinor } from "@/lib/utils";
import { useAuthStore } from "@/store/auth";
import { useUiStore, type NewAppointmentPreset } from "@/store/ui";
import type { AppointmentCreateInput, Customer, DiscountType } from "@/types/api";

export function NewAppointmentModal() {
  const open = useUiStore((state) => state.newAppointmentOpen);
  const preset = useUiStore((state) => state.newAppointmentPreset);
  const close = useUiStore((state) => state.closeNewAppointment);
  if (!open) return null;
  return <NewAppointmentForm preset={preset} onClose={close} />;
}

function CustomerPicker({
  value,
  label,
  error,
  onChange,
}: {
  value: string;
  label: string;
  error?: string;
  onChange: (id: string, label: string) => void;
}) {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const debounced = useDebounced(query, 250);
  const containerRef = useRef<HTMLDivElement>(null);

  const listQuery = useQuery({
    queryKey: ["customers", "picker", debounced],
    queryFn: () => customersApi.list({ q: debounced || undefined, status: "ACTIVE", page_size: 8 }),
    enabled: open,
    staleTime: 10000,
  });

  const handleSelect = (customer: Customer) => {
    onChange(customer.id, fullNameOf(customer));
    setQuery("");
    setOpen(false);
  };

  if (value) {
    return (
      <div>
        <span className="field-label">Клиент</span>
        <div className="flex items-center gap-3 rounded-xl border border-ink-950/10 bg-white px-3 py-2.5">
          <Avatar last={label.split(" ")[0]} first={label.split(" ")[1]} color="#0f8460" />
          <div className="min-w-0 flex-1">
            <p className="truncate text-[13.5px] font-bold text-ink-900">{label}</p>
            <p className="text-[11.5px] text-ink-400">Клиент выбран</p>
          </div>
          <button
            type="button"
            onClick={() => onChange("", "")}
            className="inline-flex items-center gap-1 rounded-lg px-2 py-1.5 text-[12px] font-semibold text-ink-500 transition hover:bg-ink-50 hover:text-ink-900"
          >
            <X className="h-3.5 w-3.5" />
            Изменить
          </button>
        </div>
        {error ? <p className="mt-1.5 text-xs font-medium text-rose-600">{error}</p> : null}
      </div>
    );
  }

  return (
    <div ref={containerRef} className="relative">
      <Input
        label="Клиент"
        required
        error={error}
        placeholder="Найти по фамилии, имени или телефону"
        leading={<Search className="h-4 w-4" />}
        value={query}
        onFocus={() => setOpen(true)}
        onBlur={() => window.setTimeout(() => setOpen(false), 120)}
        onChange={(event) => {
          setQuery(event.target.value);
          setOpen(true);
        }}
        autoComplete="off"
      />
      {open ? (
        <div className="absolute inset-x-0 top-full z-30 mt-1.5 max-h-72 overflow-y-auto rounded-2xl border border-ink-950/[0.08] bg-white p-1.5 shadow-pop">
          {listQuery.isLoading ? (
            <div className="flex items-center justify-center gap-2 py-5 text-[12.5px] text-ink-400">
              <Spinner className="h-4 w-4" />
              Ищем клиентов…
            </div>
          ) : listQuery.isError ? (
            <p className="px-2 py-4 text-[12.5px] text-rose-600">{errorMessage(listQuery.error)}</p>
          ) : (listQuery.data?.items.length ?? 0) === 0 ? (
            <div className="px-2 py-4 text-center">
              <p className="text-[13px] font-semibold text-ink-700">Клиент не найден</p>
              <p className="mt-0.5 text-[12px] text-ink-400">Проверьте написание или создайте клиента в разделе «Клиенты».</p>
            </div>
          ) : (
            listQuery.data?.items.map((customer) => (
              <button
                key={customer.id}
                type="button"
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => handleSelect(customer)}
                className="flex w-full items-center gap-3 rounded-xl px-2.5 py-2 text-left transition hover:bg-ink-50"
              >
                <Avatar last={customer.last_name} first={customer.first_name} size="sm" color="#0f8460" />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-[13px] font-bold text-ink-900">{fullNameOf(customer)}</span>
                  <span className="block truncate text-[11.5px] text-ink-400">
                    {customer.phone ?? customer.email ?? "Контакты не указаны"}
                  </span>
                </span>
              </button>
            ))
          )}
        </div>
      ) : null}
    </div>
  );
}

function NewAppointmentForm({ preset, onClose }: { preset: NewAppointmentPreset | null; onClose: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const session = useAuthStore((state) => state.session);
  const openAppointment = useUiStore((state) => state.openAppointment);
  const timeZone = session?.tenant.timezone ?? "Europe/Moscow";
  const today = todayKey(timeZone);

  const { data: tenant } = useTenant();
  const { data: services = [], isLoading: servicesLoading } = useAllServices();
  const { employees, isLoading: employeesLoading, isAdmin, selfEmployeeId } = useEmployeesDirectory();
  const maxAdvanceDays = tenant?.max_advance_days ?? 60;
  const maxDate = addDaysKey(today, maxAdvanceDays);

  const presetCustomerQuery = useQuery({
    queryKey: ["customer", preset?.customerId ?? "none", "preset"],
    queryFn: () => customersApi.get(preset?.customerId as string),
    enabled: Boolean(preset?.customerId),
    staleTime: 60000,
  });

  const [customerId, setCustomerId] = useState(preset?.customerId ?? "");
  const [customerLabel, setCustomerLabel] = useState("");
  const customerName = customerLabel || (presetCustomerQuery.data ? fullNameOf(presetCustomerQuery.data) : "");

  const [serviceId, setServiceId] = useState(preset?.serviceId ?? "");
  const [employeeId, setEmployeeId] = useState(() => {
    if (preset?.employeeId) return preset.employeeId;
    if (!isAdmin && selfEmployeeId) return selfEmployeeId;
    return "";
  });
  const [dateKey, setDateKey] = useState(() => preset?.dateKey ?? (preset?.startsAt ? dateKeyOf(preset.startsAt, timeZone) : today));
  const [time, setTime] = useState(() => (preset?.startsAt ? timeLabelOf(preset.startsAt, timeZone) : ""));
  const [discountType, setDiscountType] = useState<DiscountType>("NONE");
  const [discountValue, setDiscountValue] = useState("0");
  const [clientComment, setClientComment] = useState("");
  const [internalNote, setInternalNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  const selectedService = services.find((service) => service.id === serviceId);

  const serviceOptions = useMemo(() => {
    return services
      .filter((service) => isAdmin || !selfEmployeeId || service.employee_ids.includes(selfEmployeeId))
      .map((service) => ({
        value: service.id,
        label: `${service.name} · ${formatMoney(service.price_minor, service.currency)} · ${service.duration_minutes} мин`,
      }));
  }, [services, isAdmin, selfEmployeeId]);

  const employeeOptions = useMemo(() => {
    return employees
      .filter((employee) => !selectedService || selectedService.employee_ids.includes(employee.id))
      .map((employee) => ({ value: employee.id, label: shortNameOf(employee) }));
  }, [employees, selectedService]);

  const availabilityQuery = useQuery({
    queryKey: ["availability", serviceId, employeeId, dateKey],
    queryFn: () => availabilityApi.slots({ service_id: serviceId, employee_id: employeeId, date_from: dateKey, date_to: dateKey }),
    enabled: Boolean(serviceId && employeeId && dateKey),
    staleTime: 5000,
  });

  const slotTimes = useMemo(() => {
    const day = availabilityQuery.data?.days[0];
    return (day?.slots ?? []).map((slot) => timeLabelOf(slot.start_at, timeZone));
  }, [availabilityQuery.data, timeZone]);

  const effectiveTime = time && slotTimes.includes(time) ? time : "";

  const discountPreview = useMemo(() => {
    const base = selectedService?.price_minor ?? 0;
    if (discountType === "NONE") return { amount: 0, total: base };
    if (discountType === "PERCENT") {
      const value = Math.max(0, Math.min(100, Math.floor(Number(discountValue.replace(",", ".")) || 0)));
      const amount = Math.floor((base * value) / 100);
      return { amount, total: base - amount };
    }
    const amount = Math.min(toMinor(discountValue), base);
    return { amount, total: base - amount };
  }, [discountType, discountValue, selectedService]);

  const endTimeLabel = useMemo(() => {
    if (!effectiveTime || !selectedService) return null;
    const [h, m] = effectiveTime.split(":").map(Number);
    const end = h * 60 + m + selectedService.duration_minutes;
    return `${String(Math.floor(end / 60)).padStart(2, "0")}:${String(end % 60).padStart(2, "0")}`;
  }, [effectiveTime, selectedService]);

  const invalidate = (appointmentId?: string) => {
    const keys: string[][] = [
      ["appointments"],
      ["appointment", "calendar"],
      ["payments"],
      ["customers"],
      ["customer"],
      ["me-notifications"],
      ["notifications"],
      ["availability"],
      ["dashboard"],
    ];
    if (appointmentId) {
      keys.push(["appointment", appointmentId], ["appointment-events", appointmentId], ["appointment-payments", appointmentId]);
    }
    keys.forEach((queryKey) => void qc.invalidateQueries({ queryKey }));
  };

  const createMutation = useMutation({
    mutationFn: (payload: AppointmentCreateInput) => appointmentsApi.create(payload),
    onSuccess: (created) => {
      toast.success("Запись создана", `${formatDateTime(created.starts_at, timeZone)} · ${created.service_name}`);
      invalidate(created.id);
      onClose();
      openAppointment(created.id);
    },
    onError: (err) => {
      setError(errorMessage(err));
      setFieldErrors({
        customer_id: fieldErrorFrom(err, "customer_id") ?? "",
        service_id: fieldErrorFrom(err, "service_id") ?? "",
        employee_id: fieldErrorFrom(err, "employee_id") ?? "",
        starts_at: fieldErrorFrom(err, "starts_at") ?? "",
        "discount.value": fieldErrorFrom(err, "discount.value") ?? fieldErrorFrom(err, "discount") ?? "",
      });
      if (err instanceof ApiError && err.status === 409) {
        void qc.invalidateQueries({ queryKey: ["availability"] });
      }
    },
  });

  const submit = () => {
    setError(null);
    const errors: Record<string, string> = {};
    if (!customerId) errors.customer_id = "Выберите клиента";
    if (!serviceId) errors.service_id = "Выберите услугу";
    if (!employeeId) errors.employee_id = "Выберите специалиста";
    if (!dateKey) errors.starts_at = "Укажите дату";
    else if (!effectiveTime) errors.starts_at = availabilityQuery.isFetching ? "Дождитесь загрузки свободного времени" : "Выберите свободное время";

    let discount: { type: DiscountType; value: number } | undefined;
    if (discountType === "PERCENT") {
      const value = Number(discountValue.replace(",", "."));
      if (!Number.isFinite(value) || !Number.isInteger(value) || value < 0 || value > 100) {
        errors["discount.value"] = "Процент скидки — целое число от 0 до 100";
      } else if (value > 0) discount = { type: "PERCENT", value };
    } else if (discountType === "FIXED") {
      const minor = toMinor(discountValue);
      const base = selectedService?.price_minor ?? 0;
      if (minor > base) errors["discount.value"] = `Скидка не может превышать стоимость услуги (${formatMoney(base, selectedService?.currency ?? "RUB")})`;
      else if (minor > 0) discount = { type: "FIXED", value: minor };
    }
    setFieldErrors(errors);
    if (Object.keys(errors).length > 0) return;

    createMutation.mutate({
      customer_id: customerId,
      service_id: serviceId,
      employee_id: employeeId,
      starts_at: zonedToUtcIso(dateKey, effectiveTime, timeZone),
      client_comment: clientComment.trim() || null,
      internal_note: internalNote.trim() || null,
      ...(discount ? { discount } : {}),
    });
  };

  const currency = selectedService?.currency ?? session?.tenant.currency ?? "RUB";

  return (
    <Modal
      open
      onOpenChange={(next) => !next && onClose()}
      title="Новая запись"
      description="Подберите клиента, услугу и свободное время — запись сразу появится в расписании."
      size="lg"
      footer={
        <>
          <Button variant="outline" onClick={onClose} disabled={createMutation.isPending}>
            Отмена
          </Button>
          <Button variant="primary" loading={createMutation.isPending} onClick={submit} icon={<Check className="h-4 w-4" />}>
            Создать запись
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <CustomerPicker
          value={customerId}
          label={customerName}
          error={fieldErrors.customer_id || undefined}
          onChange={(id, label) => {
            setCustomerId(id);
            setCustomerLabel(label);
            setFieldErrors((prev) => ({ ...prev, customer_id: "" }));
          }}
        />

        <Select
          label="Услуга"
          required
          value={serviceId}
          disabled={servicesLoading}
          placeholder={servicesLoading ? "Загружаем услуги…" : "Выберите услугу"}
          error={fieldErrors.service_id || undefined}
          options={serviceOptions}
          onChange={(event) => {
            const nextId = event.target.value;
            setServiceId(nextId);
            setFieldErrors((prev) => ({ ...prev, service_id: "" }));
            const nextService = services.find((service) => service.id === nextId);
            if (nextService && employeeId && !nextService.employee_ids.includes(employeeId)) {
              const compatible = employees.filter((employee) => nextService.employee_ids.includes(employee.id));
              setEmployeeId(compatible.length === 1 ? compatible[0].id : "");
            }
          }}
        />

        <FormRow>
          <Select
            label="Специалист"
            required
            value={employeeId}
            disabled={employeesLoading || !isAdmin}
            placeholder={employeesLoading ? "Загружаем…" : "Выберите специалиста"}
            error={fieldErrors.employee_id || undefined}
            options={employeeOptions}
            onChange={(event) => {
              setEmployeeId(event.target.value);
              setFieldErrors((prev) => ({ ...prev, employee_id: "" }));
            }}
            hint={
              selectedService && employeeOptions.length === 0
                ? "За выбранной услугой не закреплён ни один специалист."
                : undefined
            }
          />
          <Input
            label="Дата"
            type="date"
            required
            min={today}
            max={maxDate}
            value={dateKey}
            error={fieldErrors.starts_at && !effectiveTime ? undefined : fieldErrors.starts_at || undefined}
            leading={<CalendarDays className="h-4 w-4" />}
            onChange={(event) => {
              setDateKey(event.target.value);
              setTime("");
              setFieldErrors((prev) => ({ ...prev, starts_at: "" }));
            }}
            hint={dateKey ? formatDateKey(dateKey) : undefined}
          />
        </FormRow>

        <div>
          <div className="mb-1.5 flex items-center justify-between gap-2">
            <span className="field-label mb-0">
              Свободное время <span className="text-rose-500">*</span>
            </span>
            {effectiveTime ? <span className="text-[12px] font-semibold text-brand-700">Выбрано: {effectiveTime}</span> : null}
          </div>
          {!serviceId || !employeeId ? (
            <p className="rounded-xl border border-dashed border-ink-950/10 bg-ink-50/50 px-3.5 py-3 text-[12.5px] text-ink-500">
              Сначала выберите услугу и специалиста — мы покажем их свободное время на выбранную дату.
            </p>
          ) : availabilityQuery.isLoading || availabilityQuery.isFetching ? (
            <div className="grid grid-cols-4 gap-2 sm:grid-cols-5">
              {Array.from({ length: 10 }).map((_, index) => (
                <div key={index} className="h-10 animate-pulse rounded-xl bg-ink-100" />
              ))}
            </div>
          ) : availabilityQuery.isError ? (
            <p className="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-3 text-[12.5px] font-medium text-rose-700">
              {errorMessage(availabilityQuery.error)}
            </p>
          ) : slotTimes.length === 0 ? (
            <div className="rounded-xl border border-dashed border-ink-950/10 bg-ink-50/50 px-3.5 py-3 text-[12.5px] leading-relaxed text-ink-500">
              На {formatDateKey(dateKey)} свободного времени нет. Попробуйте выбрать другую дату или другого специалиста.
            </div>
          ) : (
            <>
              <div className="grid max-h-48 grid-cols-4 gap-2 overflow-y-auto scrollbar-thin p-0.5 sm:grid-cols-5">
                {slotTimes.map((slot) => {
                  const selected = effectiveTime === slot;
                  return (
                    <button
                      key={slot}
                      type="button"
                      onClick={() => {
                        setTime(slot);
                        setFieldErrors((prev) => ({ ...prev, starts_at: "" }));
                      }}
                      className={cn(
                        "h-10 rounded-xl border text-[13px] font-bold transition",
                        selected
                          ? "border-brand-600 bg-brand-600 text-white shadow-sm"
                          : "border-ink-950/10 bg-white text-ink-800 hover:border-brand-400 hover:bg-brand-50",
                      )}
                    >
                      {slot}
                    </button>
                  );
                })}
              </div>
              {time && !effectiveTime ? (
                <p className="mt-2 text-xs font-medium text-amber-700">
                  Время {time} на {formatDateKey(dateKey)} недоступно — выберите слот из списка.
                </p>
              ) : null}
            </>
          )}
          {fieldErrors.starts_at ? <p className="mt-1.5 text-xs font-medium text-rose-600">{fieldErrors.starts_at}</p> : null}
        </div>

        <FormRow>
          <Select
            label="Скидка"
            value={discountType}
            onChange={(event) => {
              const next = event.target.value as DiscountType;
              setDiscountType(next);
              setDiscountValue(next === "PERCENT" ? "0" : next === "FIXED" ? "0" : "0");
            }}
            options={[
              { value: "NONE", label: DISCOUNT_TYPE_LABEL.NONE },
              { value: "PERCENT", label: DISCOUNT_TYPE_LABEL.PERCENT },
              { value: "FIXED", label: DISCOUNT_TYPE_LABEL.FIXED },
            ]}
          />
          {discountType !== "NONE" ? (
            <Input
              label={discountType === "PERCENT" ? "Процент скидки" : `Сумма скидки, ${currency === "RUB" ? "₽" : currency}`}
              inputMode="decimal"
              value={discountValue}
              error={fieldErrors["discount.value"] || undefined}
              onChange={(event) => setDiscountValue(event.target.value)}
            />
          ) : (
            <div className="flex items-end pb-1.5">
              <p className="text-[12.5px] text-ink-500">
                {selectedService ? `Стоимость услуги: ${formatMoney(selectedService.price_minor, currency)}` : "Скидка не применяется"}
              </p>
            </div>
          )}
        </FormRow>

        <FormRow>
          <Textarea
            label="Комментарий клиента"
            placeholder="Пожелания, особенности здоровья, вопросы"
            value={clientComment}
            maxLength={2000}
            onChange={(event) => setClientComment(event.target.value)}
          />
          <Textarea
            label="Внутренняя заметка"
            placeholder="Видна только сотрудникам"
            value={internalNote}
            maxLength={5000}
            onChange={(event) => setInternalNote(event.target.value)}
          />
        </FormRow>

        {selectedService ? (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl bg-ink-950 px-4 py-3 text-white">
            <div className="flex items-center gap-2.5">
              <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-white/10">
                <UserRound className="h-4 w-4" />
              </span>
              <div className="leading-tight">
                <p className="text-[12.5px] font-bold">{selectedService.name}</p>
                <p className="text-[11.5px] text-white/50">
                  {selectedService.duration_minutes} мин
                  {effectiveTime && endTimeLabel ? ` · ${effectiveTime}–${endTimeLabel}` : ""}
                </p>
              </div>
            </div>
            <div className="text-right leading-tight">
              {discountPreview.amount > 0 ? (
                <p className="text-[11.5px] text-white/50 line-through">{formatMoney(selectedService.price_minor, currency)}</p>
              ) : null}
              <p className="text-[16px] font-extrabold">{formatMoney(discountPreview.total, currency)}</p>
            </div>
          </div>
        ) : null}

        {error ? <FormError>{error}</FormError> : null}
        {effectiveTime && selectedService ? (
          <p className="text-[12px] text-ink-400">
            Клиент получит уведомление о записи, а сотрудникам придёт уведомление в приложении. {pluralize(selectedService.buffer_after_minutes, "мин", "мин", "мин")} перерыва после визита зарезервированы в расписании.
          </p>
        ) : null}
      </div>
    </Modal>
  );
}

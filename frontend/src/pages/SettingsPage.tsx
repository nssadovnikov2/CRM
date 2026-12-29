import { useState, type FormEvent } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Building2, Clock3, Globe2, Info, RotateCcw, Save, SlidersHorizontal, Wallet } from "lucide-react";
import { IS_DEMO, tenantApi } from "@/api";
import { errorMessage, fieldErrorFrom } from "@/api/errors";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { FormError, FormRow, Input, Select, Textarea } from "@/components/ui/Form";
import { Button } from "@/components/ui/Button";
import { EmptyState, Spinner } from "@/components/ui/Misc";
import { resetDemoState } from "@/demo/engine";
import { useTenant } from "@/hooks/useCommon";
import { formatDate } from "@/lib/datetime";
import { useToast } from "@/lib/toast";
import { sanitizePhoneInput } from "@/lib/utils";
import { useAuthStore } from "@/store/auth";
import type { TenantRead, TenantUpdateInput } from "@/types/api";

const TIMEZONE_OPTIONS: Array<{ value: string; label: string }> = [
  { value: "Europe/Kaliningrad", label: "Калининград (UTC+2)" },
  { value: "Europe/Moscow", label: "Москва (UTC+3)" },
  { value: "Europe/Samara", label: "Самара (UTC+4)" },
  { value: "Asia/Yekaterinburg", label: "Екатеринбург (UTC+5)" },
  { value: "Asia/Omsk", label: "Омск (UTC+6)" },
  { value: "Asia/Novosibirsk", label: "Новосибирск (UTC+7)" },
  { value: "Asia/Krasnoyarsk", label: "Красноярск (UTC+7)" },
  { value: "Asia/Irkutsk", label: "Иркутск (UTC+8)" },
  { value: "Asia/Yakutsk", label: "Якутск (UTC+9)" },
  { value: "Asia/Vladivostok", label: "Владивосток (UTC+10)" },
  { value: "Asia/Magadan", label: "Магадан (UTC+11)" },
  { value: "Asia/Kamchatka", label: "Петропавловск-Камчатский (UTC+12)" },
  { value: "Europe/Minsk", label: "Минск (UTC+3)" },
  { value: "Asia/Almaty", label: "Алматы (UTC+5)" },
  { value: "Asia/Tbilisi", label: "Тбилиси (UTC+4)" },
  { value: "Asia/Yerevan", label: "Ереван (UTC+4)" },
  { value: "Europe/Belgrade", label: "Белград (UTC+1)" },
  { value: "Europe/Limassol", label: "Лимасол (UTC+2)" },
  { value: "Asia/Dubai", label: "Дубай (UTC+4)" },
];

const CURRENCY_OPTIONS: Array<{ value: string; label: string }> = [
  { value: "RUB", label: "RUB — Российский рубль" },
  { value: "BYN", label: "BYN — Белорусский рубль" },
  { value: "KZT", label: "KZT — Казахстанский тенге" },
  { value: "USD", label: "USD — Доллар США" },
  { value: "EUR", label: "EUR — Евро" },
  { value: "GEL", label: "GEL — Грузинский лари" },
  { value: "AED", label: "AED — Дирхам ОАЭ" },
];

const SLOT_STEP_OPTIONS = [5, 10, 15, 20, 30, 60].map((value) => ({ value: String(value), label: `${value} мин` }));

export function SettingsPage() {
  const query = useTenant();

  if (query.isLoading && !query.data) {
    return (
      <div className="surface flex items-center justify-center py-24">
        <Spinner className="h-6 w-6" />
      </div>
    );
  }
  if (query.isError || !query.data) {
    return (
      <div className="surface">
        <EmptyState
          icon={<SlidersHorizontal className="h-5 w-5" />}
          title="Не удалось загрузить настройки"
          description={errorMessage(query.error)}
          action={<Button variant="outline" onClick={() => void query.refetch()}>Повторить</Button>}
        />
      </div>
    );
  }

  return <SettingsForm tenant={query.data} />;
}

function SettingsForm({ tenant }: { tenant: TenantRead }) {
  const qc = useQueryClient();
  const toast = useToast();
  const setSession = useAuthStore((state) => state.setSession);
  const session = useAuthStore((state) => state.session);

  const [name, setName] = useState(tenant.name);
  const [description, setDescription] = useState(tenant.description ?? "");
  const [contactEmail, setContactEmail] = useState(tenant.contact_email ?? "");
  const [contactPhone, setContactPhone] = useState(tenant.contact_phone ?? "");
  const [address, setAddress] = useState(tenant.address ?? "");
  const [timezone, setTimezone] = useState(tenant.timezone);
  const [currency, setCurrency] = useState(tenant.currency);
  const [slotStep, setSlotStep] = useState(String(tenant.slot_step_minutes));
  const [minLead, setMinLead] = useState(String(tenant.min_lead_minutes));
  const [maxAdvance, setMaxAdvance] = useState(String(tenant.max_advance_days));
  const [reminderHours, setReminderHours] = useState(String(tenant.reminder_hours_before));
  const [cutoffHours, setCutoffHours] = useState(String(tenant.cancellation_cutoff_hours));
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [resetOpen, setResetOpen] = useState(false);
  const [resetting, setResetting] = useState(false);

  const timezoneOptions = TIMEZONE_OPTIONS.some((option) => option.value === timezone)
    ? TIMEZONE_OPTIONS
    : [{ value: timezone, label: timezone }, ...TIMEZONE_OPTIONS];
  const currencyOptions = CURRENCY_OPTIONS.some((option) => option.value === currency)
    ? CURRENCY_OPTIONS
    : [{ value: currency, label: currency }, ...CURRENCY_OPTIONS];

  const mutation = useMutation({
    mutationFn: (payload: TenantUpdateInput) => tenantApi.update(payload),
    onSuccess: (updated) => {
      toast.success("Настройки сохранены", "Изменения применены для всей организации");
      setError(null);
      setFieldErrors({});
      void qc.invalidateQueries({ queryKey: ["tenant"] });
      void qc.invalidateQueries({ queryKey: ["services"] });
      void qc.invalidateQueries({ queryKey: ["availability"] });
      if (session) {
        setSession({
          ...session,
          tenant: {
            ...session.tenant,
            name: updated.name,
            slug: updated.slug,
            timezone: updated.timezone,
            currency: updated.currency,
          },
        });
      }
    },
    onError: (err) => {
      setError(errorMessage(err));
      const paths = [
        "name",
        "description",
        "contact_email",
        "contact_phone",
        "address",
        "timezone",
        "currency",
        "slot_step_minutes",
        "min_lead_minutes",
        "max_advance_days",
        "reminder_hours_before",
        "cancellation_cutoff_hours",
      ];
      const next: Record<string, string> = {};
      for (const path of paths) {
        const message = fieldErrorFrom(err, path);
        if (message) next[path] = message;
      }
      setFieldErrors(next);
    },
  });

  const submit = (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    const errors: Record<string, string> = {};
    if (!name.trim()) errors.name = "Укажите название организации";
    else if (name.trim().length > 160) errors.name = "Не более 160 символов";
    if (description.trim().length > 2000) errors.description = "Не более 2000 символов";
    if (address.trim().length > 500) errors.address = "Не более 500 символов";
    if (contactPhone.trim().length > 32) errors.contact_phone = "Не более 32 символов";
    if (contactEmail.trim() && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(contactEmail.trim())) {
      errors.contact_email = "Некорректный email";
    }
    const numericRules: Array<[string, string, number, number, string]> = [
      ["slot_step_minutes", slotStep, 5, 240, "Целое число от 5 до 240 минут"],
      ["min_lead_minutes", minLead, 0, 10080, "Целое число от 0 до 10 080 минут"],
      ["max_advance_days", maxAdvance, 1, 365, "Целое число от 1 до 365 дней"],
      ["reminder_hours_before", reminderHours, 1, 168, "Целое число от 1 до 168 часов"],
      ["cancellation_cutoff_hours", cutoffHours, 0, 168, "Целое число от 0 до 168 часов"],
    ];
    const numbers: Record<string, number> = {};
    for (const [field, raw, min, max, message] of numericRules) {
      const value = Number(raw);
      if (!Number.isInteger(value) || value < min || value > max) errors[field] = message;
      else numbers[field] = value;
    }
    setFieldErrors(errors);
    if (Object.keys(errors).length > 0) return;

    mutation.mutate({
      name: name.trim(),
      description: description.trim() || null,
      contact_email: contactEmail.trim() || null,
      contact_phone: contactPhone.trim() || null,
      address: address.trim() || null,
      timezone,
      currency,
      slot_step_minutes: numbers.slot_step_minutes,
      min_lead_minutes: numbers.min_lead_minutes,
      max_advance_days: numbers.max_advance_days,
      reminder_hours_before: numbers.reminder_hours_before,
      cancellation_cutoff_hours: numbers.cancellation_cutoff_hours,
    });
  };

  const handleResetDemo = () => {
    setResetting(true);
    try {
      resetDemoState();
      qc.clear();
      setResetOpen(false);
      window.location.assign(`${import.meta.env.BASE_URL}`);
    } finally {
      setResetting(false);
    }
  };

  return (
    <form onSubmit={submit} className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_320px]" noValidate>
      <div className="min-w-0 space-y-5">
        <section className="surface p-4 sm:p-5">
          <div className="flex items-start gap-3.5">
            <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-brand-50 text-brand-700">
              <Building2 className="h-[18px] w-[18px]" />
            </span>
            <div>
              <h2 className="text-[15px] font-extrabold tracking-tight text-ink-950">Организация</h2>
              <p className="mt-0.5 text-[12.5px] leading-snug text-ink-500">
                Название и контакты используются в интерфейсе, уведомлениях и шаблонах сообщений клиентам.
              </p>
            </div>
          </div>

          <div className="mt-5 space-y-4">
            <FormRow>
              <Input
                label="Название организации"
                required
                value={name}
                error={fieldErrors.name || undefined}
                onChange={(event) => setName(event.target.value)}
                placeholder="Например, Массажный кабинет «Баланс»"
              />
              <Input
                label="Контактный телефон"
                value={contactPhone}
                error={fieldErrors.contact_phone || undefined}
                onChange={(event) => setContactPhone(sanitizePhoneInput(event.target.value))}
                placeholder="+7 495 000-00-00"
                inputMode="tel"
              />
            </FormRow>
            <FormRow>
              <Input
                label="Контактный email"
                type="email"
                value={contactEmail}
                error={fieldErrors.contact_email || undefined}
                onChange={(event) => setContactEmail(event.target.value)}
                placeholder="hello@example.com"
              />
              <Input
                label="Адрес"
                value={address}
                error={fieldErrors.address || undefined}
                onChange={(event) => setAddress(event.target.value)}
                placeholder="Город, улица, дом"
              />
            </FormRow>
            <Textarea
              label="Описание"
              rows={3}
              value={description}
              error={fieldErrors.description || undefined}
              hint="Коротко о кабинете — видно в карточке организации"
              onChange={(event) => setDescription(event.target.value)}
              placeholder="Например, авторский массаж и восстановительные программы в центре города"
            />
          </div>
        </section>

        <section className="surface p-4 sm:p-5">
          <div className="flex items-start gap-3.5">
            <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-sky-50 text-sky-700">
              <Globe2 className="h-[18px] w-[18px]" />
            </span>
            <div>
              <h2 className="text-[15px] font-extrabold tracking-tight text-ink-950">Часовой пояс и валюта</h2>
              <p className="mt-0.5 text-[12.5px] leading-snug text-ink-500">
                Расписание, слоты и время в уведомлениях считаются в часовом поясе организации.
              </p>
            </div>
          </div>
          <FormRow className="mt-5">
            <Select
              label="Часовой пояс"
              value={timezone}
              error={fieldErrors.timezone || undefined}
              options={timezoneOptions}
              onChange={(event) => setTimezone(event.target.value)}
            />
            <Select
              label="Валюта"
              value={currency}
              error={fieldErrors.currency || undefined}
              hint="Код ISO 4217. Влияет на отображение цен и оплат"
              options={currencyOptions}
              onChange={(event) => setCurrency(event.target.value)}
            />
          </FormRow>
        </section>

        <section className="surface p-4 sm:p-5">
          <div className="flex items-start gap-3.5">
            <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-violet-50 text-violet-700">
              <Clock3 className="h-[18px] w-[18px]" />
            </span>
            <div>
              <h2 className="text-[15px] font-extrabold tracking-tight text-ink-950">Правила записи</h2>
              <p className="mt-0.5 text-[12.5px] leading-snug text-ink-500">
                Как рассчитываются свободные слоты, насколько заранее можно записаться и когда отправляются напоминания.
              </p>
            </div>
          </div>

          <div className="mt-5 space-y-4">
            <FormRow>
              <Select
                label="Шаг слотов"
                value={slotStep}
                error={fieldErrors.slot_step_minutes || undefined}
                hint="С каким интервалом показывать время начала записи"
                options={SLOT_STEP_OPTIONS.some((option) => option.value === slotStep) ? SLOT_STEP_OPTIONS : [{ value: slotStep, label: `${slotStep} мин` }, ...SLOT_STEP_OPTIONS]}
                onChange={(event) => setSlotStep(event.target.value)}
              />
              <Input
                label="Минимальное время до записи, мин"
                required
                type="number"
                min={0}
                max={10080}
                step={5}
                value={minLead}
                error={fieldErrors.min_lead_minutes || undefined}
                hint="Например, 60 — записаться можно не раньше чем за час"
                onChange={(event) => setMinLead(event.target.value)}
              />
            </FormRow>
            <FormRow>
              <Input
                label="Горизонт записи, дней"
                required
                type="number"
                min={1}
                max={365}
                step={1}
                value={maxAdvance}
                error={fieldErrors.max_advance_days || undefined}
                hint="На сколько дней вперёд открыто расписание"
                onChange={(event) => setMaxAdvance(event.target.value)}
              />
              <Input
                label="Напоминание за, часов"
                required
                type="number"
                min={1}
                max={168}
                step={1}
                value={reminderHours}
                error={fieldErrors.reminder_hours_before || undefined}
                hint="За сколько часов до визита отправить напоминание"
                onChange={(event) => setReminderHours(event.target.value)}
              />
            </FormRow>
            <FormRow>
              <Input
                label="Дедлайн отмены, часов"
                required
                type="number"
                min={0}
                max={168}
                step={1}
                value={cutoffHours}
                error={fieldErrors.cancellation_cutoff_hours || undefined}
                hint="Минимум часов до начала, когда клиент может отменить запись"
                onChange={(event) => setCutoffHours(event.target.value)}
              />
              <div className="hidden sm:block" />
            </FormRow>
          </div>
        </section>

        {error ? <FormError>{error}</FormError> : null}

        <div className="sticky bottom-20 z-10 flex flex-col-reverse gap-2 rounded-2xl border border-ink-950/[0.07] bg-white/95 p-3 shadow-pop backdrop-blur sm:flex-row sm:items-center sm:justify-between lg:bottom-4">
          <p className="px-1 text-[12px] leading-snug text-ink-400">
            Изменения применяются ко всей организации и сохраняются в журнале аудита.
          </p>
          <Button type="submit" variant="primary" icon={<Save className="h-4 w-4" />} loading={mutation.isPending}>
            Сохранить настройки
          </Button>
        </div>
      </div>

      <aside className="space-y-4">
        <section className="surface p-4 sm:p-5">
          <h2 className="flex items-center gap-2 text-[14px] font-extrabold tracking-tight text-ink-950">
            <Info className="h-4 w-4 text-ink-400" />
            О рабочем пространстве
          </h2>
          <dl className="mt-3.5 space-y-3 text-[12.5px]">
            <div className="flex items-start justify-between gap-3">
              <dt className="text-ink-500">Код организации</dt>
              <dd className="rounded-lg bg-ink-50 px-2 py-0.5 font-mono text-[11.5px] font-semibold text-ink-800">{tenant.slug}</dd>
            </div>
            <div className="flex items-start justify-between gap-3">
              <dt className="text-ink-500">Валюта расчётов</dt>
              <dd className="font-bold text-ink-900">{tenant.currency}</dd>
            </div>
            <div className="flex items-start justify-between gap-3">
              <dt className="text-ink-500">Часовой пояс</dt>
              <dd className="text-right font-semibold text-ink-800">{tenant.timezone}</dd>
            </div>
            <div className="flex items-start justify-between gap-3">
              <dt className="text-ink-500">Создано</dt>
              <dd className="font-semibold text-ink-800">{formatDate(tenant.created_at, tenant.timezone)}</dd>
            </div>
            <div className="flex items-start justify-between gap-3">
              <dt className="text-ink-500">Статус</dt>
              <dd className="font-semibold text-brand-700">{tenant.is_active ? "Активна" : "Отключена"}</dd>
            </div>
          </dl>
        </section>

        <section className="rounded-2xl border border-ink-950/[0.07] bg-ink-50/60 p-4">
          <div className="flex items-start gap-3">
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-white text-ink-500">
              <Wallet className="h-4 w-4" />
            </span>
            <div>
              <p className="text-[13px] font-extrabold text-ink-900">Цены и оплаты</p>
              <p className="mt-1 text-[12px] leading-relaxed text-ink-500">
                Стоимость услуг задаётся в разделе «Услуги», а оплаты и возвраты оформляются в карточке записи. Смена валюты меняет подписи на экранах.
              </p>
            </div>
          </div>
        </section>

        {IS_DEMO ? (
          <section className="rounded-2xl border border-rose-200/70 bg-rose-50/50 p-4">
            <div className="flex items-start gap-3">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-white text-rose-600">
                <RotateCcw className="h-4 w-4" />
              </span>
              <div className="min-w-0">
                <p className="text-[13px] font-extrabold text-rose-900">Демо-режим</p>
                <p className="mt-1 text-[12px] leading-relaxed text-rose-900/70">
                  Данные хранятся только в вашем браузере. Сброс вернёт исходные записи, клиентов, услуги и настройки.
                </p>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="mt-3 border-rose-200 bg-white text-rose-700 hover:border-rose-300 hover:bg-rose-50"
                  icon={<RotateCcw className="h-3.5 w-3.5" />}
                  onClick={() => setResetOpen(true)}
                >
                  Сбросить демо-данные
                </Button>
              </div>
            </div>
          </section>
        ) : null}
      </aside>

      <ConfirmDialog
        open={resetOpen}
        onOpenChange={setResetOpen}
        title="Сбросить демо-данные?"
        description="Все изменения, сделанные в демо-режиме, будут удалены. Вы вернётесь на экран входа."
        confirmLabel="Сбросить и выйти"
        tone="danger"
        loading={resetting}
        onConfirm={handleResetDemo}
      />
    </form>
  );
}

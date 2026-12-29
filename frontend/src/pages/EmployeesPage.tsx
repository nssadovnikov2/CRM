import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Briefcase,
  CalendarDays,
  Check,
  Clock,
  KeyRound,
  Mail,
  Pencil,
  Phone,
  Plus,
  Save,
  Search,
  ShieldCheck,
  Trash2,
  UserPlus,
  Users,
  X,
} from "lucide-react";
import { catalogApi, employeesApi, usersApi } from "@/api";
import { fetchAllPages } from "@/api/pagination";
import { errorMessage, fieldErrorFrom } from "@/api/errors";
import { Button, IconButton } from "@/components/ui/Button";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { FormError, FormRow, Input, Select, Textarea } from "@/components/ui/Form";
import { Avatar, Badge, EmptyState, Segmented, Spinner } from "@/components/ui/Misc";
import { Drawer, Modal } from "@/components/ui/Modal";
import { useAllServices, useDebounced } from "@/hooks/useCommon";
import { formatDateTime } from "@/lib/datetime";
import { EMPLOYEE_STATUS_LABEL, ROLE_LABEL, SPECIALIZATION_SUGGESTIONS } from "@/lib/labels";
import { fullNameOf } from "@/lib/people";
import { minutesOfTime } from "@/lib/schedule";
import { useToast } from "@/lib/toast";
import { cn, formatMoney, formatPhone, sanitizePhoneInput } from "@/lib/utils";
import { useAuthStore } from "@/store/auth";
import type { Employee, EmployeeDetail, EmployeeInput, TenantUser, TimeOff } from "@/types/api";

const STATUS_OPTIONS = (Object.keys(EMPLOYEE_STATUS_LABEL) as Array<Employee["status"]>).map((value) => ({
  value,
  label: EMPLOYEE_STATUS_LABEL[value],
}));
const COLOR_PRESETS = ["#0F8460", "#2563EB", "#7C3AED", "#DB2777", "#EA580C", "#CA8A04", "#0891B2", "#475569"];
const WEEKDAYS = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"];

export function EmployeesPage() {
  const qc = useQueryClient();
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const debouncedQ = useDebounced(q, 300);
  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<Employee | null>(null);
  const [activeId, setActiveId] = useState<string | null>(null);

  const query = useQuery({
    queryKey: ["employees", "list", { q: debouncedQ, status }],
    queryFn: () =>
      fetchAllPages<Employee>((page, pageSize) =>
        employeesApi.list({ q: debouncedQ || undefined, status: status || undefined, page, page_size: pageSize }),
      ),
    placeholderData: (previous) => previous,
  });

  const servicesQuery = useAllServices(true);
  const serviceNames = useMemo(() => new Map((servicesQuery.data ?? []).map((service) => [service.id, service.name])), [servicesQuery.data]);

  const items = query.data ?? [];
  const filtered = useMemo(
    () => (status ? items.filter((item) => item.status === status) : items),
    [items, status],
  );

  return (
    <div className="space-y-4">
      <div className="surface flex flex-col gap-3 p-3.5 sm:p-4 lg:flex-row lg:items-center lg:justify-between">
        <div className="flex flex-1 flex-col gap-3 sm:flex-row sm:items-center">
          <Input
            placeholder="Поиск по имени, телефону, email…"
            leading={<Search className="h-4 w-4" />}
            value={q}
            onChange={(event) => setQ(event.target.value)}
            wrapperClassName="flex-1"
            trailing={
              q ? (
                <button type="button" aria-label="Очистить поиск" onClick={() => setQ("")} className="flex h-8 w-8 items-center justify-center rounded-lg text-ink-400 hover:bg-ink-50">
                  <X className="h-4 w-4" />
                </button>
              ) : undefined
            }
          />
          <Select
            value={status}
            onChange={(event) => setStatus(event.target.value)}
            options={[{ value: "", label: "Все статусы" }, ...STATUS_OPTIONS]}
            wrapperClassName="sm:w-[180px]"
          />
        </div>
        <Button
          variant="secondary"
          icon={<UserPlus className="h-4 w-4" />}
          onClick={() => {
            setEditing(null);
            setFormOpen(true);
          }}
        >
          Добавить специалиста
        </Button>
      </div>

      {query.isLoading && !query.data ? (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {Array.from({ length: 4 }).map((_, index) => (
            <div key={index} className="surface h-[200px] animate-pulse" />
          ))}
        </div>
      ) : query.isError ? (
        <div className="surface">
          <EmptyState
            icon={<Users className="h-5 w-5" />}
            title="Не удалось загрузить специалистов"
            description={errorMessage(query.error)}
            action={<Button variant="outline" onClick={() => void query.refetch()}>Повторить</Button>}
          />
        </div>
      ) : filtered.length === 0 ? (
        <div className="surface">
          <EmptyState
            icon={<Users className="h-5 w-5" />}
            title={q || status ? "Специалисты не найдены" : "Специалистов пока нет"}
            description={q || status ? "Измените запрос или фильтр статуса." : "Добавьте первого специалиста, настройте его услуги, расписание и доступ."}
            action={
              q || status ? (
                <Button variant="outline" onClick={() => { setQ(""); setStatus(""); }}>Сбросить фильтры</Button>
              ) : (
                <Button variant="secondary" icon={<Plus className="h-4 w-4" />} onClick={() => { setEditing(null); setFormOpen(true); }}>
                  Добавить специалиста
                </Button>
              )
            }
          />
        </div>
      ) : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {filtered.map((employee) => (
            <button
              key={employee.id}
              type="button"
              onClick={() => setActiveId(employee.id)}
              className="surface group flex flex-col p-4 text-left transition hover:-translate-y-0.5 hover:border-brand-200 hover:shadow-pop sm:p-5"
            >
              <div className="flex items-start gap-3.5">
                <Avatar last={employee.last_name} first={employee.first_name} color={employee.color} size="lg" />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-[15.5px] font-extrabold tracking-tight text-ink-950">{fullNameOf(employee)}</p>
                  <div className="mt-1 flex flex-wrap items-center gap-1.5">
                    {employee.status === "ACTIVE" ? (
                      <Badge tone="brand">{EMPLOYEE_STATUS_LABEL[employee.status]}</Badge>
                    ) : employee.status === "DISMISSED" ? (
                      <Badge tone="rose">{EMPLOYEE_STATUS_LABEL[employee.status]}</Badge>
                    ) : (
                      <Badge>{EMPLOYEE_STATUS_LABEL[employee.status]}</Badge>
                    )}
                    {employee.email ? (
                      <span className="inline-flex items-center gap-1 truncate text-[11.5px] text-ink-400">
                        <Mail className="h-3 w-3" />
                        {employee.email}
                      </span>
                    ) : null}
                  </div>
                </div>
              </div>

              <div className="mt-3.5 flex flex-wrap gap-1.5">
                {employee.specializations.length === 0 ? (
                  <span className="text-[12px] text-ink-300">Специализация не указана</span>
                ) : (
                  employee.specializations.slice(0, 4).map((item) => (
                    <span key={item} className="rounded-full bg-ink-50 px-2 py-0.5 text-[11.5px] font-semibold text-ink-600">
                      {item}
                    </span>
                  ))
                )}
                {employee.specializations.length > 4 ? (
                  <span className="rounded-full bg-ink-50 px-2 py-0.5 text-[11.5px] font-semibold text-ink-400">+{employee.specializations.length - 4}</span>
                ) : null}
              </div>

              <div className="mt-4 flex items-center justify-between gap-2 border-t border-ink-950/[0.06] pt-3.5 text-[12.5px]">
                <span className="inline-flex items-center gap-1.5 text-ink-500">
                  <Briefcase className="h-3.5 w-3.5 text-ink-400" />
                  {employee.service_ids.length === 0 ? "Услуги не назначены" : `Услуг: ${employee.service_ids.length}`}
                </span>
                <span className="inline-flex items-center gap-1 font-semibold text-brand-700 opacity-0 transition group-hover:opacity-100">
                  Открыть
                </span>
              </div>
              {employee.service_ids.length > 0 ? (
                <p className="mt-2 line-clamp-2 text-[12px] leading-snug text-ink-400">
                  {employee.service_ids
                    .slice(0, 3)
                    .map((id) => serviceNames.get(id))
                    .filter(Boolean)
                    .join(" · ")}
                </p>
              ) : null}
            </button>
          ))}
        </div>
      )}

      <EmployeeFormModal
        open={formOpen}
        employee={editing}
        onClose={() => setFormOpen(false)}
        onSaved={(employee) => {
          setFormOpen(false);
          setEditing(null);
          void qc.invalidateQueries({ queryKey: ["employees"] });
          if (employee) setActiveId(employee.id);
        }}
      />

      {activeId ? (
        <EmployeeDrawer
          key={activeId}
          id={activeId}
          onClose={() => setActiveId(null)}
          onEdit={(employee) => {
            setEditing(employee);
            setFormOpen(true);
          }}
        />
      ) : null}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Create / edit form
// ---------------------------------------------------------------------------

function EmployeeFormModal({
  open,
  employee,
  onClose,
  onSaved,
}: {
  open: boolean;
  employee: Employee | null;
  onClose: () => void;
  onSaved: (employee: EmployeeDetail | null) => void;
}) {
  const qc = useQueryClient();
  const toast = useToast();
  const isEdit = Boolean(employee);

  const [lastName, setLastName] = useState("");
  const [firstName, setFirstName] = useState("");
  const [middleName, setMiddleName] = useState("");
  const [phone, setPhone] = useState("");
  const [email, setEmail] = useState("");
  const [specializations, setSpecializations] = useState<string[]>([]);
  const [specializationInput, setSpecializationInput] = useState("");
  const [bio, setBio] = useState("");
  const [color, setColor] = useState(COLOR_PRESETS[0]);
  const [status, setStatus] = useState<Employee["status"]>("ACTIVE");
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [initializedFor, setInitializedFor] = useState<string | null>(null);

  const key = employee?.id ?? (open ? "new" : null);
  if (open && initializedFor !== key) {
    setInitializedFor(key);
    setLastName(employee?.last_name ?? "");
    setFirstName(employee?.first_name ?? "");
    setMiddleName(employee?.middle_name ?? "");
    setPhone(employee?.phone ?? "");
    setEmail(employee?.email ?? "");
    setSpecializations(employee?.specializations ?? []);
    setSpecializationInput("");
    setBio(employee?.bio ?? "");
    setColor(employee?.color ?? COLOR_PRESETS[0]);
    setStatus(employee?.status ?? "ACTIVE");
    setError(null);
    setFieldErrors({});
  }
  if (!open && initializedFor !== null) setInitializedFor(null);

  const addSpecialization = (value: string) => {
    const cleaned = value.trim().replace(/,$/, "").trim();
    if (!cleaned) return;
    setSpecializations((prev) => (prev.some((item) => item.toLowerCase() === cleaned.toLowerCase()) ? prev : [...prev, cleaned]));
    setSpecializationInput("");
  };

  const mutation = useMutation({
    mutationFn: (payload: EmployeeInput) => (employee ? employeesApi.update(employee.id, payload) : employeesApi.create(payload)),
    onSuccess: (saved) => {
      toast.success(employee ? "Профиль специалиста обновлён" : "Специалист добавлен", employee ? undefined : "Теперь назначьте ему услуги, расписание и доступ");
      void qc.invalidateQueries({ queryKey: ["employees"] });
      void qc.invalidateQueries({ queryKey: ["employee", saved.id] });
      onSaved(saved);
    },
    onError: (err) => {
      setError(errorMessage(err));
      setFieldErrors({
        last_name: fieldErrorFrom(err, "last_name") ?? "",
        first_name: fieldErrorFrom(err, "first_name") ?? "",
        email: fieldErrorFrom(err, "email") ?? "",
      });
    },
  });

  const submit = () => {
    setError(null);
    const errors: Record<string, string> = {};
    if (!lastName.trim()) errors.last_name = "Укажите фамилию";
    if (!firstName.trim()) errors.first_name = "Укажите имя";
    if (email.trim() && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) errors.email = "Некорректный email";
    setFieldErrors(errors);
    if (Object.keys(errors).length) return;
    mutation.mutate({
      last_name: lastName.trim(),
      first_name: firstName.trim(),
      middle_name: middleName.trim() || null,
      phone: phone.trim() || null,
      email: email.trim() || null,
      specializations,
      bio: bio.trim() || null,
      color,
      status,
    });
  };

  return (
    <Modal
      open={open}
      onOpenChange={(next) => !next && onClose()}
      title={isEdit ? "Редактировать специалиста" : "Новый специалист"}
      description={isEdit ? "Обновите профиль и статус работы." : "После создания назначьте услуги, расписание и учётную запись."}
      size="lg"
      footer={
        <>
          <Button variant="outline" onClick={onClose} disabled={mutation.isPending}>Отмена</Button>
          <Button variant="primary" loading={mutation.isPending} onClick={submit}>
            {isEdit ? "Сохранить" : "Добавить специалиста"}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <FormRow>
          <Input label="Фамилия" required value={lastName} error={fieldErrors.last_name || undefined} onChange={(event) => setLastName(event.target.value)} placeholder="Соколова" />
          <Input label="Имя" required value={firstName} error={fieldErrors.first_name || undefined} onChange={(event) => setFirstName(event.target.value)} placeholder="Елена" />
        </FormRow>
        <FormRow>
          <Input label="Отчество" value={middleName} onChange={(event) => setMiddleName(event.target.value)} placeholder="Андреевна" />
          <Select label="Статус" value={status} onChange={(event) => setStatus(event.target.value as Employee["status"])} options={STATUS_OPTIONS} />
        </FormRow>
        <FormRow>
          <Input label="Телефон" value={phone} onChange={(event) => setPhone(sanitizePhoneInput(event.target.value))} placeholder="+7 999 123-45-67" inputMode="tel" />
          <Input label="Email" type="email" value={email} error={fieldErrors.email || undefined} onChange={(event) => setEmail(event.target.value)} placeholder="master@example.com" />
        </FormRow>

        <div>
          <span className="field-label">Специализации</span>
          {specializations.length > 0 ? (
            <div className="mb-2 flex flex-wrap gap-1.5">
              {specializations.map((item) => (
                <span key={item} className="inline-flex items-center gap-1 rounded-full bg-brand-50 px-2.5 py-1 text-[12px] font-bold text-brand-800">
                  {item}
                  <button type="button" aria-label={`Убрать ${item}`} onClick={() => setSpecializations((prev) => prev.filter((value) => value !== item))} className="rounded-full hover:bg-brand-100">
                    <X className="h-3 w-3" />
                  </button>
                </span>
              ))}
            </div>
          ) : null}
          <div className="flex gap-2">
            <Input
              placeholder="Например, лечебный массаж — и нажмите Enter"
              value={specializationInput}
              onChange={(event) => setSpecializationInput(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" || event.key === ",") {
                  event.preventDefault();
                  addSpecialization(specializationInput);
                }
              }}
              wrapperClassName="flex-1"
            />
            <Button variant="outline" onClick={() => addSpecialization(specializationInput)} disabled={!specializationInput.trim()}>
              Добавить
            </Button>
          </div>
          <div className="mt-2 flex flex-wrap gap-1.5">
            {SPECIALIZATION_SUGGESTIONS.filter((item) => !specializations.includes(item)).slice(0, 6).map((item) => (
              <button key={item} type="button" onClick={() => addSpecialization(item)} className="rounded-full border border-dashed border-ink-950/15 px-2.5 py-0.5 text-[11.5px] font-semibold text-ink-500 transition hover:border-brand-300 hover:bg-brand-50 hover:text-brand-700">
                + {item}
              </button>
            ))}
          </div>
        </div>

        <FormRow>
          <div>
            <span className="field-label">Цвет в расписании</span>
            <div className="flex flex-wrap items-center gap-2">
              {COLOR_PRESETS.map((preset) => (
                <button
                  key={preset}
                  type="button"
                  onClick={() => setColor(preset)}
                  aria-label={`Цвет ${preset}`}
                  className={cn("flex h-8 w-8 items-center justify-center rounded-full transition", color === preset ? "ring-2 ring-offset-2 ring-ink-900" : "hover:scale-105")}
                  style={{ backgroundColor: preset }}
                >
                  {color === preset ? <Check className="h-4 w-4 text-white" /> : null}
                </button>
              ))}
            </div>
          </div>
          <div className="flex items-end">
            <div className="flex items-center gap-2.5 rounded-xl border border-ink-950/10 bg-white px-3 py-2">
              <Avatar last={lastName || "С"} first={firstName || "П"} color={color} size="sm" />
              <div className="leading-tight">
                <p className="text-[12.5px] font-bold text-ink-900">Превью</p>
                <p className="text-[11px] text-ink-400">Так специалист будет выглядеть в расписании</p>
              </div>
            </div>
          </div>
        </FormRow>

        <Textarea label="О специалисте" value={bio} rows={3} maxLength={2000} onChange={(event) => setBio(event.target.value)} placeholder="Опыт, образование, подход к работе" />

        {error ? <FormError>{error}</FormError> : null}
      </div>
    </Modal>
  );
}

// ---------------------------------------------------------------------------
// Employee drawer
// ---------------------------------------------------------------------------

type DrawerTab = "profile" | "services" | "schedule" | "access";

function EmployeeDrawer({ id, onClose, onEdit }: { id: string; onClose: () => void; onEdit: (employee: EmployeeDetail) => void }) {
  const [tab, setTab] = useState<DrawerTab>("profile");
  const query = useQuery({
    queryKey: ["employee", id],
    queryFn: () => employeesApi.get(id),
  });

  const employee = query.data;

  if (query.isLoading) {
    return (
      <Drawer open onOpenChange={(open) => !open && onClose()} title="Загрузка профиля…" width="lg">
        <div className="flex justify-center py-16"><Spinner /></div>
      </Drawer>
    );
  }
  if (query.isError || !employee) {
    return (
      <Drawer open onOpenChange={(open) => !open && onClose()} title="Профиль недоступен" width="lg">
        <div className="flex flex-col items-center gap-3 py-12 text-center">
          <p className="text-[14px] font-semibold text-ink-800">{errorMessage(query.error)}</p>
          <Button variant="outline" onClick={onClose}>Закрыть</Button>
        </div>
      </Drawer>
    );
  }

  return (
    <Drawer
      open
      onOpenChange={(open) => !open && onClose()}
      width="lg"
      title={
        <span className="flex items-center gap-2.5">
          {fullNameOf(employee)}
          {employee.status === "ACTIVE" ? <Badge tone="brand">{EMPLOYEE_STATUS_LABEL[employee.status]}</Badge> : <Badge tone={employee.status === "DISMISSED" ? "rose" : "neutral"}>{EMPLOYEE_STATUS_LABEL[employee.status]}</Badge>}
        </span>
      }
      subtitle={
        <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
          {employee.specializations.length > 0 ? <span>{employee.specializations.join(" · ")}</span> : <span>Специализации не указаны</span>}
          {employee.phone ? (
            <a href={`tel:${employee.phone.replace(/[^\d+]/g, "")}`} className="inline-flex items-center gap-1 font-semibold text-brand-700 hover:underline">
              <Phone className="h-3 w-3" />{formatPhone(employee.phone)}
            </a>
          ) : null}
        </span>
      }
    >
      <div className="space-y-5">
        <div className="flex items-center gap-3.5 rounded-2xl bg-ink-950 p-4 text-white">
          <Avatar last={employee.last_name} first={employee.first_name} color={employee.color} size="lg" />
          <div className="min-w-0 flex-1">
            <p className="truncate text-[15px] font-extrabold">{fullNameOf(employee)}</p>
            <p className="truncate text-[12px] text-white/55">{employee.email ?? "email не указан"}</p>
          </div>
          <Button variant="outline" size="sm" className="border-white/15 bg-white/10 text-white hover:border-white/25 hover:bg-white/15 hover:text-white" icon={<Pencil className="h-3.5 w-3.5" />} onClick={() => onEdit(employee)}>
            Профиль
          </Button>
        </div>

        <Segmented
          value={tab}
          onChange={setTab}
          className="w-full"
          options={[
            { value: "profile", label: "Профиль" },
            { value: "services", label: "Услуги" },
            { value: "schedule", label: "Расписание" },
            { value: "access", label: "Доступ" },
          ]}
        />

        {tab === "profile" ? <EmployeeProfileTab employee={employee} /> : null}
        {tab === "services" ? <EmployeeServicesTab employee={employee} /> : null}
        {tab === "schedule" ? <EmployeeScheduleTab employee={employee} /> : null}
        {tab === "access" ? <EmployeeAccessTab employee={employee} /> : null}
      </div>
    </Drawer>
  );
}

function EmployeeProfileTab({ employee }: { employee: EmployeeDetail }) {
  return (
    <div className="space-y-4">
      <section className="rounded-2xl border border-ink-950/[0.07] bg-white p-4">
        <h3 className="text-[13.5px] font-extrabold text-ink-950">Контактные данные</h3>
        <dl className="mt-3 grid gap-x-6 gap-y-3 sm:grid-cols-2">
          <Field label="ФИО" value={fullNameOf(employee)} />
          <Field label="Статус" value={EMPLOYEE_STATUS_LABEL[employee.status]} />
          <Field label="Телефон" value={employee.phone ? formatPhone(employee.phone) : null} />
          <Field label="Email" value={employee.email} />
        </dl>
        <div className="mt-4">
          <p className="text-[11px] font-bold uppercase tracking-[0.06em] text-ink-400">Специализации</p>
          {employee.specializations.length === 0 ? (
            <p className="mt-1 text-[12.5px] text-ink-400">Не указаны</p>
          ) : (
            <div className="mt-1.5 flex flex-wrap gap-1.5">
              {employee.specializations.map((item) => (
                <span key={item} className="rounded-full bg-ink-50 px-2.5 py-1 text-[12px] font-semibold text-ink-700">{item}</span>
              ))}
            </div>
          )}
        </div>
        {employee.bio ? (
          <div className="mt-4">
            <p className="text-[11px] font-bold uppercase tracking-[0.06em] text-ink-400">О специалисте</p>
            <p className="mt-1.5 whitespace-pre-line text-[13px] leading-relaxed text-ink-700">{employee.bio}</p>
          </div>
        ) : null}
      </section>
      <p className="rounded-2xl bg-ink-50/70 px-4 py-3 text-[12.5px] leading-relaxed text-ink-500">
        Чтобы изменить ФИО, контакты, специализации или цвет в расписании, нажмите «Профиль» в шапке карточки.
      </p>
    </div>
  );
}

function Field({ label, value }: { label: string; value: string | null }) {
  return (
    <div>
      <dt className="text-[11px] font-bold uppercase tracking-[0.06em] text-ink-400">{label}</dt>
      <dd className="mt-0.5 text-[13px] font-semibold text-ink-800">{value ?? "—"}</dd>
    </div>
  );
}

function EmployeeServicesTab({ employee }: { employee: EmployeeDetail }) {
  const qc = useQueryClient();
  const toast = useToast();
  const servicesQuery = useAllServices(true);
  const [selected, setSelected] = useState<string[]>(employee.service_ids);
  const [error, setError] = useState<string | null>(null);

  const services = servicesQuery.data ?? [];
  const categoriesQuery = useQuery({ queryKey: ["categories"], queryFn: () => catalogApi.categories(), staleTime: 60000 });
  const categoryNames = useMemo(() => new Map((categoriesQuery.data ?? []).map((item) => [item.id, item.name])), [categoriesQuery.data]);

  const mutation = useMutation({
    mutationFn: () => employeesApi.setServices(employee.id, selected),
    onSuccess: () => {
      toast.success("Услуги специалиста обновлены");
      setError(null);
      void qc.invalidateQueries({ queryKey: ["employee", employee.id] });
      void qc.invalidateQueries({ queryKey: ["employees"] });
      void qc.invalidateQueries({ queryKey: ["services"] });
    },
    onError: (err) => setError(errorMessage(err)),
  });

  const dirty = [...selected].sort().join(",") !== [...employee.service_ids].sort().join(",");

  if (servicesQuery.isLoading) {
    return <div className="flex justify-center py-10"><Spinner /></div>;
  }

  const toggle = (id: string) => setSelected((prev) => (prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]));

  return (
    <section className="rounded-2xl border border-ink-950/[0.07] bg-white">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-ink-950/[0.05] px-4 py-3">
        <div>
          <h3 className="text-[13.5px] font-extrabold text-ink-950">Услуги специалиста</h3>
          <p className="mt-0.5 text-[12px] text-ink-500">Отметьте услуги, которые специалист выполняет. Клиент сможет записаться только на них.</p>
        </div>
        <span className="rounded-full bg-ink-50 px-2.5 py-1 text-[11.5px] font-bold text-ink-500">Выбрано: {selected.length}</span>
      </div>
      {services.length === 0 ? (
        <EmptyState compact icon={<Briefcase className="h-5 w-5" />} title="Услуг пока нет" description="Сначала добавьте услуги в разделе «Услуги»." />
      ) : (
        <ul className="divide-y divide-ink-950/[0.05]">
          {services.map((service) => {
            const checked = selected.includes(service.id);
            return (
              <li key={service.id}>
                <button type="button" onClick={() => toggle(service.id)} className="flex w-full items-center gap-3 px-4 py-3 text-left transition hover:bg-ink-50/60">
                  <span
                    className={cn(
                      "flex h-5 w-5 shrink-0 items-center justify-center rounded-md border transition",
                      checked ? "border-brand-600 bg-brand-600 text-white" : "border-ink-300 bg-white",
                    )}
                  >
                    {checked ? <Check className="h-3.5 w-3.5" /> : null}
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                      <span className="truncate text-[13px] font-bold text-ink-900">{service.name}</span>
                      {!service.is_active ? <Badge>Неактивна</Badge> : null}
                      {service.category_id ? <span className="text-[11.5px] text-ink-400">{categoryNames.get(service.category_id) ?? ""}</span> : null}
                    </span>
                    <span className="mt-0.5 block text-[11.5px] text-ink-400">
                      {service.duration_minutes} мин · {formatMoney(service.price_minor, service.currency)}
                    </span>
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
      <div className="space-y-3 border-t border-ink-950/[0.06] bg-ink-50/40 px-4 py-3.5">
        {error ? <FormError>{error}</FormError> : null}
        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:items-center sm:justify-between">
          <p className="text-[12px] text-ink-400">{dirty ? "Есть несохранённые изменения" : "Изменений нет"}</p>
          <div className="flex gap-2">
            <Button variant="outline" size="sm" disabled={!dirty || mutation.isPending} onClick={() => setSelected(employee.service_ids)}>
              Сбросить
            </Button>
            <Button variant="primary" size="sm" icon={<Save className="h-3.5 w-3.5" />} disabled={!dirty} loading={mutation.isPending} onClick={() => mutation.mutate()}>
              Сохранить
            </Button>
          </div>
        </div>
      </div>
    </section>
  );
}

// ---------------------------------------------------------------------------
// Schedule tab
// ---------------------------------------------------------------------------

interface RuleDraft {
  weekday: number;
  start_time: string;
  end_time: string;
  kind: "WORK" | "BREAK";
}

function normalizeTime(value: string): string {
  return value.slice(0, 5);
}

function EmployeeScheduleTab({ employee }: { employee: EmployeeDetail }) {
  const qc = useQueryClient();
  const toast = useToast();
  const scheduleQuery = useQuery({
    queryKey: ["schedule", employee.id],
    queryFn: () => employeesApi.schedule(employee.id),
  });

  const [draft, setDraft] = useState<RuleDraft[] | null>(null);
  const [weeklyError, setWeeklyError] = useState<string | null>(null);
  const schedule = scheduleQuery.data;

  const effectiveDraft = useMemo<RuleDraft[]>(() => {
    if (draft) return draft;
    return (schedule?.weekly_rules ?? []).map((rule) => ({
      weekday: rule.weekday,
      start_time: normalizeTime(rule.start_time),
      end_time: normalizeTime(rule.end_time),
      kind: rule.kind,
    }));
  }, [draft, schedule]);

  const saveMutation = useMutation({
    mutationFn: (rules: RuleDraft[]) => employeesApi.setWeekly(employee.id, rules),
    onSuccess: () => {
      toast.success("Расписание сохранено");
      setWeeklyError(null);
      setDraft(null);
      void qc.invalidateQueries({ queryKey: ["schedule", employee.id] });
      void qc.invalidateQueries({ queryKey: ["availability"] });
    },
    onError: (err) => {
      setWeeklyError(errorMessage(err));
    },
  });

  const updateRule = (index: number, patch: Partial<RuleDraft>) => {
    setDraft((prev) => {
      const base = prev ?? [...effectiveDraft];
      return base.map((rule, idx) => (idx === index ? { ...rule, ...patch } : rule));
    });
    setWeeklyError(null);
  };
  const addRule = (weekday: number, kind: "WORK" | "BREAK") => {
    setDraft((prev) => {
      const base = prev ?? [...effectiveDraft];
      const fallback =
        kind === "WORK"
          ? { start_time: "09:00", end_time: "18:00" }
          : { start_time: "13:00", end_time: "14:00" };
      return [...base, { weekday, kind, ...fallback }];
    });
    setWeeklyError(null);
  };
  const removeRule = (index: number) => {
    setDraft((prev) => (prev ?? [...effectiveDraft]).filter((_, idx) => idx !== index));
    setWeeklyError(null);
  };
  const copyToAll = (weekday: number) => {
    const source = effectiveDraft.filter((rule) => rule.weekday === weekday).map(({ start_time, end_time, kind }) => ({ start_time, end_time, kind }));
    if (source.length === 0) return;
    setDraft((prev) => {
      const base = prev ?? [...effectiveDraft];
      const others = base.filter((rule) => rule.weekday !== weekday);
      const copies = [1, 2, 3, 4, 5].flatMap((day) => source.map((rule) => ({ ...rule, weekday: day })));
      return [...base.filter((rule) => rule.weekday === weekday), ...others.filter((rule) => rule.weekday > 5), ...copies, ...others.filter((rule) => rule.weekday < 5 && rule.weekday !== weekday)];
    });
    setWeeklyError(null);
  };

  const save = () => {
    setWeeklyError(null);
    const invalid = effectiveDraft.find((rule) => minutesOfTime(rule.start_time) >= minutesOfTime(rule.end_time));
    if (invalid) {
      setWeeklyError(`${WEEKDAYS[invalid.weekday]}: время начала (${invalid.start_time}) должно быть раньше времени окончания (${invalid.end_time}).`);
      return;
    }
    saveMutation.mutate(effectiveDraft);
  };

  const dirty = draft !== null;
  const overrides = schedule?.overrides ?? [];

  if (scheduleQuery.isLoading) {
    return <div className="flex justify-center py-10"><Spinner /></div>;
  }
  if (scheduleQuery.isError || !schedule) {
    return <FormError>{errorMessage(scheduleQuery.error)}</FormError>;
  }

  return (
    <div className="space-y-5">
      <section className="rounded-2xl border border-ink-950/[0.07] bg-white">
        <div className="flex flex-wrap items-start justify-between gap-2 border-b border-ink-950/[0.05] px-4 py-3">
          <div>
            <h3 className="text-[13.5px] font-extrabold text-ink-950">Недельное расписание</h3>
            <p className="mt-0.5 text-[12px] leading-snug text-ink-500">Рабочие часы и перерывы. Интервалы не должны пересекаться с активными записями.</p>
          </div>
          <span className="rounded-full bg-ink-50 px-2.5 py-1 text-[11.5px] font-bold text-ink-500">Часовой пояс организации</span>
        </div>

        <div className="divide-y divide-ink-950/[0.05]">
          {WEEKDAYS.map((dayName, weekday) => {
            const rules = effectiveDraft
              .map((rule, index) => ({ rule, index }))
              .filter((item) => item.rule.weekday === weekday);
            const workCount = rules.filter((item) => item.rule.kind === "WORK").length;
            return (
              <div key={weekday} className={cn("px-4 py-3.5", workCount === 0 && "bg-ink-50/40")}>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className={cn("text-[13px] font-bold", workCount === 0 ? "text-ink-400" : "text-ink-900")}>{dayName}</span>
                    {workCount === 0 ? <Badge>Выходной</Badge> : null}
                  </div>
                  <div className="flex items-center gap-1">
                    <button type="button" onClick={() => addRule(weekday, "WORK")} className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-[11.5px] font-semibold text-brand-700 transition hover:bg-brand-50">
                      <Plus className="h-3 w-3" /> Рабочие часы
                    </button>
                    <button type="button" onClick={() => addRule(weekday, "BREAK")} className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-[11.5px] font-semibold text-ink-500 transition hover:bg-ink-50">
                      <Plus className="h-3 w-3" /> Перерыв
                    </button>
                    {weekday < 5 && workCount > 0 ? (
                      <button type="button" onClick={() => copyToAll(weekday)} className="hidden rounded-lg px-2 py-1 text-[11.5px] font-semibold text-ink-400 transition hover:bg-ink-50 hover:text-ink-700 sm:inline-flex" title="Скопировать этот день на пн–пт">
                        Скопировать на пн–пт
                      </button>
                    ) : null}
                  </div>
                </div>
                {rules.length === 0 ? (
                  <p className="mt-2 text-[12px] text-ink-400">Нет интервалов — специалист не работает в этот день.</p>
                ) : (
                  <div className="mt-2.5 flex flex-wrap gap-2">
                    {rules.map(({ rule, index }) => (
                      <div
                        key={index}
                        className={cn(
                          "inline-flex items-center gap-1.5 rounded-xl border px-2 py-1.5",
                          rule.kind === "WORK" ? "border-brand-200/70 bg-brand-50/50" : "border-ink-950/10 bg-white",
                        )}
                      >
                        <span className={cn("inline-flex items-center gap-1 text-[10.5px] font-bold uppercase tracking-wide", rule.kind === "WORK" ? "text-brand-700" : "text-ink-400")}>
                          {rule.kind === "WORK" ? <Clock className="h-3 w-3" /> : null}
                          {rule.kind === "WORK" ? "Работа" : "Перерыв"}
                        </span>
                        <input
                          type="time"
                          step={900}
                          value={rule.start_time}
                          aria-label={`${dayName}: начало`}
                          onChange={(event) => updateRule(index, { start_time: event.target.value })}
                          className="h-8 rounded-lg border border-ink-950/10 bg-white px-2 text-[12.5px] font-semibold text-ink-900 outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-500/15"
                        />
                        <span className="text-ink-400">—</span>
                        <input
                          type="time"
                          step={900}
                          value={rule.end_time}
                          aria-label={`${dayName}: окончание`}
                          onChange={(event) => updateRule(index, { end_time: event.target.value })}
                          className="h-8 rounded-lg border border-ink-950/10 bg-white px-2 text-[12.5px] font-semibold text-ink-900 outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-500/15"
                        />
                        <button type="button" aria-label="Удалить интервал" onClick={() => removeRule(index)} className="flex h-7 w-7 items-center justify-center rounded-lg text-ink-400 transition hover:bg-rose-50 hover:text-rose-600">
                          <X className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            );
          })}
        </div>

        <div className="space-y-3 border-t border-ink-950/[0.06] bg-ink-50/40 px-4 py-3.5">
          {weeklyError ? <FormError>{weeklyError}</FormError> : null}
          <div className="flex flex-col-reverse gap-2 sm:flex-row sm:items-center sm:justify-between">
            <p className="text-[12px] text-ink-400">
              {dirty ? "Есть несохранённые изменения" : `${schedule.weekly_rules.length} интервалов в расписании`}
            </p>
            <div className="flex gap-2">
              <Button variant="outline" size="sm" disabled={!dirty || saveMutation.isPending} onClick={() => { setDraft(null); setWeeklyError(null); }}>
                Сбросить
              </Button>
              <Button variant="primary" size="sm" icon={<Save className="h-3.5 w-3.5" />} disabled={!dirty} loading={saveMutation.isPending} onClick={save}>
                Сохранить расписание
              </Button>
            </div>
          </div>
        </div>
      </section>

      {overrides.length > 0 ? (
        <section className="rounded-2xl border border-ink-950/[0.07] bg-white">
          <div className="border-b border-ink-950/[0.05] px-4 py-3">
            <h3 className="text-[13.5px] font-extrabold text-ink-950">Исключения в графике</h3>
            <p className="mt-0.5 text-[12px] text-ink-500">Индивидуальные рабочие часы или выходные на конкретные даты.</p>
          </div>
          <ul className="divide-y divide-ink-950/[0.05]">
            {overrides.map((override) => (
              <li key={override.date} className="flex flex-wrap items-center justify-between gap-2 px-4 py-3">
                <div>
                  <p className="text-[13px] font-bold text-ink-900">{override.date}</p>
                  <p className="text-[12px] text-ink-500">
                    {override.kind === "DAY_OFF"
                      ? "Выходной"
                      : override.intervals
                          .filter((item) => item.kind === "WORK")
                          .map((item) => `${normalizeTime(item.start_time)}–${normalizeTime(item.end_time)}`)
                          .join(", ") || "Нет рабочих часов"}
                    {override.note ? ` · ${override.note}` : ""}
                  </p>
                </div>
                <Badge tone={override.kind === "DAY_OFF" ? "amber" : "sky"}>{override.kind === "DAY_OFF" ? "Выходной" : "Особые часы"}</Badge>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <TimeOffSection employeeId={employee.id} items={schedule.time_off} />
    </div>
  );
}

function TimeOffSection({ employeeId, items }: { employeeId: string; items: TimeOff[] }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [deleting, setDeleting] = useState<TimeOff | null>(null);

  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["schedule", employeeId] });
    void qc.invalidateQueries({ queryKey: ["availability"] });
  };

  const addMutation = useMutation({
    mutationFn: () => employeesApi.addTimeOff(employeeId, { start_date: startDate, end_date: endDate || startDate, reason: reason.trim() || null }),
    onSuccess: () => {
      toast.success("Отгул добавлен", "В эти даты специалист недоступен для записи");
      setStartDate("");
      setEndDate("");
      setReason("");
      setError(null);
      setFieldErrors({});
      refresh();
    },
    onError: (err) => {
      setError(errorMessage(err));
      setFieldErrors({
        start_date: fieldErrorFrom(err, "start_date") ?? "",
        end_date: fieldErrorFrom(err, "end_date") ?? "",
      });
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => employeesApi.removeTimeOff(employeeId, id),
    onSuccess: () => {
      toast.success("Отгул удалён");
      setDeleting(null);
      refresh();
    },
    onError: (err) => toast.error("Не удалось удалить отгул", errorMessage(err)),
  });

  const submit = () => {
    setError(null);
    const errors: Record<string, string> = {};
    if (!startDate) errors.start_date = "Укажите дату начала";
    const finalEnd = endDate || startDate;
    if (startDate && finalEnd && finalEnd < startDate) errors.end_date = "Дата окончания раньше даты начала";
    setFieldErrors(errors);
    if (Object.keys(errors).length) return;
    addMutation.mutate();
  };

  return (
    <section className="rounded-2xl border border-ink-950/[0.07] bg-white">
      <div className="border-b border-ink-950/[0.05] px-4 py-3">
        <h3 className="text-[13.5px] font-extrabold text-ink-950">Отгулы и отсутствия</h3>
        <p className="mt-0.5 text-[12px] text-ink-500">На эти даты специалист не показывается в свободных слотах.</p>
      </div>

      {items.length === 0 ? (
        <div className="px-4 py-5 text-center text-[12.5px] text-ink-400">Отгулов нет</div>
      ) : (
        <ul className="divide-y divide-ink-950/[0.05]">
          {items.map((item) => (
            <li key={item.id} className="flex items-center gap-3 px-4 py-3">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-amber-50 text-amber-700">
                <CalendarDays className="h-4 w-4" />
              </span>
              <div className="min-w-0 flex-1">
                <p className="text-[13px] font-bold text-ink-900">
                  {item.start_date === item.end_date ? item.start_date : `${item.start_date} — ${item.end_date}`}
                </p>
                {item.reason ? <p className="text-[12px] text-ink-500">{item.reason}</p> : null}
              </div>
              <IconButton label="Удалить отгул" size="icon-sm" className="text-ink-400 hover:bg-rose-50 hover:text-rose-600" onClick={() => setDeleting(item)}>
                <Trash2 className="h-4 w-4" />
              </IconButton>
            </li>
          ))}
        </ul>
      )}

      <div className="space-y-3 border-t border-ink-950/[0.06] bg-ink-50/40 px-4 py-3.5">
        <p className="text-[12px] font-bold text-ink-700">Добавить отгул</p>
        <div className="grid gap-3 sm:grid-cols-3">
          <Input label="Начало" type="date" value={startDate} error={fieldErrors.start_date || undefined} onChange={(event) => { setStartDate(event.target.value); if (!endDate) setEndDate(event.target.value); }} />
          <Input label="Окончание" type="date" value={endDate || startDate} error={fieldErrors.end_date || undefined} onChange={(event) => setEndDate(event.target.value)} />
          <Input label="Причина" value={reason} placeholder="Отпуск, больничный…" onChange={(event) => setReason(event.target.value)} />
        </div>
        {error ? <FormError>{error}</FormError> : null}
        <div className="flex justify-end">
          <Button variant="secondary" size="sm" icon={<Plus className="h-3.5 w-3.5" />} loading={addMutation.isPending} disabled={!startDate} onClick={submit}>
            Добавить отгул
          </Button>
        </div>
      </div>

      <ConfirmDialog
        open={Boolean(deleting)}
        onOpenChange={(open) => !open && setDeleting(null)}
        title="Удалить отгул?"
        description={deleting ? `${deleting.start_date === deleting.end_date ? deleting.start_date : `${deleting.start_date} — ${deleting.end_date}`}. Специалист снова станет доступен для записи в эти даты.` : undefined}
        confirmLabel="Удалить"
        tone="danger"
        loading={deleteMutation.isPending}
        onConfirm={() => {
          if (deleting) deleteMutation.mutate(deleting.id);
        }}
      />
    </section>
  );
}

// ---------------------------------------------------------------------------
// Access tab
// ---------------------------------------------------------------------------

function EmployeeAccessTab({ employee }: { employee: EmployeeDetail }) {
  const qc = useQueryClient();
  const toast = useToast();
  const timeZone = useAuthStore((state) => state.session?.tenant.timezone ?? "Europe/Moscow");
  const usersQuery = useQuery({
    queryKey: ["users"],
    queryFn: () => fetchAllPages<TenantUser>((page, pageSize) => usersApi.list({ page, page_size: pageSize })),
  });

  const linkedUser = useMemo(
    () => (usersQuery.data ?? []).find((user) => user.employee_id === employee.id && user.role === "EMPLOYEE") ?? null,
    [usersQuery.data, employee.id],
  );

  const [email, setEmail] = useState(employee.email ?? "");
  const [fullName, setFullName] = useState(fullNameOf(employee));
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  const [resetOpen, setResetOpen] = useState(false);
  const [newPassword, setNewPassword] = useState("");
  const [newPasswordConfirm, setNewPasswordConfirm] = useState("");
  const [resetError, setResetError] = useState<string | null>(null);
  const [resetFieldErrors, setResetFieldErrors] = useState<Record<string, string>>({});

  const createMutation = useMutation({
    mutationFn: () =>
      usersApi.create({
        email: email.trim().toLowerCase(),
        full_name: fullName.trim(),
        password,
        role: "EMPLOYEE",
        employee_id: employee.id,
      }),
    onSuccess: () => {
      toast.success("Доступ создан", "Специалист может войти по указанному email и паролю");
      setPassword("");
      setConfirm("");
      setError(null);
      setFieldErrors({});
      void qc.invalidateQueries({ queryKey: ["users"] });
      void qc.invalidateQueries({ queryKey: ["employee", employee.id] });
    },
    onError: (err) => {
      setError(errorMessage(err));
      setFieldErrors({
        email: fieldErrorFrom(err, "email") ?? "",
        full_name: fieldErrorFrom(err, "full_name") ?? "",
        password: fieldErrorFrom(err, "password") ?? "",
      });
    },
  });

  const resetMutation = useMutation({
    mutationFn: () => {
      if (!linkedUser) throw new Error("Нет учётной записи");
      return usersApi.resetPassword(linkedUser.id, newPassword);
    },
    onSuccess: () => {
      toast.success("Пароль сброшен", "Сообщите специалисту новый пароль");
      setResetOpen(false);
      setNewPassword("");
      setNewPasswordConfirm("");
      setResetError(null);
      setResetFieldErrors({});
      void qc.invalidateQueries({ queryKey: ["users"] });
    },
    onError: (err) => {
      setResetError(errorMessage(err));
      setResetFieldErrors({ new_password: fieldErrorFrom(err, "new_password") ?? "" });
    },
  });

  const submitCreate = () => {
    setError(null);
    const errors: Record<string, string> = {};
    if (!email.trim()) errors.email = "Укажите email";
    else if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) errors.email = "Некорректный email";
    if (!fullName.trim()) errors.full_name = "Укажите ФИО";
    if (password.length < 10) errors.password = "Пароль должен быть не короче 10 символов";
    else if (password !== confirm) errors.password = "Пароли не совпадают";
    setFieldErrors(errors);
    if (Object.keys(errors).length) return;
    createMutation.mutate();
  };

  const submitReset = () => {
    setResetError(null);
    const errors: Record<string, string> = {};
    if (newPassword.length < 10) errors.new_password = "Пароль должен быть не короче 10 символов";
    else if (newPassword !== newPasswordConfirm) errors.new_password = "Пароли не совпадают";
    setResetFieldErrors(errors);
    if (Object.keys(errors).length) return;
    resetMutation.mutate();
  };

  if (usersQuery.isLoading) {
    return <div className="flex justify-center py-10"><Spinner /></div>;
  }
  if (usersQuery.isError) {
    return (
      <div className="space-y-3">
        <FormError>{errorMessage(usersQuery.error)}</FormError>
        <Button variant="outline" size="sm" onClick={() => void usersQuery.refetch()}>Повторить</Button>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <section className="rounded-2xl border border-ink-950/[0.07] bg-white p-4">
        <div className="flex items-start gap-3">
          <span className={cn("flex h-10 w-10 shrink-0 items-center justify-center rounded-xl", linkedUser ? "bg-brand-50 text-brand-700" : "bg-ink-100 text-ink-400")}>
            <ShieldCheck className="h-[18px] w-[18px]" />
          </span>
          <div className="min-w-0 flex-1">
            <h3 className="text-[13.5px] font-extrabold text-ink-950">Учётная запись специалиста</h3>
            {linkedUser ? (
              <>
                <p className="mt-0.5 text-[12.5px] text-ink-500">
                  Вход в систему с ролью «{ROLE_LABEL[linkedUser.role]}». Специалист видит только своё расписание, своих клиентов и свои записи.
                </p>
                <dl className="mt-3 grid gap-x-6 gap-y-2.5 sm:grid-cols-2">
                  <div>
                    <dt className="text-[11px] font-bold uppercase tracking-[0.06em] text-ink-400">Email для входа</dt>
                    <dd className="mt-0.5 text-[13px] font-semibold text-ink-900">{linkedUser.email}</dd>
                  </div>
                  <div>
                    <dt className="text-[11px] font-bold uppercase tracking-[0.06em] text-ink-400">Последний вход</dt>
                    <dd className="mt-0.5 text-[13px] font-semibold text-ink-900">
                      {linkedUser.last_login_at ? formatDateTime(linkedUser.last_login_at, timeZone) : "ещё не входил"}
                    </dd>
                  </div>
                </dl>
                <div className="mt-4 flex flex-wrap items-center gap-2">
                  <Button
                    variant="outline"
                    size="sm"
                    icon={<KeyRound className="h-3.5 w-3.5" />}
                    onClick={() => {
                      setResetOpen(true);
                      setResetError(null);
                      setResetFieldErrors({});
                      setNewPassword("");
                      setNewPasswordConfirm("");
                    }}
                  >
                    Сбросить пароль
                  </Button>
                  <Badge tone={linkedUser.is_active ? "brand" : "neutral"}>{linkedUser.is_active ? "Доступ активен" : "Доступ отключён"}</Badge>
                </div>
              </>
            ) : (
              <p className="mt-0.5 text-[12.5px] leading-relaxed text-ink-500">
                У специалиста ещё нет доступа к системе. Создайте учётную запись — он сможет входить со своей почтой, видеть свой график и записи.
              </p>
            )}
          </div>
        </div>
      </section>

      {!linkedUser ? (
        <section className="rounded-2xl border border-ink-950/[0.07] bg-white p-4">
          <h3 className="text-[13.5px] font-extrabold text-ink-950">Создать доступ</h3>
          <p className="mt-0.5 text-[12px] text-ink-500">Пароль должен быть не короче 10 символов.</p>
          <div className="mt-4 space-y-3.5">
            <FormRow>
              <Input label="Email для входа" required type="email" value={email} error={fieldErrors.email || undefined} onChange={(event) => setEmail(event.target.value)} placeholder="master@example.com" />
              <Input label="ФИО в системе" required value={fullName} error={fieldErrors.full_name || undefined} onChange={(event) => setFullName(event.target.value)} />
            </FormRow>
            <FormRow>
              <Input label="Пароль" required type="password" value={password} error={fieldErrors.password || undefined} onChange={(event) => setPassword(event.target.value)} placeholder="Не короче 10 символов" autoComplete="new-password" />
              <Input label="Повторите пароль" required type="password" value={confirm} error={password && confirm && password !== confirm ? "Пароли не совпадают" : undefined} onChange={(event) => setConfirm(event.target.value)} placeholder="Ещё раз" autoComplete="new-password" />
            </FormRow>
            {error ? <FormError>{error}</FormError> : null}
            <div className="flex justify-end">
              <Button variant="primary" icon={<UserPlus className="h-4 w-4" />} loading={createMutation.isPending} onClick={submitCreate}>
                Создать доступ
              </Button>
            </div>
          </div>
        </section>
      ) : null}

      <Modal
        open={resetOpen}
        onOpenChange={(next) => !next && setResetOpen(false)}
        title="Сбросить пароль"
        description={linkedUser ? `Новый пароль для ${linkedUser.email}. Старый пароль перестанет действовать.` : undefined}
        size="sm"
        footer={
          <>
            <Button variant="outline" onClick={() => setResetOpen(false)} disabled={resetMutation.isPending}>Отмена</Button>
            <Button variant="primary" loading={resetMutation.isPending} onClick={submitReset}>Сбросить пароль</Button>
          </>
        }
      >
        <div className="space-y-3.5">
          <Input
            label="Новый пароль"
            required
            type="text"
            value={newPassword}
            error={resetFieldErrors.new_password || undefined}
            onChange={(event) => { setNewPassword(event.target.value); if (resetError) setResetError(null); }}
            placeholder="Не короче 10 символов"
            autoComplete="new-password"
          />
          <Input
            label="Повторите пароль"
            required
            type="text"
            value={newPasswordConfirm}
            error={newPassword && newPasswordConfirm && newPassword !== newPasswordConfirm ? "Пароли не совпадают" : undefined}
            onChange={(event) => setNewPasswordConfirm(event.target.value)}
            placeholder="Ещё раз"
            autoComplete="new-password"
          />
          {resetError ? <FormError>{resetError}</FormError> : null}
        </div>
      </Modal>
    </div>
  );
}

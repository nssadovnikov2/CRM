import { useState } from "react";
import { useMutation, useQuery, useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import {
  Archive,
  ArchiveRestore,
  CalendarClock,
  CreditCard,
  Mail,
  MessageSquarePlus,
  Pencil,
  Phone,
  Plus,
  Search,
  StickyNote,
  Users,
  X,
} from "lucide-react";
import { appointmentsApi, customersApi, paymentsApi } from "@/api";
import { fetchAllPages } from "@/api/pagination";
import { errorMessage, fieldErrorFrom } from "@/api/errors";
import { Button } from "@/components/ui/Button";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { FormError, FormRow, Input, Select, Textarea } from "@/components/ui/Form";
import {
  AppointmentStatusBadge,
  Avatar,
  Badge,
  EmptyState,
  Segmented,
  Spinner,
  TableSkeleton,
} from "@/components/ui/Misc";
import { Drawer, Modal } from "@/components/ui/Modal";
import { Pagination } from "@/components/ui/Pagination";
import { useDebounced, useTags } from "@/hooks/useCommon";
import { dateKeyOf, formatDate, formatDateKey, formatDateTime } from "@/lib/datetime";
import { PAYMENT_METHOD_LABEL } from "@/lib/labels";
import { fullNameOf, shortNameOf } from "@/lib/people";
import { useToast } from "@/lib/toast";
import { cn, formatMoney, formatPhone, sanitizePhoneInput } from "@/lib/utils";
import { useAuthStore } from "@/store/auth";
import { useUiStore } from "@/store/ui";
import type { Customer, CustomerDetail, CustomerInput, Interaction, Page, Payment, Tag } from "@/types/api";

const PAGE_SIZE = 12;
const INTERACTION_LABEL: Record<Interaction["type"], string> = {
  NOTE: "Заметка",
  CALL: "Звонок",
  MESSAGE: "Сообщение",
  OTHER: "Другое",
};

function TagChip({ tag, onRemove }: { tag: Pick<Tag, "name" | "color">; onRemove?: () => void }) {
  return (
    <span
      className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-bold"
      style={{ backgroundColor: `${tag.color}1a`, color: tag.color }}
    >
      {tag.name}
      {onRemove ? (
        <button type="button" onClick={onRemove} aria-label={`Убрать тег ${tag.name}`} className="rounded-full hover:bg-black/10">
          <X className="h-3 w-3" />
        </button>
      ) : null}
    </span>
  );
}

export function CustomersPage() {
  const [params, setParams] = useSearchParams();
  const openNewAppointment = useUiStore((state) => state.openNewAppointment);
  const openAppointment = useUiStore((state) => state.openAppointment);
  const timeZone = useAuthStore((state) => state.session?.tenant.timezone ?? "Europe/Moscow");
  const { data: tags = [] } = useTags();

  const q = params.get("q") ?? "";
  const status = params.get("status") ?? "";
  const tagId = params.get("tag") ?? "";
  const sort = params.get("sort") ?? "";
  const page = Math.max(1, Number(params.get("page") ?? "1") || 1);
  const debouncedQ = useDebounced(q, 300);

  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<Customer | null>(null);
  const [activeId, setActiveId] = useState<string | null>(null);

  const setParam = (key: string, value: string | number | null) => {
    const next = new URLSearchParams(params);
    if (value === null || value === "" || (key === "page" && value === 1)) next.delete(key);
    else next.set(key, String(value));
    if (key !== "page") next.delete("page");
    setParams(next, { replace: true });
  };

  const hasFilters = Boolean(q || status || tagId);

  const query = useQuery({
    queryKey: ["customers", "list", { q: debouncedQ, status, tagId, sort, page }],
    queryFn: () =>
      customersApi.list({
        q: debouncedQ || undefined,
        status: status || undefined,
        tag_id: tagId || undefined,
        sort: sort || "-created_at",
        page,
        page_size: PAGE_SIZE,
      }),
    placeholderData: (previous) => previous,
  });

  const items = query.data?.items ?? [];
  const total = query.data?.total ?? 0;

  const resetFilters = () => setParams(new URLSearchParams(), { replace: true });

  const openCreate = () => {
    setEditing(null);
    setFormOpen(true);
  };
  return (
    <div className="space-y-4">
      <div className="surface p-3.5 sm:p-4">
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-[minmax(240px,1.6fr)_minmax(150px,0.7fr)_minmax(150px,0.7fr)_minmax(160px,0.8fr)]">
          <Input
            placeholder="Поиск: фамилия, имя, телефон, email…"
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
          <Select
            value={status}
            onChange={(event) => setParam("status", event.target.value)}
            options={[
              { value: "", label: "Все клиенты" },
              { value: "ACTIVE", label: "Активные" },
              { value: "ARCHIVED", label: "Архивные" },
            ]}
          />
          <Select
            value={tagId}
            onChange={(event) => setParam("tag", event.target.value)}
            options={[{ value: "", label: "Все теги" }, ...tags.map((tag) => ({ value: tag.id, label: tag.name }))]}
          />
          <Select
            value={sort}
            onChange={(event) => setParam("sort", event.target.value === "-created_at" ? "" : event.target.value)}
            options={[
              { value: "-created_at", label: "Сначала новые" },
              { value: "last_name", label: "По алфавиту А–Я" },
              { value: "-last_name", label: "По алфавиту Я–А" },
            ]}
          />
        </div>
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2 text-[12.5px] text-ink-500">
            <Users className="h-4 w-4 text-ink-400" />
            {query.isLoading ? (
              "Загружаем клиентов…"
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
          <Button variant="secondary" size="sm" icon={<Plus className="h-3.5 w-3.5" />} onClick={openCreate}>
            Новый клиент
          </Button>
        </div>
      </div>

      {/* Desktop table */}
      <div className="surface hidden overflow-hidden md:block">
        {query.isLoading && !query.data ? (
          <TableSkeleton rows={6} cols={5} />
        ) : query.isError ? (
          <EmptyState
            icon={<Users className="h-5 w-5" />}
            title="Не удалось загрузить клиентов"
            description={errorMessage(query.error)}
            action={
              <Button variant="outline" onClick={() => void query.refetch()}>
                Повторить
              </Button>
            }
          />
        ) : items.length === 0 ? (
          <EmptyState
            icon={<Users className="h-5 w-5" />}
            title={hasFilters ? "Клиенты не найдены" : "Клиентская база пока пуста"}
            description={hasFilters ? "Попробуйте изменить запрос или сбросить фильтры." : "Добавьте первого клиента, чтобы записывать его на услуги и вести историю визитов."}
            action={
              hasFilters ? (
                <Button variant="outline" onClick={resetFilters}>
                  Сбросить фильтры
                </Button>
              ) : (
                <Button variant="secondary" icon={<Plus className="h-4 w-4" />} onClick={openCreate}>
                  Новый клиент
                </Button>
              )
            }
          />
        ) : (
          <div className={cn("overflow-x-auto scrollbar-thin transition", query.isFetching && "opacity-70")}>
            <table className="w-full min-w-[820px] text-left">
              <thead>
                <tr className="table-head">
                  <th className="px-4 py-2.5">Клиент</th>
                  <th className="px-4 py-2.5">Контакты</th>
                  <th className="px-4 py-2.5">Теги</th>
                  <th className="px-4 py-2.5">Статус</th>
                  <th className="px-4 py-2.5">В базе с</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ink-950/[0.05]">
                {items.map((customer) => (
                  <tr key={customer.id} onClick={() => setActiveId(customer.id)} className="cursor-pointer transition hover:bg-brand-50/30">
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-2.5">
                        <Avatar last={customer.last_name} first={customer.first_name} color={customer.status === "ARCHIVED" ? "#8aa0a8" : "#0f8460"} size="sm" />
                        <div className="min-w-0">
                          <p className="truncate text-[13.5px] font-bold text-ink-950">{fullNameOf(customer)}</p>
                          {customer.birth_date ? (
                            <p className="text-[11.5px] text-ink-400">День рождения: {formatDateKey(customer.birth_date)}</p>
                          ) : null}
                        </div>
                      </div>
                    </td>
                    <td className="px-4 py-3">
                      <p className="text-[12.5px] font-semibold text-ink-700">{customer.phone ? formatPhone(customer.phone) : "—"}</p>
                      <p className="truncate text-[11.5px] text-ink-400">{customer.email ?? "email не указан"}</p>
                    </td>
                    <td className="px-4 py-3">
                      {customer.tags.length === 0 ? (
                        <span className="text-[12px] text-ink-300">—</span>
                      ) : (
                        <div className="flex flex-wrap gap-1">
                          {customer.tags.slice(0, 3).map((tag) => (
                            <TagChip key={tag.id} tag={tag} />
                          ))}
                          {customer.tags.length > 3 ? <span className="text-[11px] text-ink-400">+{customer.tags.length - 3}</span> : null}
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      {customer.status === "ARCHIVED" ? <Badge tone="neutral">Архив</Badge> : <Badge tone="brand">Активный</Badge>}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 text-[12.5px] text-ink-500">{formatDate(customer.created_at, timeZone)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <Pagination page={page} pageSize={PAGE_SIZE} total={total} onChange={(next) => setParam("page", next)} className="border-t border-ink-950/[0.06]" />
      </div>

      {/* Mobile cards */}
      <div className="space-y-2.5 md:hidden">
        {query.isLoading && !query.data ? (
          Array.from({ length: 4 }).map((_, index) => <div key={index} className="surface h-[92px] animate-pulse" />)
        ) : query.isError ? (
          <div className="surface">
            <EmptyState icon={<Users className="h-5 w-5" />} title="Не удалось загрузить клиентов" description={errorMessage(query.error)} action={<Button variant="outline" onClick={() => void query.refetch()}>Повторить</Button>} />
          </div>
        ) : items.length === 0 ? (
          <div className="surface">
            <EmptyState
              icon={<Users className="h-5 w-5" />}
              title={hasFilters ? "Клиенты не найдены" : "Клиентов пока нет"}
              description={hasFilters ? "Измените фильтры или поиск." : "Добавьте первого клиента."}
              action={
                hasFilters ? (
                  <Button variant="outline" onClick={resetFilters}>Сбросить фильтры</Button>
                ) : (
                  <Button variant="secondary" icon={<Plus className="h-4 w-4" />} onClick={openCreate}>Новый клиент</Button>
                )
              }
            />
          </div>
        ) : (
          items.map((customer) => (
            <button
              key={customer.id}
              type="button"
              onClick={() => setActiveId(customer.id)}
              className="surface flex w-full items-center gap-3 p-3.5 text-left transition active:bg-ink-50"
            >
              <Avatar last={customer.last_name} first={customer.first_name} color={customer.status === "ARCHIVED" ? "#8aa0a8" : "#0f8460"} />
              <span className="min-w-0 flex-1">
                <span className="flex items-center gap-2">
                  <span className="truncate text-[14px] font-bold text-ink-950">{fullNameOf(customer)}</span>
                  {customer.status === "ARCHIVED" ? <Badge>Архив</Badge> : null}
                </span>
                <span className="mt-0.5 block text-[12.5px] text-ink-500">{customer.phone ? formatPhone(customer.phone) : customer.email ?? "Контакты не указаны"}</span>
                {customer.tags.length > 0 ? (
                  <span className="mt-1.5 flex flex-wrap gap-1">
                    {customer.tags.slice(0, 3).map((tag) => (
                      <TagChip key={tag.id} tag={tag} />
                    ))}
                  </span>
                ) : null}
              </span>
            </button>
          ))
        )}
        <div className="surface">
          <Pagination page={page} pageSize={PAGE_SIZE} total={total} onChange={(next) => setParam("page", next)} />
        </div>
      </div>

      <CustomerFormModal
        open={formOpen}
        customer={editing}
        onClose={() => setFormOpen(false)}
        onSaved={(customer) => {
          setFormOpen(false);
          if (editing) void query.refetch();
          else setActiveId(customer.id);
        }}
      />

      {activeId ? (
        <CustomerDrawer
          key={activeId}
          id={activeId}
          onClose={() => setActiveId(null)}
          onEdit={(customer) => {
            setEditing(customer as Customer);
            setFormOpen(true);
          }}
          onOpenAppointment={(appointmentId) => {
            setActiveId(null);
            openAppointment(appointmentId);
          }}
          onNewAppointment={(customer) => {
            openNewAppointment({ customerId: customer.id });
          }}
        />
      ) : null}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Customer form
// ---------------------------------------------------------------------------

function CustomerFormModal({
  open,
  customer,
  onClose,
  onSaved,
}: {
  open: boolean;
  customer: Customer | null;
  onClose: () => void;
  onSaved: (customer: Customer) => void;
}) {
  const qc = useQueryClient();
  const toast = useToast();
  const { data: tags = [] } = useTags();
  const isEdit = Boolean(customer);

  const [lastName, setLastName] = useState("");
  const [firstName, setFirstName] = useState("");
  const [middleName, setMiddleName] = useState("");
  const [phone, setPhone] = useState("");
  const [email, setEmail] = useState("");
  const [birthDate, setBirthDate] = useState("");
  const [notes, setNotes] = useState("");
  const [tagIds, setTagIds] = useState<string[]>([]);
  const [initializedFor, setInitializedFor] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  const key = customer?.id ?? (open ? "new" : null);
  if (open && initializedFor !== key) {
    setInitializedFor(key);
    setLastName(customer?.last_name ?? "");
    setFirstName(customer?.first_name ?? "");
    setMiddleName(customer?.middle_name ?? "");
    setPhone(customer?.phone ?? "");
    setEmail(customer?.email ?? "");
    setBirthDate(customer?.birth_date ?? "");
    setNotes(customer?.notes ?? "");
    setTagIds(customer?.tags.map((tag) => tag.id) ?? []);
    setError(null);
    setFieldErrors({});
  }
  if (!open && initializedFor !== null) setInitializedFor(null);

  const saveMutation = useMutation({
    mutationFn: (payload: CustomerInput) => (customer ? customersApi.update(customer.id, payload) : customersApi.create(payload)),
    onSuccess: (saved) => {
      toast.success(customer ? "Данные клиента обновлены" : "Клиент добавлен");
      void qc.invalidateQueries({ queryKey: ["customers"] });
      void qc.invalidateQueries({ queryKey: ["customer", saved.id] });
      onSaved(saved);
    },
    onError: (err) => {
      setError(errorMessage(err));
      setFieldErrors({
        last_name: fieldErrorFrom(err, "last_name") ?? "",
        first_name: fieldErrorFrom(err, "first_name") ?? "",
        phone: fieldErrorFrom(err, "phone") ?? "",
        email: fieldErrorFrom(err, "email") ?? "",
        birth_date: fieldErrorFrom(err, "birth_date") ?? "",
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
    saveMutation.mutate({
      last_name: lastName.trim(),
      first_name: firstName.trim(),
      middle_name: middleName.trim() || null,
      phone: phone.trim() || null,
      email: email.trim() || null,
      birth_date: birthDate || null,
      notes: notes.trim(),
      tag_ids: tagIds,
    });
  };

  return (
    <Modal
      open={open}
      onOpenChange={(next) => !next && onClose()}
      title={isEdit ? "Редактировать клиента" : "Новый клиент"}
      description={isEdit ? "Обновите контактные данные, теги и заметки." : "Заполните карточку — клиента можно сразу записать на услугу."}
      size="lg"
      footer={
        <>
          <Button variant="outline" onClick={onClose} disabled={saveMutation.isPending}>
            Отмена
          </Button>
          <Button variant="primary" loading={saveMutation.isPending} onClick={submit}>
            {isEdit ? "Сохранить изменения" : "Добавить клиента"}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <FormRow>
          <Input label="Фамилия" required value={lastName} error={fieldErrors.last_name || undefined} onChange={(event) => setLastName(event.target.value)} placeholder="Ковалёва" />
          <Input label="Имя" required value={firstName} error={fieldErrors.first_name || undefined} onChange={(event) => setFirstName(event.target.value)} placeholder="Алина" />
        </FormRow>
        <FormRow>
          <Input label="Отчество" value={middleName} onChange={(event) => setMiddleName(event.target.value)} placeholder="Владимировна" />
          <Input label="Дата рождения" type="date" value={birthDate} onChange={(event) => setBirthDate(event.target.value)} />
        </FormRow>
        <FormRow>
          <Input
            label="Телефон"
            value={phone}
            error={fieldErrors.phone || undefined}
            onChange={(event) => setPhone(sanitizePhoneInput(event.target.value))}
            placeholder="+7 999 123-45-67"
            inputMode="tel"
          />
          <Input
            label="Email"
            type="email"
            value={email}
            error={fieldErrors.email || undefined}
            onChange={(event) => setEmail(event.target.value)}
            placeholder="client@example.com"
          />
        </FormRow>

        <div>
          <span className="field-label">Теги</span>
          {tags.length === 0 ? (
            <p className="text-[12.5px] text-ink-400">Тегов пока нет — их можно добавить в настройках базы клиентов.</p>
          ) : (
            <div className="flex flex-wrap gap-1.5">
              {tags.map((tag) => {
                const selected = tagIds.includes(tag.id);
                return (
                  <button
                    key={tag.id}
                    type="button"
                    onClick={() => setTagIds((prev) => (selected ? prev.filter((id) => id !== tag.id) : [...prev, tag.id]))}
                    className={cn(
                      "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[12px] font-bold transition",
                      selected ? "border-transparent shadow-sm" : "border-ink-950/10 bg-white text-ink-500 hover:border-ink-950/20",
                    )}
                    style={selected ? { backgroundColor: `${tag.color}1f`, color: tag.color } : undefined}
                  >
                    <span className="h-2 w-2 rounded-full" style={{ backgroundColor: tag.color }} />
                    {tag.name}
                  </button>
                );
              })}
            </div>
          )}
        </div>

        <Textarea
          label="Заметки"
          value={notes}
          maxLength={5000}
          rows={3}
          onChange={(event) => setNotes(event.target.value)}
          placeholder="Особенности здоровья, предпочтения, важная информация"
        />

        {error ? <FormError>{error}</FormError> : null}
      </div>
    </Modal>
  );
}

// ---------------------------------------------------------------------------
// Customer drawer
// ---------------------------------------------------------------------------

type DrawerTab = "overview" | "visits" | "payments" | "interactions";

function CustomerDrawer({
  id,
  onClose,
  onEdit,
  onOpenAppointment,
  onNewAppointment,
}: {
  id: string;
  onClose: () => void;
  onEdit: (customer: CustomerDetail) => void;
  onOpenAppointment: (appointmentId: string) => void;
  onNewAppointment: (customer: CustomerDetail) => void;
}) {
  const qc = useQueryClient();
  const toast = useToast();
  const timeZone = useAuthStore((state) => state.session?.tenant.timezone ?? "Europe/Moscow");
  const isAdmin = useAuthStore((state) => state.session?.membership.role === "ADMIN");
  const [tab, setTab] = useState<DrawerTab>("overview");
  const [archiveOpen, setArchiveOpen] = useState(false);

  const customerQuery = useQuery({
    queryKey: ["customer", id],
    queryFn: () => customersApi.get(id),
  });
  const customer = customerQuery.data;

  const visitsQuery = useQuery({
    queryKey: ["customer-appointments", id],
    queryFn: () =>
      fetchAllPages((page, pageSize) => appointmentsApi.list({ customer_id: id, page, page_size: pageSize, sort: "-starts_at" })),
    enabled: tab === "visits" && Boolean(customer),
  });
  const customerPaymentsQuery = useQuery({
    queryKey: ["customer-payments", id],
    queryFn: () => fetchAllPages<Payment>((page, pageSize) => paymentsApi.list({ customer_id: id, page, page_size: pageSize })),
    enabled: tab === "payments" && Boolean(customer),
  });
  const interactionsQuery = useQuery({
    queryKey: ["customer-interactions", id],
    queryFn: () => customersApi.interactions(id, { page_size: 100 }),
    enabled: tab === "interactions" && Boolean(customer),
  });

  const archiveMutation = useMutation({
    mutationFn: (status: "ACTIVE" | "ARCHIVED") => customersApi.update(id, { status }),
    onSuccess: (_data, status) => {
      toast.success(status === "ARCHIVED" ? "Клиент перенесён в архив" : "Клиент восстановлен");
      setArchiveOpen(false);
      void qc.invalidateQueries({ queryKey: ["customer", id] });
      void qc.invalidateQueries({ queryKey: ["customers"] });
    },
    onError: (err) => toast.error("Не удалось изменить статус", errorMessage(err)),
  });

  if (customerQuery.isLoading) {
    return (
      <Drawer open onOpenChange={(open) => !open && onClose()} title="Загрузка клиента…" width="lg">
        <div className="flex justify-center py-16">
          <Spinner />
        </div>
      </Drawer>
    );
  }

  if (customerQuery.isError || !customer) {
    return (
      <Drawer open onOpenChange={(open) => !open && onClose()} title="Клиент недоступен" width="lg">
        <div className="flex flex-col items-center gap-3 py-12 text-center">
          <p className="text-[14px] font-semibold text-ink-800">{errorMessage(customerQuery.error)}</p>
          <Button variant="outline" onClick={onClose}>Закрыть</Button>
        </div>
      </Drawer>
    );
  }

  const stats = customer.stats;
  const currency = useAuthStore.getState().session?.tenant.currency ?? "RUB";
  const isArchived = customer.status === "ARCHIVED";

  return (
    <>
      <Drawer
        open
        onOpenChange={(open) => !open && onClose()}
        width="lg"
        title={
          <span className="flex items-center gap-2.5">
            {fullNameOf(customer)}
            {isArchived ? <Badge>Архив</Badge> : null}
          </span>
        }
        subtitle={
          <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
            {customer.phone ? (
              <a href={`tel:${customer.phone.replace(/[^\d+]/g, "")}`} className="inline-flex items-center gap-1 font-semibold text-brand-700 hover:underline">
                <Phone className="h-3 w-3" />
                {formatPhone(customer.phone)}
              </a>
            ) : null}
            {customer.email ? (
              <a href={`mailto:${customer.email}`} className="inline-flex items-center gap-1 font-semibold text-brand-700 hover:underline">
                <Mail className="h-3 w-3" />
                {customer.email}
              </a>
            ) : null}
            {!customer.phone && !customer.email ? <span>Контакты не указаны</span> : null}
          </span>
        }
      >
        <div className="space-y-5">
          {/* Actions */}
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" icon={<Plus className="h-4 w-4" />} onClick={() => onNewAppointment(customer)}>
              Записать на услугу
            </Button>
            <Button variant="outline" icon={<Pencil className="h-4 w-4" />} onClick={() => onEdit(customer)}>
              Редактировать
            </Button>
            {isAdmin ? (
              isArchived ? (
                <Button variant="outline" icon={<ArchiveRestore className="h-4 w-4" />} loading={archiveMutation.isPending} onClick={() => archiveMutation.mutate("ACTIVE")}>
                  Восстановить
                </Button>
              ) : (
                <Button
                  variant="outline"
                  icon={<Archive className="h-4 w-4" />}
                  className="text-rose-600 hover:border-rose-200 hover:bg-rose-50 hover:text-rose-700"
                  onClick={() => setArchiveOpen(true)}
                >
                  В архив
                </Button>
              )
            ) : null}
          </div>

          {/* Stats */}
          <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
            <StatTile label="Визитов" value={String(stats.total_visits)} hint={stats.last_visit_at ? `последний ${formatDateShort(stats.last_visit_at, timeZone)}` : "ещё не было"} />
            <StatTile label="Средний чек" value={formatMoney(stats.average_check_minor, currency)} hint="по завершённым визитам" />
            <StatTile label="Оплачено" value={formatMoney(stats.total_paid_minor - stats.total_refunded_minor, currency)} hint={stats.total_refunded_minor > 0 ? `возвраты ${formatMoney(stats.total_refunded_minor, currency)}` : "за всё время"} />
            <StatTile label="Пропуски" value={String(stats.no_shows + stats.cancellations)} hint={`неявки ${stats.no_shows} · отмены ${stats.cancellations}`} tone={stats.no_shows > 0 ? "amber" : "default"} />
          </div>

          {stats.next_appointment_at ? (
            <div className="flex items-center gap-3 rounded-2xl border border-brand-200/70 bg-brand-50/60 px-4 py-3">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-white text-brand-700">
                <CalendarClock className="h-4 w-4" />
              </span>
              <div className="min-w-0 flex-1">
                <p className="text-[11px] font-bold uppercase tracking-[0.06em] text-brand-700/70">Следующий визит</p>
                <p className="text-[13.5px] font-bold text-brand-900">
                  {formatDateTime(stats.next_appointment_at, timeZone)}
                </p>
              </div>
            </div>
          ) : null}

          <Segmented
            value={tab}
            onChange={setTab}
            className="w-full"
            options={[
              { value: "overview", label: "Обзор" },
              { value: "visits", label: "Визиты" },
              { value: "payments", label: "Оплаты" },
              { value: "interactions", label: "Общение" },
            ]}
          />

          {tab === "overview" ? (
            <div className="space-y-4">
              <section className="rounded-2xl border border-ink-950/[0.07] bg-white p-4">
                <h3 className="text-[13.5px] font-extrabold text-ink-950">Анкета</h3>
                <dl className="mt-3 grid gap-x-6 gap-y-3 sm:grid-cols-2">
                  <InfoRow label="Дата рождения" value={customer.birth_date ? formatDateKey(customer.birth_date) : null} />
                  <InfoRow label="В базе с" value={formatDate(customer.created_at, timeZone)} />
                  <InfoRow label="Первый визит" value={stats.first_visit_at ? formatDate(stats.first_visit_at, timeZone) : null} />
                  <InfoRow label="Последний визит" value={stats.last_visit_at ? formatDate(stats.last_visit_at, timeZone) : null} />
                </dl>
                <div className="mt-4">
                  <p className="text-[11px] font-bold uppercase tracking-[0.06em] text-ink-400">Теги</p>
                  {customer.tags.length === 0 ? (
                    <p className="mt-1.5 text-[12.5px] text-ink-400">Теги не проставлены</p>
                  ) : (
                    <div className="mt-1.5 flex flex-wrap gap-1.5">
                      {customer.tags.map((tag) => (
                        <TagChip key={tag.id} tag={tag} />
                      ))}
                    </div>
                  )}
                </div>
                {customer.notes ? (
                  <div className="mt-4">
                    <p className="text-[11px] font-bold uppercase tracking-[0.06em] text-ink-400">Заметки</p>
                    <p className="mt-1.5 whitespace-pre-line rounded-xl bg-amber-50/70 px-3 py-2.5 text-[13px] leading-relaxed text-amber-950">{customer.notes}</p>
                  </div>
                ) : null}
              </section>
              <div className="rounded-2xl border border-ink-950/[0.07] p-4">
                <p className="text-[12px] leading-relaxed text-ink-500">
                  Все изменения карточки, визиты и оплаты сохраняются. Для связи с клиентом используйте телефон или email в шапке карточки, а историю общения ведите во вкладке «Общение».
                </p>
              </div>
            </div>
          ) : null}

          {tab === "visits" ? (
            <section className="rounded-2xl border border-ink-950/[0.07] bg-white">
              <div className="flex items-center justify-between border-b border-ink-950/[0.05] px-4 py-3">
                <h3 className="text-[13.5px] font-extrabold text-ink-950">История визитов</h3>
                {visitsQuery.isFetching ? <Spinner className="h-4 w-4" /> : null}
              </div>
              {visitsQuery.isLoading ? (
                <div className="flex justify-center py-8"><Spinner /></div>
              ) : visitsQuery.isError ? (
                <div className="p-4"><FormError>{errorMessage(visitsQuery.error)}</FormError></div>
              ) : (visitsQuery.data?.length ?? 0) === 0 ? (
                <EmptyState compact icon={<CalendarClock className="h-5 w-5" />} title="Визитов пока не было" description="Запишите клиента на услугу, и история визитов появится здесь." />
              ) : (
                <ul className="divide-y divide-ink-950/[0.05]">
                  {visitsQuery.data?.map((appointment) => (
                    <li key={appointment.id}>
                      <button
                        type="button"
                        onClick={() => onOpenAppointment(appointment.id)}
                        className="flex w-full items-center gap-3 px-4 py-3 text-left transition hover:bg-brand-50/30"
                      >
                        <div className="w-[72px] shrink-0">
                          <p className="text-[12.5px] font-extrabold tabular-nums text-ink-950">{formatDateShort(appointment.starts_at, timeZone)}</p>
                          <p className="text-[11px] font-semibold tabular-nums text-ink-400">{formatTimeShort(appointment.starts_at, timeZone)}</p>
                        </div>
                        <div className="min-w-0 flex-1">
                          <p className="truncate text-[13px] font-bold text-ink-900">{appointment.service_name}</p>
                          <p className="truncate text-[11.5px] text-ink-400">{shortNameOf(appointment.employee)}</p>
                        </div>
                        <div className="flex shrink-0 flex-col items-end gap-1">
                          <AppointmentStatusBadge status={appointment.status} />
                          <span className="text-[12px] font-bold text-ink-700">{formatMoney(appointment.total_due_minor, appointment.currency)}</span>
                        </div>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          ) : null}

          {tab === "payments" ? (
            <section className="rounded-2xl border border-ink-950/[0.07] bg-white">
              <div className="flex items-center justify-between border-b border-ink-950/[0.05] px-4 py-3">
                <h3 className="text-[13.5px] font-extrabold text-ink-950">Оплаты клиента</h3>
                {customerPaymentsQuery.isFetching ? <Spinner className="h-4 w-4" /> : null}
              </div>
              {customerPaymentsQuery.isLoading ? (
                <div className="flex justify-center py-8"><Spinner /></div>
              ) : customerPaymentsQuery.isError ? (
                <div className="p-4"><FormError>{errorMessage(customerPaymentsQuery.error)}</FormError></div>
              ) : (customerPaymentsQuery.data?.length ?? 0) === 0 ? (
                <EmptyState compact icon={<CreditCard className="h-5 w-5" />} title="Оплат пока нет" description="Оплаты появятся здесь после первого платежа по записи." />
              ) : (
                <ul className="divide-y divide-ink-950/[0.05]">
                  {[...(customerPaymentsQuery.data ?? [])]
                    .sort((a, b) => b.paid_at.localeCompare(a.paid_at))
                    .map((payment) => (
                      <li key={payment.id}>
                        <button
                          type="button"
                          onClick={() => payment.appointment_id && onOpenAppointment(payment.appointment_id)}
                          className="flex w-full items-center gap-3 px-4 py-3 text-left transition hover:bg-brand-50/30"
                        >
                          <span
                            className={cn(
                              "flex h-9 w-9 shrink-0 items-center justify-center rounded-xl",
                              payment.kind === "REFUND" ? "bg-violet-50 text-violet-600" : "bg-brand-50 text-brand-700",
                            )}
                          >
                            <CreditCard className="h-4 w-4" />
                          </span>
                          <div className="min-w-0 flex-1">
                            <p className="text-[13px] font-bold text-ink-900">
                              {payment.kind === "REFUND" ? "Возврат" : "Оплата"} · {PAYMENT_METHOD_LABEL[payment.method]}
                            </p>
                            <p className="text-[11.5px] text-ink-400">{formatDateTime(payment.paid_at, timeZone)}</p>
                            {payment.note ? <p className="mt-0.5 truncate text-[12px] text-ink-500">{payment.note}</p> : null}
                          </div>
                          <span className={cn("shrink-0 text-[13.5px] font-extrabold", payment.kind === "REFUND" ? "text-violet-700" : "text-ink-950")}>
                            {payment.kind === "REFUND" ? "−" : "+"}
                            {formatMoney(payment.amount_minor, currency)}
                          </span>
                        </button>
                      </li>
                    ))}
                </ul>
              )}
            </section>
          ) : null}

          {tab === "interactions" ? (
            <InteractionsPanel
              customerId={customer.id}
              queryResult={interactionsQuery}
              currency={currency}
              timeZone={timeZone}
            />
          ) : null}
        </div>
      </Drawer>

      <ConfirmDialog
        open={archiveOpen}
        onOpenChange={setArchiveOpen}
        title="Перенести клиента в архив?"
        description="Архивный клиент скрывается из активного списка по умолчанию, но история визитов и оплат сохраняется. Карточку можно восстановить в любой момент."
        confirmLabel="В архив"
        tone="danger"
        loading={archiveMutation.isPending}
        onConfirm={() => archiveMutation.mutate("ARCHIVED")}
      />
    </>
  );
}

function formatDateShort(value: string, timeZone: string): string {
  const dateKey = dateKeyOf(value, timeZone);
  void dateKey;
  return formatDateTime(value, timeZone);
}

function formatTimeShort(value: string, timeZone: string): string {
  return new Intl.DateTimeFormat("ru-RU", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone }).format(new Date(value));
}

function InfoRow({ label, value }: { label: string; value: string | null }) {
  return (
    <div>
      <dt className="text-[11px] font-bold uppercase tracking-[0.06em] text-ink-400">{label}</dt>
      <dd className="mt-0.5 text-[13px] font-semibold text-ink-800">{value ?? "—"}</dd>
    </div>
  );
}

function StatTile({
  label,
  value,
  hint,
  tone = "default",
}: {
  label: string;
  value: string;
  hint?: string;
  tone?: "default" | "amber";
}) {
  return (
    <div className={cn("rounded-2xl px-3.5 py-3", tone === "amber" ? "bg-amber-50" : "bg-ink-50/80")}>
      <p className="text-[10.5px] font-bold uppercase tracking-[0.06em] text-ink-400">{label}</p>
      <p className={cn("mt-0.5 truncate text-[16px] font-extrabold", tone === "amber" ? "text-amber-900" : "text-ink-950")}>{value}</p>
      {hint ? <p className="mt-0.5 text-[11px] leading-snug text-ink-400">{hint}</p> : null}
    </div>
  );
}

function InteractionsPanel({
  customerId,
  queryResult,
  currency,
  timeZone,
}: {
  customerId: string;
  queryResult: UseQueryResult<Page<Interaction>>;
  currency: string;
  timeZone: string;
}) {
  void currency;
  const qc = useQueryClient();
  const toast = useToast();
  const [type, setType] = useState<Interaction["type"]>("NOTE");
  const [content, setContent] = useState("");
  const [error, setError] = useState<string | null>(null);

  const addMutation = useMutation({
    mutationFn: () => customersApi.addInteraction(customerId, { type, content: content.trim() }),
    onSuccess: () => {
      toast.success("Запись добавлена в историю общения");
      setContent("");
      setError(null);
      void qc.invalidateQueries({ queryKey: ["customer-interactions", customerId] });
    },
    onError: (err) => setError(errorMessage(err)),
  });

  const submit = () => {
    if (!content.trim()) {
      setError("Опишите, о чём шла речь");
      return;
    }
    addMutation.mutate();
  };

  const items = queryResult.data?.items ?? [];

  return (
    <div className="space-y-4">
      <section className="rounded-2xl border border-ink-950/[0.07] bg-white p-4">
        <h3 className="flex items-center gap-2 text-[13.5px] font-extrabold text-ink-950">
          <MessageSquarePlus className="h-4 w-4 text-brand-600" />
          Новая запись
        </h3>
        <div className="mt-3 grid gap-3 sm:grid-cols-[150px_1fr]">
          <Select
            label="Тип"
            value={type}
            onChange={(event) => setType(event.target.value as Interaction["type"])}
            options={Object.entries(INTERACTION_LABEL).map(([value, label]) => ({ value, label }))}
          />
          <Textarea
            label="Содержание"
            value={content}
            rows={2}
            placeholder="Например: позвонили, подтвердили визит; попросила перенести на вечер"
            onChange={(event) => {
              setContent(event.target.value);
              if (error) setError(null);
            }}
          />
        </div>
        {error ? <p className="mt-2 text-xs font-medium text-rose-600">{error}</p> : null}
        <div className="mt-3 flex justify-end">
          <Button variant="secondary" size="sm" loading={addMutation.isPending} onClick={submit} icon={<Plus className="h-3.5 w-3.5" />}>
            Добавить запись
          </Button>
        </div>
      </section>

      <section className="rounded-2xl border border-ink-950/[0.07] bg-white">
        <div className="flex items-center justify-between border-b border-ink-950/[0.05] px-4 py-3">
          <h3 className="text-[13.5px] font-extrabold text-ink-950">История общения</h3>
          {queryResult.isFetching ? <Spinner className="h-4 w-4" /> : null}
        </div>
        {queryResult.isLoading ? (
          <div className="flex justify-center py-8"><Spinner /></div>
        ) : queryResult.isError ? (
          <div className="p-4"><FormError>{errorMessage(queryResult.error)}</FormError></div>
        ) : items.length === 0 ? (
          <EmptyState compact icon={<StickyNote className="h-5 w-5" />} title="Записей пока нет" description="Фиксируйте звонки, сообщения и договорённости, чтобы ничего не потерять." />
        ) : (
          <ul className="divide-y divide-ink-950/[0.05]">
            {items.map((interaction) => (
              <li key={interaction.id} className="px-4 py-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <Badge tone={interaction.type === "CALL" ? "sky" : interaction.type === "MESSAGE" ? "violet" : "neutral"}>
                    {INTERACTION_LABEL[interaction.type]}
                  </Badge>
                  <span className="text-[11.5px] text-ink-400">{formatDateTime(interaction.created_at, timeZone)}</span>
                </div>
                <p className="mt-1.5 whitespace-pre-line text-[13px] leading-relaxed text-ink-700">{interaction.content}</p>
                {interaction.author_full_name ? (
                  <p className="mt-1 text-[11.5px] text-ink-400">{interaction.author_full_name}</p>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

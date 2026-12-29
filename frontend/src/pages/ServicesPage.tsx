import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Briefcase,
  Check,
  Clock,
  FolderPlus,
  Pencil,
  Plus,
  Search,
  Sparkles,
  Trash2,
  Users,
  X,
} from "lucide-react";
import { catalogApi } from "@/api";
import { errorMessage, fieldErrorFrom } from "@/api/errors";
import { Button, IconButton } from "@/components/ui/Button";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { FormError, FormRow, Input, Select, Textarea } from "@/components/ui/Form";
import { Avatar, Badge, EmptyState, Segmented, Spinner, Switch } from "@/components/ui/Misc";
import { Modal } from "@/components/ui/Modal";
import { useDebounced, useEmployeesDirectory } from "@/hooks/useCommon";
import { shortNameOf } from "@/lib/people";
import { durationLabel } from "@/lib/schedule";
import { useToast } from "@/lib/toast";
import { cn, formatMoney, toMajorInput, toMinor } from "@/lib/utils";
import { useAuthStore } from "@/store/auth";
import type { CategoryInput, Employee, Service, ServiceCategory, ServiceInput } from "@/types/api";

type Tab = "services" | "categories";

export function ServicesPage() {
  const qc = useQueryClient();
  const toast = useToast();
  const currency = useAuthStore((state) => state.session?.tenant.currency ?? "RUB");
  const [tab, setTab] = useState<Tab>("services");
  const [q, setQ] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("all");
  const debouncedQ = useDebounced(q, 250);
  const [categoryModal, setCategoryModal] = useState<{ open: boolean; editing: ServiceCategory | null }>({ open: false, editing: null });
  const [serviceModal, setServiceModal] = useState<{ open: boolean; editing: Service | null }>({ open: false, editing: null });
  const [deletingCategory, setDeletingCategory] = useState<ServiceCategory | null>(null);

  const categoriesQuery = useQuery({ queryKey: ["categories"], queryFn: () => catalogApi.categories(), staleTime: 60000 });
  const servicesQuery = useQuery({
    queryKey: ["services", "all"],
    queryFn: async () => (await catalogApi.services({ page_size: 100 })).items,
  });
  const { allEmployees } = useEmployeesDirectory();

  const categories = categoriesQuery.data ?? [];
  const services = servicesQuery.data ?? [];
  const employeeMap = useMemo(() => new Map(allEmployees.map((item) => [item.id, item])), [allEmployees]);

  const deleteCategoryMutation = useMutation({
    mutationFn: (id: string) => catalogApi.removeCategory(id),
    onSuccess: () => {
      toast.success("Категория удалена");
      setDeletingCategory(null);
      void qc.invalidateQueries({ queryKey: ["categories"] });
    },
    onError: (err) => toast.error("Не удалось удалить категорию", errorMessage(err)),
  });

  const toggleActiveMutation = useMutation({
    mutationFn: ({ id, isActive }: { id: string; isActive: boolean }) => catalogApi.updateService(id, { is_active: isActive }),
    onSuccess: (updated) => {
      toast.success(updated.is_active ? "Услуга включена" : "Услуга скрыта из записи", updated.is_active ? undefined : "Клиенты не смогут записаться на неактивную услугу");
      void qc.invalidateQueries({ queryKey: ["services"] });
      void qc.invalidateQueries({ queryKey: ["availability"] });
    },
    onError: (err) => toast.error("Не удалось изменить статус услуги", errorMessage(err)),
  });

  const filtered = useMemo(() => {
    const query = debouncedQ.trim().toLowerCase();
    return services.filter((service) => {
      if (categoryFilter !== "all") {
        if (categoryFilter === "none" ? service.category_id !== null : service.category_id !== categoryFilter) return false;
      }
      if (query && !service.name.toLowerCase().includes(query) && !(service.description ?? "").toLowerCase().includes(query)) return false;
      return true;
    });
  }, [services, categoryFilter, debouncedQ]);

  const grouped = useMemo(() => {
    const order = new Map(categories.map((category) => [category.id, category.sort_order]));
    const groups: Array<{ key: string; title: string; description: string | null; items: Service[] }> = [];
    const byCategory = new Map<string, Service[]>();
    const uncategorized: Service[] = [];
    for (const service of filtered) {
      if (service.category_id) {
        const list = byCategory.get(service.category_id);
        if (list) list.push(service);
        else byCategory.set(service.category_id, [service]);
      } else {
        uncategorized.push(service);
      }
    }
    const sortedCategories = [...categories].sort((a, b) => (order.get(a.id) ?? 0) - (order.get(b.id) ?? 0) || a.name.localeCompare(b.name, "ru"));
    for (const category of sortedCategories) {
      const items = byCategory.get(category.id);
      if (items && items.length > 0) {
        groups.push({ key: category.id, title: category.name, description: category.description, items: items.sort((a, b) => a.name.localeCompare(b.name, "ru")) });
      }
    }
    if (uncategorized.length > 0) {
      groups.push({ key: "none", title: "Без категории", description: "Услуги, не привязанные к категории", items: uncategorized.sort((a, b) => a.name.localeCompare(b.name, "ru")) });
    }
    return groups;
  }, [filtered, categories]);

  const activeCount = services.filter((item) => item.is_active).length;
  const loading = servicesQuery.isLoading || categoriesQuery.isLoading;
  const error = servicesQuery.isError || categoriesQuery.isError;

  return (
    <div className="space-y-4">
      <div className="surface flex flex-col gap-3 p-3.5 sm:p-4">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
          <Segmented
            value={tab}
            onChange={setTab}
            options={[
              { value: "services", label: `Услуги · ${services.length}` },
              { value: "categories", label: `Категории · ${categories.length}` },
            ]}
          />
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" size="md" icon={<FolderPlus className="h-4 w-4" />} onClick={() => setCategoryModal({ open: true, editing: null })}>
              Новая категория
            </Button>
            <Button variant="secondary" size="md" icon={<Plus className="h-4 w-4" />} onClick={() => setServiceModal({ open: true, editing: null })}>
              Новая услуга
            </Button>
          </div>
        </div>
        {tab === "services" ? (
          <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_220px]">
            <Input
              placeholder="Поиск по названию или описанию услуги…"
              leading={<Search className="h-4 w-4" />}
              value={q}
              onChange={(event) => setQ(event.target.value)}
              trailing={
                q ? (
                  <button type="button" aria-label="Очистить поиск" onClick={() => setQ("")} className="flex h-8 w-8 items-center justify-center rounded-lg text-ink-400 hover:bg-ink-50">
                    <X className="h-4 w-4" />
                  </button>
                ) : undefined
              }
            />
            <Select
              value={categoryFilter}
              onChange={(event) => setCategoryFilter(event.target.value)}
              options={[
                { value: "all", label: "Все категории" },
                ...categories.map((category) => ({ value: category.id, label: category.name })),
                { value: "none", label: "Без категории" },
              ]}
            />
          </div>
        ) : null}
      </div>

      {error ? (
        <div className="surface">
          <EmptyState
            icon={<Sparkles className="h-5 w-5" />}
            title="Не удалось загрузить каталог услуг"
            description={errorMessage(servicesQuery.error ?? categoriesQuery.error)}
            action={<Button variant="outline" onClick={() => { void servicesQuery.refetch(); void categoriesQuery.refetch(); }}>Повторить</Button>}
          />
        </div>
      ) : loading ? (
        <div className="surface flex items-center justify-center py-20"><Spinner className="h-6 w-6" /></div>
      ) : tab === "categories" ? (
        <CategoriesTab
          categories={categories}
          services={services}
          currency={currency}
          onEdit={(category) => setCategoryModal({ open: true, editing: category })}
          onDelete={(category) => setDeletingCategory(category)}
          onCreate={() => setCategoryModal({ open: true, editing: null })}
        />
      ) : filtered.length === 0 ? (
        <div className="surface">
          <EmptyState
            icon={<Sparkles className="h-5 w-5" />}
            title={services.length === 0 ? "Услуг пока нет" : "Ничего не найдено"}
            description={services.length === 0 ? "Добавьте первую услугу: название, стоимость, длительность и буферы до и после визита." : "Попробуйте изменить поиск или выбрать другую категорию."}
            action={
              services.length === 0 ? (
                <Button variant="secondary" icon={<Plus className="h-4 w-4" />} onClick={() => setServiceModal({ open: true, editing: null })}>
                  Новая услуга
                </Button>
              ) : (
                <Button variant="outline" onClick={() => { setQ(""); setCategoryFilter("all"); }}>Сбросить фильтры</Button>
              )
            }
          />
        </div>
      ) : (
        <div className="space-y-5">
          <p className="flex flex-wrap items-center gap-2 px-1 text-[12.5px] text-ink-500">
            <Sparkles className="h-4 w-4 text-ink-400" />
            Показано услуг: <span className="font-bold text-ink-900">{filtered.length}</span> из {services.length}
            <span className="text-ink-300">·</span>
            активных <span className="font-bold text-ink-900">{activeCount}</span>
          </p>
          {grouped.map((group) => (
            <section key={group.key}>
              <div className="mb-2.5 flex flex-wrap items-baseline justify-between gap-2 px-1">
                <div>
                  <h2 className="text-[16px] font-extrabold tracking-tight text-ink-950">{group.title}</h2>
                  {group.description ? <p className="mt-0.5 text-[12.5px] text-ink-500">{group.description}</p> : null}
                </div>
                <span className="rounded-full bg-ink-100/80 px-2.5 py-0.5 text-[11.5px] font-bold text-ink-500">
                  {group.items.length}
                </span>
              </div>
              <div className="grid gap-3 lg:grid-cols-2">
                {group.items.map((service) => (
                  <ServiceCard
                    key={service.id}
                    service={service}
                    currency={currency}
                    employeeMap={employeeMap}
                    toggling={toggleActiveMutation.isPending && toggleActiveMutation.variables?.id === service.id}
                    onToggle={(value) => toggleActiveMutation.mutate({ id: service.id, isActive: value })}
                    onEdit={() => setServiceModal({ open: true, editing: service })}
                  />
                ))}
              </div>
            </section>
          ))}
        </div>
      )}

      <CategoryFormModal
        open={categoryModal.open}
        category={categoryModal.editing}
        onClose={() => setCategoryModal({ open: false, editing: null })}
      />
      <ServiceFormModal
        open={serviceModal.open}
        service={serviceModal.editing}
        categories={categories}
        employees={allEmployees}
        currency={currency}
        onClose={() => setServiceModal({ open: false, editing: null })}
      />

      <ConfirmDialog
        open={Boolean(deletingCategory)}
        onOpenChange={(open) => !open && setDeletingCategory(null)}
        title="Удалить категорию?"
        description={
          deletingCategory
            ? `Категория «${deletingCategory.name}» будет удалена. Если в ней есть услуги, сначала перенесите или удалите их.`
            : undefined
        }
        confirmLabel="Удалить"
        tone="danger"
        loading={deleteCategoryMutation.isPending}
        onConfirm={() => {
          if (deletingCategory) deleteCategoryMutation.mutate(deletingCategory.id);
        }}
      />
    </div>
  );
}

// ---------------------------------------------------------------------------
// Categories
// ---------------------------------------------------------------------------

function CategoriesTab({
  categories,
  services,
  currency,
  onEdit,
  onDelete,
  onCreate,
}: {
  categories: ServiceCategory[];
  services: Service[];
  currency: string;
  onEdit: (category: ServiceCategory) => void;
  onDelete: (category: ServiceCategory) => void;
  onCreate: () => void;
}) {
  void currency;
  const counts = useMemo(() => {
    const map = new Map<string, number>();
    for (const service of services) {
      if (service.category_id) map.set(service.category_id, (map.get(service.category_id) ?? 0) + 1);
    }
    return map;
  }, [services]);
  const sorted = [...categories].sort((a, b) => a.sort_order - b.sort_order || a.name.localeCompare(b.name, "ru"));

  if (sorted.length === 0) {
    return (
      <div className="surface">
        <EmptyState
          icon={<FolderPlus className="h-5 w-5" />}
          title="Категорий пока нет"
          description="Категории помогают группировать услуги: например, «Массаж», «СПА», «Косметология»."
          action={
            <Button variant="secondary" icon={<Plus className="h-4 w-4" />} onClick={onCreate}>
              Новая категория
            </Button>
          }
        />
      </div>
    );
  }

  return (
    <div className="surface overflow-hidden">
      <div className="hidden border-b border-ink-950/[0.06] sm:block">
        <table className="w-full text-left">
          <thead>
            <tr className="table-head">
              <th className="px-4 py-2.5">Категория</th>
              <th className="px-4 py-2.5">Услуг</th>
              <th className="px-4 py-2.5">Порядок</th>
              <th className="px-4 py-2.5 text-right">Действия</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-ink-950/[0.05]">
            {sorted.map((category) => (
              <tr key={category.id} className="transition hover:bg-ink-50/50">
                <td className="px-4 py-3">
                  <p className="text-[13.5px] font-bold text-ink-950">{category.name}</p>
                  {category.description ? <p className="mt-0.5 max-w-md text-[12px] text-ink-500">{category.description}</p> : null}
                </td>
                <td className="px-4 py-3 text-[13px] font-semibold text-ink-700">{counts.get(category.id) ?? 0}</td>
                <td className="px-4 py-3 text-[13px] tabular-nums text-ink-500">{category.sort_order}</td>
                <td className="px-4 py-3">
                  <div className="flex justify-end gap-1">
                    <IconButton label="Редактировать категорию" size="icon-sm" variant="outline" onClick={() => onEdit(category)}>
                      <Pencil className="h-3.5 w-3.5" />
                    </IconButton>
                    <IconButton label="Удалить категорию" size="icon-sm" variant="outline" className="text-rose-600 hover:border-rose-200 hover:bg-rose-50" onClick={() => onDelete(category)}>
                      <Trash2 className="h-3.5 w-3.5" />
                    </IconButton>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <ul className="divide-y divide-ink-950/[0.05] sm:hidden">
        {sorted.map((category) => (
          <li key={category.id} className="p-4">
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <p className="text-[14px] font-bold text-ink-950">{category.name}</p>
                {category.description ? <p className="mt-0.5 text-[12.5px] text-ink-500">{category.description}</p> : null}
                <p className="mt-1 text-[11.5px] text-ink-400">Услуг: {counts.get(category.id) ?? 0} · порядок {category.sort_order}</p>
              </div>
              <div className="flex shrink-0 gap-1">
                <IconButton label="Редактировать категорию" size="icon-sm" variant="outline" onClick={() => onEdit(category)}>
                  <Pencil className="h-3.5 w-3.5" />
                </IconButton>
                <IconButton label="Удалить категорию" size="icon-sm" variant="outline" className="text-rose-600 hover:border-rose-200 hover:bg-rose-50" onClick={() => onDelete(category)}>
                  <Trash2 className="h-3.5 w-3.5" />
                </IconButton>
              </div>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

function CategoryFormModal({
  open,
  category,
  onClose,
}: {
  open: boolean;
  category: ServiceCategory | null;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const toast = useToast();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [sortOrder, setSortOrder] = useState("0");
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [initializedFor, setInitializedFor] = useState<string | null>(null);

  const key = category?.id ?? (open ? "new" : null);
  if (open && initializedFor !== key) {
    setInitializedFor(key);
    setName(category?.name ?? "");
    setDescription(category?.description ?? "");
    setSortOrder(String(category?.sort_order ?? 0));
    setError(null);
    setFieldErrors({});
  }
  if (!open && initializedFor !== null) setInitializedFor(null);

  const mutation = useMutation({
    mutationFn: (payload: CategoryInput) => (category ? catalogApi.updateCategory(category.id, payload) : catalogApi.createCategory(payload)),
    onSuccess: () => {
      toast.success(category ? "Категория обновлена" : "Категория добавлена");
      void qc.invalidateQueries({ queryKey: ["categories"] });
      void qc.invalidateQueries({ queryKey: ["services"] });
      onClose();
    },
    onError: (err) => {
      setError(errorMessage(err));
      setFieldErrors({ name: fieldErrorFrom(err, "name") ?? "", sort_order: fieldErrorFrom(err, "sort_order") ?? "" });
    },
  });

  const submit = () => {
    setError(null);
    const errors: Record<string, string> = {};
    if (!name.trim()) errors.name = "Укажите название категории";
    const order = Number(sortOrder);
    if (!Number.isFinite(order) || !Number.isInteger(order) || order < 0) errors.sort_order = "Целое число от 0";
    setFieldErrors(errors);
    if (Object.keys(errors).length) return;
    mutation.mutate({ name: name.trim(), description: description.trim() || null, sort_order: order });
  };

  return (
    <Modal
      open={open}
      onOpenChange={(next) => !next && onClose()}
      title={category ? "Редактировать категорию" : "Новая категория"}
      description="Категории упорядочивают услуги в каталоге и в форме записи."
      size="md"
      footer={
        <>
          <Button variant="outline" onClick={onClose} disabled={mutation.isPending}>Отмена</Button>
          <Button variant="primary" loading={mutation.isPending} onClick={submit}>{category ? "Сохранить" : "Добавить категорию"}</Button>
        </>
      }
    >
      <div className="space-y-4">
        <Input label="Название" required value={name} error={fieldErrors.name || undefined} onChange={(event) => setName(event.target.value)} placeholder="Например, Лечебный массаж" />
        <Textarea label="Описание" value={description} rows={3} maxLength={2000} onChange={(event) => setDescription(event.target.value)} placeholder="Необязательно" />
        <Input label="Порядок сортировки" type="number" min={0} step={1} value={sortOrder} error={fieldErrors.sort_order || undefined} onChange={(event) => setSortOrder(event.target.value)} hint="Меньшее значение — выше в списке" wrapperClassName="sm:w-1/2" />
        {error ? <FormError>{error}</FormError> : null}
      </div>
    </Modal>
  );
}

// ---------------------------------------------------------------------------
// Services
// ---------------------------------------------------------------------------

function ServiceCard({
  service,
  currency,
  employeeMap,
  toggling,
  onToggle,
  onEdit,
}: {
  service: Service;
  currency: string;
  employeeMap: Map<string, Employee>;
  toggling: boolean;
  onToggle: (value: boolean) => void;
  onEdit: () => void;
}) {
  const assigned = service.employee_ids.map((id) => employeeMap.get(id)).filter((item): item is Employee => Boolean(item));
  const totalBlock = service.duration_minutes + service.buffer_before_minutes + service.buffer_after_minutes;
  return (
    <article className={cn("surface flex flex-col p-4 transition sm:p-5", !service.is_active && "bg-ink-50/40")}>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className={cn("text-[15px] font-extrabold tracking-tight", service.is_active ? "text-ink-950" : "text-ink-500")}>{service.name}</h3>
            {!service.is_active ? <Badge>Неактивна</Badge> : null}
          </div>
          {service.description ? <p className="mt-1 line-clamp-2 text-[12.5px] leading-relaxed text-ink-500">{service.description}</p> : null}
        </div>
        <div className="flex shrink-0 flex-col items-end gap-2">
          <p className="text-[17px] font-extrabold tracking-tight text-ink-950">{formatMoney(service.price_minor, service.currency || currency)}</p>
          <Switch checked={service.is_active} onChange={onToggle} disabled={toggling} label={service.is_active ? "Скрыть услугу" : "Включить услугу"} />
        </div>
      </div>

      <div className="mt-3.5 flex flex-wrap items-center gap-2 text-[12px]">
        <span className="inline-flex items-center gap-1 rounded-full bg-ink-50 px-2.5 py-1 font-semibold text-ink-600">
          <Clock className="h-3.5 w-3.5 text-ink-400" />
          {durationLabel(service.duration_minutes)}
        </span>
        <span className="inline-flex items-center gap-1 rounded-full bg-ink-50 px-2.5 py-1 font-semibold text-ink-600" title="Буфер до и после визита резервирует время в расписании">
          <Briefcase className="h-3.5 w-3.5 text-ink-400" />
          +{service.buffer_before_minutes} / +{service.buffer_after_minutes} мин
        </span>
        <span className="text-[11.5px] text-ink-400">блок {durationLabel(totalBlock)}</span>
      </div>

      <div className="mt-3.5 flex flex-1 items-end justify-between gap-3 border-t border-ink-950/[0.06] pt-3.5">
        <div className="min-w-0 flex-1">
          <p className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-[0.06em] text-ink-400">
            <Users className="h-3 w-3" />
            Специалисты
          </p>
          {assigned.length === 0 ? (
            <p className="mt-1.5 text-[12px] font-medium text-amber-700">Не закреплён ни один специалист — записаться нельзя</p>
          ) : (
            <div className="mt-1.5 flex items-center gap-1.5">
              <div className="flex -space-x-2">
                {assigned.slice(0, 4).map((employee) => (
                  <span key={employee.id} className="rounded-full ring-2 ring-white">
                    <Avatar last={employee.last_name} first={employee.first_name} color={employee.color} size="xs" />
                  </span>
                ))}
              </div>
              <span className="truncate text-[12px] font-semibold text-ink-600">
                {assigned.length <= 2 ? assigned.map((item) => shortNameOf(item)).join(", ") : `${assigned.slice(0, 2).map((item) => shortNameOf(item)).join(", ")} +${assigned.length - 2}`}
              </span>
            </div>
          )}
        </div>
        <Button variant="outline" size="sm" icon={<Pencil className="h-3.5 w-3.5" />} onClick={onEdit}>
          Изменить
        </Button>
      </div>
    </article>
  );
}

function ServiceFormModal({
  open,
  service,
  categories,
  employees,
  currency,
  onClose,
}: {
  open: boolean;
  service: Service | null;
  categories: ServiceCategory[];
  employees: Employee[];
  currency: string;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const toast = useToast();
  const [name, setName] = useState("");
  const [categoryId, setCategoryId] = useState("");
  const [description, setDescription] = useState("");
  const [price, setPrice] = useState("");
  const [duration, setDuration] = useState("60");
  const [bufferBefore, setBufferBefore] = useState("10");
  const [bufferAfter, setBufferAfter] = useState("15");
  const [isActive, setIsActive] = useState(true);
  const [employeeIds, setEmployeeIds] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [initializedFor, setInitializedFor] = useState<string | null>(null);
  const [createdService, setCreatedService] = useState<Service | null>(null);

  const key = service?.id ?? (open ? "new" : null);
  if (open && initializedFor !== key) {
    setInitializedFor(key);
    setName(service?.name ?? "");
    setCategoryId(service?.category_id ?? "");
    setDescription(service?.description ?? "");
    setPrice(service ? toMajorInput(service.price_minor) : "");
    setDuration(String(service?.duration_minutes ?? 60));
    setBufferBefore(String(service?.buffer_before_minutes ?? 10));
    setBufferAfter(String(service?.buffer_after_minutes ?? 15));
    setIsActive(service?.is_active ?? true);
    setEmployeeIds(service?.employee_ids ?? []);
    setError(null);
    setFieldErrors({});
    setCreatedService(null);
  }
  if (!open && initializedFor !== null) setInitializedFor(null);

  const mutation = useMutation({
    mutationFn: async (payload: { input: ServiceInput; employeeIds: string[] }) => {
      const saved = service
        ? await catalogApi.updateService(service.id, payload.input)
        : await catalogApi.createService(payload.input);
      const originalIds = service?.employee_ids ?? [];
      const changed =
        originalIds.length !== payload.employeeIds.length || payload.employeeIds.some((id) => !originalIds.includes(id));
      const final = changed ? await catalogApi.setServiceEmployees(saved.id, payload.employeeIds) : saved;
      return final;
    },
    onSuccess: (saved) => {
      toast.success(service ? "Услуга обновлена" : "Услуга добавлена");
      void qc.invalidateQueries({ queryKey: ["services"] });
      void qc.invalidateQueries({ queryKey: ["employees"] });
      void qc.invalidateQueries({ queryKey: ["employee"] });
      void qc.invalidateQueries({ queryKey: ["availability"] });
      void saved;
      onClose();
    },
    onError: (err) => {
      setError(errorMessage(err));
      setFieldErrors({
        name: fieldErrorFrom(err, "name") ?? "",
        price_minor: fieldErrorFrom(err, "price_minor") ?? "",
        duration_minutes: fieldErrorFrom(err, "duration_minutes") ?? "",
        buffer_before_minutes: fieldErrorFrom(err, "buffer_before_minutes") ?? "",
        buffer_after_minutes: fieldErrorFrom(err, "buffer_after_minutes") ?? "",
      });
    },
  });

  const submit = () => {
    setError(null);
    const errors: Record<string, string> = {};
    if (!name.trim()) errors.name = "Укажите название услуги";
    const priceMinor = toMinor(price);
    if (!price.trim()) errors.price_minor = "Укажите стоимость";
    else if (!Number.isFinite(priceMinor) || priceMinor < 0) errors.price_minor = "Некорректная стоимость";
    const durationNumber = Number(duration);
    if (!Number.isInteger(durationNumber) || durationNumber < 5 || durationNumber > 1440) errors.duration_minutes = "Целое число от 5 до 1440 минут";
    const before = Number(bufferBefore);
    if (!Number.isInteger(before) || before < 0 || before > 240) errors.buffer_before_minutes = "Целое число от 0 до 240 минут";
    const after = Number(bufferAfter);
    if (!Number.isInteger(after) || after < 0 || after > 240) errors.buffer_after_minutes = "Целое число от 0 до 240 минут";
    setFieldErrors(errors);
    if (Object.keys(errors).length) return;
    mutation.mutate({
      input: {
        name: name.trim(),
        category_id: categoryId || null,
        description: description.trim() || null,
        price_minor: priceMinor,
        duration_minutes: durationNumber,
        buffer_before_minutes: before,
        buffer_after_minutes: after,
        is_active: isActive,
      },
      employeeIds,
    });
  };

  const activeEmployees = employees.filter((item) => item.status === "ACTIVE" || employeeIds.includes(item.id));

  return (
    <Modal
      open={open}
      onOpenChange={(next) => {
        if (!next) {
          setCreatedService(null);
          onClose();
        }
      }}
      title={service ? "Редактировать услугу" : "Новая услуга"}
      description="Стоимость, длительность и буферы влияют на расчёт свободных слотов и загрузку расписания."
      size="lg"
      footer={
        <>
          <Button variant="outline" onClick={onClose} disabled={mutation.isPending}>Отмена</Button>
          <Button variant="primary" loading={mutation.isPending} onClick={submit}>{service ? "Сохранить изменения" : "Добавить услугу"}</Button>
        </>
      }
    >
      <div className="space-y-4">
        <FormRow>
          <Input label="Название услуги" required value={name} error={fieldErrors.name || undefined} onChange={(event) => setName(event.target.value)} placeholder="Например, Классический массаж спины" />
          <Select
            label="Категория"
            value={categoryId}
            onChange={(event) => setCategoryId(event.target.value)}
            options={[{ value: "", label: "Без категории" }, ...categories.map((category) => ({ value: category.id, label: category.name }))]}
          />
        </FormRow>

        <Textarea label="Описание" value={description} rows={2} maxLength={3000} onChange={(event) => setDescription(event.target.value)} placeholder="Что входит в услугу, показания, особенности" />

        <FormRow>
          <Input
            label={`Стоимость, ${currency === "RUB" ? "₽" : currency}`}
            required
            inputMode="decimal"
            value={price}
            error={fieldErrors.price_minor || undefined}
            onChange={(event) => setPrice(event.target.value)}
            placeholder="3500"
          />
          <Input
            label="Длительность, мин"
            required
            type="number"
            min={5}
            max={1440}
            step={5}
            value={duration}
            error={fieldErrors.duration_minutes || undefined}
            onChange={(event) => setDuration(event.target.value)}
          />
        </FormRow>

        <FormRow>
          <Input
            label="Буфер до визита, мин"
            type="number"
            min={0}
            max={240}
            step={5}
            value={bufferBefore}
            error={fieldErrors.buffer_before_minutes || undefined}
            onChange={(event) => setBufferBefore(event.target.value)}
            hint="Подготовка места и специалиста"
          />
          <Input
            label="Буфер после визита, мин"
            type="number"
            min={0}
            max={240}
            step={5}
            value={bufferAfter}
            error={fieldErrors.buffer_after_minutes || undefined}
            onChange={(event) => setBufferAfter(event.target.value)}
            hint="Уборка, отдых, разговоры с клиентом"
          />
        </FormRow>

        <div className="rounded-2xl border border-ink-950/[0.07] bg-ink-50/40 p-3.5">
          <div className="flex items-center justify-between gap-3">
            <div>
              <p className="text-[13px] font-bold text-ink-900">Услуга активна</p>
              <p className="mt-0.5 text-[12px] text-ink-500">Неактивные услуги скрыты из формы новой записи</p>
            </div>
            <Switch checked={isActive} onChange={setIsActive} label="Услуга активна" />
          </div>
        </div>

        <div>
          <div className="mb-2 flex items-center justify-between gap-2">
            <span className="field-label mb-0">Специалисты, выполняющие услугу</span>
            <span className="text-[11.5px] font-semibold text-ink-400">Выбрано: {employeeIds.length}</span>
          </div>
          {activeEmployees.length === 0 ? (
            <p className="rounded-xl border border-dashed border-ink-950/10 px-3.5 py-3 text-[12.5px] text-ink-500">
              Специалистов пока нет. Добавьте их в разделе «Специалисты», затем вернитесь к назначению услуг.
            </p>
          ) : (
            <div className="grid gap-2 sm:grid-cols-2">
              {activeEmployees.map((employee) => {
                const checked = employeeIds.includes(employee.id);
                return (
                  <button
                    key={employee.id}
                    type="button"
                    onClick={() => setEmployeeIds((prev) => (checked ? prev.filter((id) => id !== employee.id) : [...prev, employee.id]))}
                    className={cn(
                      "flex items-center gap-2.5 rounded-xl border px-3 py-2.5 text-left transition",
                      checked ? "border-brand-300 bg-brand-50/60" : "border-ink-950/10 bg-white hover:border-ink-950/20",
                    )}
                  >
                    <span
                      className={cn(
                        "flex h-5 w-5 shrink-0 items-center justify-center rounded-md border transition",
                        checked ? "border-brand-600 bg-brand-600 text-white" : "border-ink-300 bg-white",
                      )}
                    >
                      {checked ? <Check className="h-3.5 w-3.5" /> : null}
                    </span>
                    <Avatar last={employee.last_name} first={employee.first_name} color={employee.color} size="sm" />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-[13px] font-bold text-ink-900">{shortNameOf(employee)}</span>
                      <span className="block text-[11.5px] text-ink-400">{employee.status === "ACTIVE" ? "Работает" : "Неактивен · уже назначен"}</span>
                    </span>
                  </button>
                );
              })}
            </div>
          )}
        </div>

        {error ? <FormError>{error}</FormError> : null}
        {createdService ? <p className="text-[12px] text-ink-400">Услуга создана.</p> : null}
      </div>
    </Modal>
  );
}

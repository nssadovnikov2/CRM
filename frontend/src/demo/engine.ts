import type {
  Appointment,
  AppointmentAction,
  AppointmentEvent,
  AppointmentEventType,
  AppointmentStatus,
  Customer,
  CustomerDetail,
  CustomerStats,
  DiscountInput,
  Employee,
  EmployeeDetail,
  NotificationDetail,
  NotificationItem,
  NotificationTemplate,
  Page,
  Payment,
  Service,
  ServiceBrief,
  Tag,
  TenantRead,
  TokenResponse,
  UserRead,
} from "@/types/api";
import { ApiError, validationDetails } from "@/api/errors";
import {
  addDaysKey,
  dateKeyOf,
  diffDaysKey,
  formatDateTime,
  weekdayIndex,
  zonedToUtcIso,
} from "@/lib/datetime";
import { randomId, sleep } from "@/lib/utils";
import {
  DEMO_PASSWORD,
  DEMO_PLACEHOLDERS,
  DEMO_STORAGE_KEY,
  DEMO_TENANT_SLUG,
  buildDemoState,
  paymentSummaryFor,
  pricingFor,
} from "./seed";
import type {
  DemoMembership,
  DemoNotification,
  DemoRole,
  DemoState,
  DemoUser,
  Interaction,
  ScheduleRule,
  TimeOff,
} from "./types";

interface RequestOptions {
  query?: Record<string, unknown>;
  body?: unknown;
}

interface SessionInfo {
  user: DemoUser;
  role: DemoRole;
  employeeId: string | null;
}

const CHANNEL_CONFIGURED: Record<string, boolean> = {
  IN_APP: true,
  EMAIL: true,
  SMS: false,
  TELEGRAM: false,
  PUSH: false,
};

const NOTIFICATION_LIST_KEYS: (keyof NotificationItem)[] = [
  "id",
  "template_id",
  "appointment_id",
  "channel",
  "event_type",
  "recipient_type",
  "recipient_user_id",
  "recipient_customer_id",
  "recipient_address",
  "subject",
  "status",
  "scheduled_for",
  "attempts",
  "next_attempt_at",
  "sent_at",
  "read_at",
  "created_at",
];

let memoryState: DemoState | null = null;

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

function loadState(): DemoState {
  if (memoryState) return memoryState;
  try {
    const raw = window.localStorage.getItem(DEMO_STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw) as DemoState;
      if (parsed.version === 1) {
        memoryState = parsed;
        return parsed;
      }
    }
  } catch {
    // corrupted storage — rebuild
  }
  memoryState = buildDemoState();
  saveState();
  return memoryState;
}

function saveState(): void {
  if (!memoryState) return;
  try {
    window.localStorage.setItem(DEMO_STORAGE_KEY, JSON.stringify(memoryState));
  } catch {
    // storage quota or private mode — keep in memory
  }
}

export function resetDemoState(): void {
  memoryState = buildDemoState();
  saveState();
}

export function demoStorageKey(): string {
  return DEMO_STORAGE_KEY;
}

function fail(status: number, code: string, message: string, details?: unknown): never {
  throw new ApiError(status, code, message, details);
}

function sessionInfo(state: DemoState): SessionInfo | null {
  if (!state.sessionUserId) return null;
  const user = state.users.find((item) => item.id === state.sessionUserId);
  const membership = state.memberships.find((item) => item.user_id === state.sessionUserId && item.is_active);
  if (!user || !membership) return null;
  return { user, role: membership.role, employeeId: membership.employee_id };
}

function requireSession(state: DemoState): SessionInfo {
  const session = sessionInfo(state);
  if (!session) fail(401, "UNAUTHORIZED", "Требуется авторизация");
  return session;
}

function requireAdmin(state: DemoState): SessionInfo {
  const session = requireSession(state);
  if (session.role !== "ADMIN") fail(403, "FORBIDDEN", "Недостаточно прав для выполнения операции");
  return session;
}

function publicUser(user: DemoUser): UserRead {
  return { id: user.id, email: user.email, full_name: user.full_name, is_active: user.is_active };
}

function tenantSummary(state: DemoState) {
  const { id, name, slug, timezone, currency } = state.tenant;
  return { id, name, slug, timezone, currency };
}

function tokenResponse(state: DemoState, session: SessionInfo): TokenResponse {
  const membership = state.memberships.find((item) => item.user_id === session.user.id)!;
  return {
    user: publicUser(session.user),
    tenant: tenantSummary(state),
    membership: {
      id: membership.id,
      role: membership.role,
      employee_id: membership.employee_id,
      customer_id: membership.customer_id,
      is_active: membership.is_active,
    },
    access_token: `demo.${session.user.id}`,
    token_type: "bearer",
    expires_in: 900,
  };
}

function nowIso(): string {
  return new Date().toISOString();
}

function paging<T>(items: T[], page: number, pageSize: number): Page<T> {
  const total = items.length;
  const start = (page - 1) * pageSize;
  return { items: items.slice(start, start + pageSize), total, page, page_size: pageSize };
}

function intQuery(query: Record<string, unknown>, key: string, fallback: number, min = 1, max = 100): number {
  const raw = query[key];
  if (raw === undefined || raw === null || raw === "") return fallback;
  const value = Number(raw);
  if (!Number.isInteger(value) || value < min || value > max) {
    fail(422, "VALIDATION_ERROR", "Проверьте параметры запроса", validationDetails([{ path: key, message: `Недопустимое значение параметра ${key}` }]));
  }
  return value;
}

function stringQuery(query: Record<string, unknown>, key: string): string | undefined {
  const value = query[key];
  if (value === undefined || value === null || value === "") return undefined;
  return String(value);
}

function listQuery(query: Record<string, unknown>, key: string): string[] {
  const value = query[key];
  if (value === undefined || value === null || value === "") return [];
  if (Array.isArray(value)) return value.flatMap((item) => String(item).split(",")).filter(Boolean);
  return String(value)
    .split(",")
    .filter(Boolean);
}

function fullName(person: { last_name: string; first_name: string; middle_name?: string | null }): string {
  return [person.last_name, person.first_name, person.middle_name].filter(Boolean).join(" ");
}

function initialsOf(person: { last_name: string; first_name: string }): string {
  return `${person.last_name[0] ?? ""}${person.first_name[0] ?? ""}`.toUpperCase();
}

function normalizeOptional(value: unknown): string | null {
  if (value === null || value === undefined) return null;
  const text = String(value).trim();
  return text || null;
}

function validateRequiredText(fields: Array<[string, unknown, string]>, errors: { path: string; message: string }[]): void {
  for (const [path, value, label] of fields) {
    if (typeof value !== "string" || !value.trim()) errors.push({ path, message: `${label}: обязательное поле` });
  }
}

function throwValidation(errors: { path: string; message: string }[]): never {
  fail(422, "VALIDATION_ERROR", "Проверьте правильность заполнения полей", validationDetails(errors));
}

// ---------------------------------------------------------------------------
// Derived domain helpers
// ---------------------------------------------------------------------------

function summaryOf(state: DemoState, appointmentId: string, totalDueMinor: number) {
  return paymentSummaryFor(totalDueMinor, state.payments, appointmentId);
}

function computeAllowedActions(appointment: Appointment): AppointmentAction[] {
  const now = Date.now();
  const starts = new Date(appointment.starts_at).getTime();
  if (appointment.status === "BOOKED" || appointment.status === "CONFIRMED") {
    const actions: AppointmentAction[] = [];
    if (appointment.status === "BOOKED") actions.push("CONFIRM");
    if (now >= starts) actions.push("COMPLETE", "NO_SHOW");
    actions.push("CANCEL", "EDIT");
    return actions;
  }
  return ["EDIT_COMMENTS"];
}

function decorateAppointment(state: DemoState, appointment: Appointment): Appointment {
  const summary = summaryOf(state, appointment.id, appointment.total_due_minor);
  const customer = state.customers.find((item) => item.id === appointment.customer_id);
  const employee = state.employees.find((item) => item.id === appointment.employee_id);
  const result: Appointment = {
    ...appointment,
    payment_summary: summary,
    allowed_actions: computeAllowedActions(appointment),
  };
  if (customer) {
    result.customer = {
      id: customer.id,
      last_name: customer.last_name,
      first_name: customer.first_name,
      middle_name: customer.middle_name,
      phone: customer.phone,
      email: customer.email,
    };
  }
  if (employee) {
    result.employee = {
      id: employee.id,
      last_name: employee.last_name,
      first_name: employee.first_name,
      middle_name: employee.middle_name,
      color: employee.color,
    };
  }
  return result;
}

function addEvent(
  state: DemoState,
  appointmentId: string,
  type: AppointmentEventType,
  options: {
    from?: AppointmentStatus | null;
    to?: AppointmentStatus | null;
    comment?: string | null;
    changes?: Record<string, unknown> | null;
    actor?: SessionInfo | null;
  } = {},
): AppointmentEvent {
  const event: AppointmentEvent = {
    id: randomId(),
    appointment_id: appointmentId,
    actor_user_id: options.actor?.user.id ?? null,
    actor_full_name: options.actor?.user.full_name ?? null,
    type,
    from_status: options.from ?? null,
    to_status: options.to ?? null,
    comment: options.comment ?? null,
    changes: options.changes ?? null,
    created_at: nowIso(),
  };
  (state.events[appointmentId] ??= []).push(event);
  return event;
}

function templateFor(state: DemoState, code: NotificationTemplate["code"], channel: NotificationTemplate["channel"]) {
  return state.templates.find((item) => item.code === code && item.channel === channel);
}

function renderTemplateText(template: NotificationTemplate, values: Record<string, string>): { subject: string; body: string } {
  const replace = (source: string) =>
    source.replace(/\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}/g, (match, name: string) => values[name] ?? match);
  return { subject: replace(template.subject), body: replace(template.body) };
}

function notificationValues(state: DemoState, appointment: Appointment): Record<string, string> {
  const customer = state.customers.find((item) => item.id === appointment.customer_id);
  const employee = state.employees.find((item) => item.id === appointment.employee_id);
  return {
    customer_name: customer ? fullName(customer) : "",
    service_name: appointment.service_name,
    starts_at_local: formatDateTime(appointment.starts_at, state.tenant.timezone),
    organization_name: state.tenant.name,
    employee_name: employee ? `${employee.last_name} ${employee.first_name}` : "",
  };
}

function createNotification(
  state: DemoState,
  args: {
    appointment: Appointment;
    code: NotificationTemplate["code"];
    channel: NotificationTemplate["channel"];
    recipientType: "USER" | "CUSTOMER";
    recipientAddress: string | null;
    recipientUserId: string | null;
    recipientCustomerId: string | null;
    scheduledFor: Date;
    dedupeBase: string;
  },
): DemoNotification | null {
  const template = templateFor(state, args.code, args.channel);
  if (!template || !template.is_active) return null;
  if (CHANNEL_CONFIGURED[args.channel] === false) {
    // still queued; worker will skip with channel_not_configured
  }
  const values = notificationValues(state, args.appointment);
  const rendered = renderTemplateText(template, values);
  const now = new Date();
  const notification: DemoNotification = {
    id: randomId(),
    template_id: template.id,
    appointment_id: args.appointment.id,
    channel: args.channel,
    event_type: args.code,
    recipient_type: args.recipientType,
    recipient_user_id: args.recipientUserId,
    recipient_customer_id: args.recipientCustomerId,
    recipient_address: args.recipientAddress,
    subject: rendered.subject,
    body: rendered.body,
    payload: { ...values, event_type: args.code, appointment_id: args.appointment.id },
    last_error: null,
    locked_at: null,
    locked_by: null,
    recipient_name:
      args.recipientType === "CUSTOMER"
        ? values.customer_name
        : state.users.find((user) => user.id === args.recipientUserId)?.full_name ?? null,
    status: "PENDING",
    scheduled_for: args.scheduledFor.toISOString(),
    attempts: 0,
    next_attempt_at: null,
    sent_at: null,
    read_at: null,
    created_at: now.toISOString(),
    dedupe_key: `${args.dedupeBase}:${args.channel.toLowerCase()}:${randomId()}`,
  };
  state.notifications.unshift(notification);
  return notification;
}

function customerRecipient(state: DemoState, customer: Customer | undefined, appointment: Appointment, code: NotificationTemplate["code"], dedupeBase: string, scheduledFor: Date): void {
  if (!customer) return;
  if (customer.email) {
    createNotification(state, {
      appointment,
      code,
      channel: "EMAIL",
      recipientType: "CUSTOMER",
      recipientAddress: customer.email,
      recipientUserId: null,
      recipientCustomerId: customer.id,
      scheduledFor,
      dedupeBase: `${dedupeBase}:customer:${customer.id}`,
    });
  }
  const customerUser = state.memberships.find((item) => item.customer_id === customer.id && item.is_active);
  if (customerUser) {
    createNotification(state, {
      appointment,
      code,
      channel: "IN_APP",
      recipientType: "CUSTOMER",
      recipientAddress: null,
      recipientUserId: customerUser.user_id,
      recipientCustomerId: customer.id,
      scheduledFor,
      dedupeBase: `${dedupeBase}:customer:${customer.id}`,
    });
  }
}

function createReminder(state: DemoState, customer: Customer | undefined, appointment: Appointment, revision?: number): void {
  if (!customer) return;
  const hours = state.tenant.reminder_hours_before;
  const scheduled = new Date(new Date(appointment.starts_at).getTime() - hours * 3600000);
  if (scheduled.getTime() <= Date.now()) return;
  const dedupeBase = `appointment:${appointment.id}:reminder:${hours}${revision ? `:rev${revision}${customer.id}` : ""}`;
  customerRecipient(state, customer, appointment, "appointment_reminder", dedupeBase, scheduled);
}

function notifyStaffNewAppointment(state: DemoState, appointment: Appointment, actor: SessionInfo): void {
  const seen = new Set<string>();
  const employeeMembership = state.memberships.find(
    (item) => item.employee_id === appointment.employee_id && item.role === "EMPLOYEE" && item.is_active,
  );
  if (employeeMembership) seen.add(employeeMembership.user_id);
  if (actor.role === "EMPLOYEE" && actor.employeeId === appointment.employee_id) {
    seen.delete(actor.user.id);
  } else if (actor.role === "EMPLOYEE") {
    seen.delete(actor.user.id);
  }
  const admins = state.memberships
    .filter((item) => item.role === "ADMIN" && item.is_active && item.user_id !== actor.user.id)
    .map((item) => item.user_id);
  for (const userId of [...seen, ...admins]) {
    if (userId === actor.user.id) continue;
    const user = state.users.find((item) => item.id === userId);
    if (!user || !user.is_active) continue;
    createNotification(state, {
      appointment,
      code: "staff_new_appointment",
      channel: "IN_APP",
      recipientType: "USER",
      recipientAddress: null,
      recipientUserId: user.id,
      recipientCustomerId: null,
      scheduledFor: new Date(),
      dedupeBase: `appointment:${appointment.id}:booked`,
    });
  }
}

function cancelPendingNotifications(state: DemoState, appointmentId: string): number {
  let count = 0;
  for (const notification of state.notifications) {
    if (notification.appointment_id === appointmentId && notification.status === "PENDING") {
      notification.status = "CANCELLED";
      notification.next_attempt_at = null;
      count += 1;
    }
  }
  return count;
}

function processDueNotifications(state: DemoState): void {
  const now = Date.now();
  let changed = false;
  for (const notification of state.notifications) {
    if (notification.status === "PENDING" && new Date(notification.scheduled_for).getTime() <= now) {
      notification.attempts += 1;
      notification.locked_at = null;
      notification.locked_by = null;
      if (CHANNEL_CONFIGURED[notification.channel] === false) {
        notification.status = "SKIPPED";
        notification.last_error = "channel_not_configured";
        notification.sent_at = null;
      } else {
        notification.status = "SENT";
        notification.sent_at = new Date(now).toISOString();
        notification.last_error = null;
      }
      changed = true;
    }
  }
  if (changed) saveState();
}

function toNotificationRead(notification: DemoNotification): NotificationItem {
  const result = {} as Record<string, unknown>;
  for (const key of NOTIFICATION_LIST_KEYS) result[key] = notification[key];
  return result as unknown as NotificationItem;
}

function toNotificationDetail(notification: DemoNotification): NotificationDetail {
  return { ...notification };
}

function makeAppointmentSnapshot(service: Service, startsAtIso: string, discount?: DiscountInput | null) {
  const startsMs = new Date(startsAtIso).getTime();
  const type = discount?.type ?? "NONE";
  const value = discount?.value ?? 0;
  const pricing = pricingFor(service.price_minor, type, value);
  return {
    starts_at: startsAtIso,
    ends_at: new Date(startsMs + service.duration_minutes * 60000).toISOString(),
    blocked_start_at: new Date(startsMs - service.buffer_before_minutes * 60000).toISOString(),
    blocked_end_at: new Date(startsMs + (service.duration_minutes + service.buffer_after_minutes) * 60000).toISOString(),
    duration_minutes: service.duration_minutes,
    buffer_before_minutes: service.buffer_before_minutes,
    buffer_after_minutes: service.buffer_after_minutes,
    base_price_minor: service.price_minor,
    currency: service.currency,
    discount_type: type,
    discount_value: value,
    discount_amount_minor: pricing.discount_amount_minor,
    total_due_minor: pricing.total_due_minor,
  };
}

function hasConflict(
  state: DemoState,
  employeeId: string,
  blockedStart: string,
  blockedEnd: string,
  excludeAppointmentId?: string,
): boolean {
  const start = new Date(blockedStart).getTime();
  const end = new Date(blockedEnd).getTime();
  return state.appointments.some(
    (item) =>
      item.id !== excludeAppointmentId &&
      item.employee_id === employeeId &&
      (item.status === "BOOKED" || item.status === "CONFIRMED") &&
      new Date(item.blocked_start_at).getTime() < end &&
      new Date(item.blocked_end_at).getTime() > start,
  );
}

// ---------------------------------------------------------------------------
// Availability
// ---------------------------------------------------------------------------

function minutesOf(hhmm: string): number {
  const [h, m] = hhmm.split(":").map(Number);
  return h * 60 + m;
}

function intervalsForDay(state: DemoState, employeeId: string, dateKey: string) {
  const schedule = state.schedules[employeeId];
  if (!schedule) return { work: [] as [number, number][], breaks: [] as [number, number][] };
  const timeOff = schedule.time_off.find((item) => dateKey >= item.start_date && dateKey <= item.end_date);
  if (timeOff) return { work: [], breaks: [] };
  const override = schedule.overrides.find((item) => item.date === dateKey);
  if (override) {
    if (override.kind === "DAY_OFF") return { work: [], breaks: [] };
    return {
      work: override.intervals.filter((i) => i.kind === "WORK").map((i) => [minutesOf(i.start_time), minutesOf(i.end_time)] as [number, number]),
      breaks: override.intervals.filter((i) => i.kind === "BREAK").map((i) => [minutesOf(i.start_time), minutesOf(i.end_time)] as [number, number]),
    };
  }
  const weekday = weekdayIndex(dateKey);
  const dayRules = schedule.weekly_rules.filter((rule) => rule.weekday === weekday);
  return {
    work: dayRules.filter((r) => r.kind === "WORK").map((r) => [minutesOf(r.start_time), minutesOf(r.end_time)] as [number, number]),
    breaks: dayRules.filter((r) => r.kind === "BREAK").map((r) => [minutesOf(r.start_time), minutesOf(r.end_time)] as [number, number]),
  };
}

function overlaps(aStart: number, aEnd: number, bStart: number, bEnd: number): boolean {
  return aStart < bEnd && aEnd > bStart;
}

// ---------------------------------------------------------------------------
// Handler
// ---------------------------------------------------------------------------

export async function demoRequest<T>(method: string, path: string, options: RequestOptions = {}): Promise<T> {
  await sleep(90 + Math.random() * 140);
  const state = loadState();
  const query = options.query ?? {};
  const body = (options.body ?? {}) as Record<string, unknown>;
  const cleanPath = path.replace(/^\/+|\/+$/g, "");
  const segments = cleanPath.split("/").filter(Boolean);
  const m = method.toUpperCase();
  const result = route(state, m, segments, query, body);
  return clone(result) as T;
}

function route(
  state: DemoState,
  method: string,
  segments: string[],
  query: Record<string, unknown>,
  body: Record<string, unknown>,
): unknown {
  const [first, second, third, fourth] = segments;

  // ---------- Auth ----------
  if (first === "auth") {
    if (second === "login" && method === "POST") {
      const email = String(body.email ?? "").trim().toLowerCase();
      const password = String(body.password ?? "");
      const slug = body.tenant_slug ? String(body.tenant_slug).trim().toLowerCase() : null;
      if (slug && slug !== DEMO_TENANT_SLUG) {
        fail(401, "INVALID_CREDENTIALS", "Неверный email или пароль");
      }
      const user = state.users.find((item) => item.email.toLowerCase() === email);
      if (!user || !user.is_active || password !== user.password) {
        fail(401, "INVALID_CREDENTIALS", "Неверный email или пароль");
      }
      state.sessionUserId = user.id;
      saveState();
      const session = sessionInfo(state)!;
      return tokenResponse(state, session);
    }
    if (second === "refresh" && method === "POST") {
      const session = sessionInfo(state);
      if (!session) fail(401, "UNAUTHORIZED", "Сессия истекла. Войдите снова.");
      return tokenResponse(state, session);
    }
    if (second === "logout" && method === "POST") {
      state.sessionUserId = null;
      saveState();
      return null;
    }
    if (second === "me" && method === "GET") {
      const session = requireSession(state);
      const membership = state.memberships.find((item) => item.user_id === session.user.id)!;
      return {
        user: publicUser(session.user),
        tenant: tenantSummary(state),
        membership: {
          id: membership.id,
          role: membership.role,
          employee_id: membership.employee_id,
          customer_id: membership.customer_id,
          is_active: membership.is_active,
        },
      };
    }
    if (second === "switch-tenant") fail(404, "NOT_FOUND", "Организация не найдена");
  }

  const session = requireSession(state);

  // ---------- Tenant ----------
  if (first === "tenant" && !second) {
    if (method === "GET") return state.tenant;
    if (method === "PATCH") {
      requireAdmin(state);
      const errors: { path: string; message: string }[] = [];
      const updated: TenantRead = { ...state.tenant };
      const textFields: Array<[keyof TenantRead, string]> = [
        ["name", "Название"],
        ["description", "Описание"],
        ["contact_email", "Email"],
        ["contact_phone", "Телефон"],
        ["address", "Адрес"],
      ];
      for (const [field, label] of textFields) {
        if (field in body) {
          const value = body[field];
          if (field === "name") {
            if (typeof value !== "string" || !value.trim()) {
              errors.push({ path: field, message: `${label}: обязательное поле` });
            } else {
              (updated[field] as string) = value.trim().slice(0, 200);
            }
          } else {
            const text = normalizeOptional(value);
            (updated[field] as string | null) = text;
          }
        }
      }
      const numericFields: Array<[keyof TenantRead, number, number, string]> = [
        ["slot_step_minutes", 5, 240, "Шаг слотов"],
        ["min_lead_minutes", 0, 43200, "Минимальное время до записи"],
        ["max_advance_days", 1, 365, "Горизонт записи"],
        ["reminder_hours_before", 1, 168, "Напоминание"],
        ["cancellation_cutoff_hours", 0, 168, "Дедлайн отмены"],
      ];
      for (const [field, min, max, label] of numericFields) {
        if (field in body) {
          const value = Number(body[field]);
          if (!Number.isInteger(value) || value < min || value > max) {
            errors.push({ path: field, message: `${label}: значение от ${min} до ${max}` });
          } else {
            (updated[field] as number) = value;
          }
        }
      }
      if ("timezone" in body) {
        const tz = String(body.timezone ?? "").trim();
        try {
          new Intl.DateTimeFormat("ru-RU", { timeZone: tz }).format();
          if (!tz) throw new Error("empty");
          updated.timezone = tz;
        } catch {
          errors.push({ path: "timezone", message: "Укажите корректный часовой пояс" });
        }
      }
      if ("currency" in body) {
        const currency = String(body.currency ?? "").trim().toUpperCase();
        if (!/^[A-Z]{3}$/.test(currency)) errors.push({ path: "currency", message: "Код валюты из трёх букв" });
        else updated.currency = currency;
      }
      if (errors.length) throwValidation(errors);
      updated.updated_at = nowIso();
      state.tenant = updated;
      saveState();
      return updated;
    }
  }

  // ---------- Users ----------
  if (first === "users" && !second && method === "POST") {
    requireAdmin(state);
    const errors: { path: string; message: string }[] = [];
    const email = String(body.email ?? "").trim().toLowerCase();
    const fullName = String(body.full_name ?? "").trim();
    const password = String(body.password ?? "");
    const role = body.role === "ADMIN" || body.role === "CUSTOMER" || body.role === "EMPLOYEE" ? body.role : null;
    const employeeId = body.employee_id ? String(body.employee_id) : null;
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) errors.push({ path: "email", message: "Некорректный email" });
    if (!fullName) errors.push({ path: "full_name", message: "ФИО: обязательное поле" });
    if (password.length < 10) errors.push({ path: "password", message: "Пароль должен быть не короче 10 символов" });
    if (!role || role !== "EMPLOYEE") errors.push({ path: "role", message: "В демо-режиме можно создать доступ только специалисту" });
    if (role === "EMPLOYEE" && !employeeId) errors.push({ path: "employee_id", message: "Не указан профиль сотрудника" });
    if (errors.length) throwValidation(errors);
    if (state.users.some((item) => item.email.toLowerCase() === email)) {
      fail(409, "DUPLICATE_EMAIL", "Пользователь с таким email уже существует");
    }
    if (employeeId && state.memberships.some((item) => item.employee_id === employeeId && item.is_active)) {
      fail(409, "LINKED_ACCOUNT_EXISTS", "У сотрудника уже есть учётная запись");
    }
    const user: DemoUser = {
      id: randomId(),
      email,
      full_name: fullName,
      is_active: true,
      password,
    };
    state.users.push(user);
    const membership: DemoMembership = {
      id: randomId(),
      user_id: user.id,
      role: role ?? "EMPLOYEE",
      employee_id: employeeId,
      customer_id: null,
      is_active: true,
    };
    state.memberships.push(membership);
    saveState();
    return {
      id: user.id,
      membership_id: membership.id,
      email: user.email,
      full_name: user.full_name,
      role: membership.role,
      employee_id: membership.employee_id,
      customer_id: membership.customer_id,
      is_active: true,
      last_login_at: null,
      created_at: nowIso(),
    };
  }
  if (first === "users" && second && third === "reset-password" && method === "POST") {
    requireAdmin(state);
    const user = state.users.find((item) => item.id === second);
    if (!user) fail(404, "NOT_FOUND", "Пользователь не найден");
    const newPassword = String(body.new_password ?? "");
    if (newPassword.length < 10) throwValidation([{ path: "new_password", message: "Пароль должен быть не короче 10 символов" }]);
    user.password = newPassword;
    saveState();
    return null;
  }
  if (first === "users" && !second && method === "GET") {
    requireAdmin(state);
    const page = intQuery(query, "page", 1);
    const pageSize = intQuery(query, "page_size", 20, 1, 100);
    const q = (stringQuery(query, "q") ?? "").toLowerCase();
    const items = state.memberships
      .map((membership) => {
        const user = state.users.find((item) => item.id === membership.user_id);
        if (!user) return null;
        return {
          id: user.id,
          membership_id: membership.id,
          email: user.email,
          full_name: user.full_name,
          role: membership.role,
          employee_id: membership.employee_id,
          customer_id: membership.customer_id,
          is_active: user.is_active && membership.is_active,
          last_login_at: null,
          created_at: state.tenant.created_at,
        };
      })
      .filter((item): item is NonNullable<typeof item> => item !== null)
      .filter((item) => !q || item.email.toLowerCase().includes(q) || item.full_name.toLowerCase().includes(q));
    return paging(items, page, pageSize);
  }

  // ---------- Tags ----------
  if (first === "tags") {
    if (!second && method === "GET") return state.tags;
    if (!second && method === "POST") {
      requireAdmin(state);
      const name = String(body.name ?? "").trim();
      if (!name) throwValidation([{ path: "name", message: "Название тега: обязательное поле" }]);
      if (state.tags.some((tag) => tag.name.toLowerCase() === name.toLowerCase())) {
        fail(409, "DUPLICATE_NAME", "Тег с таким названием уже существует");
      }
      const tag: Tag = {
        id: randomId(),
        name,
        color: String(body.color ?? "#64748B"),
        created_at: nowIso(),
        updated_at: nowIso(),
      };
      state.tags.push(tag);
      saveState();
      return tag;
    }
    if (second && method === "PATCH") {
      requireAdmin(state);
      const tag = state.tags.find((item) => item.id === second);
      if (!tag) fail(404, "NOT_FOUND", "Тег не найден");
      const name = body.name !== undefined ? String(body.name).trim() : tag.name;
      if (!name) throwValidation([{ path: "name", message: "Название тега: обязательное поле" }]);
      if (state.tags.some((item) => item.id !== tag.id && item.name.toLowerCase() === name.toLowerCase())) {
        fail(409, "DUPLICATE_NAME", "Тег с таким названием уже существует");
      }
      tag.name = name;
      if (body.color !== undefined) tag.color = String(body.color);
      tag.updated_at = nowIso();
      state.customers.forEach((customer) => {
        customer.tags = customer.tags.map((item) => (item.id === tag.id ? { ...tag } : item));
      });
      saveState();
      return tag;
    }
    if (second && method === "DELETE") {
      requireAdmin(state);
      const index = state.tags.findIndex((item) => item.id === second);
      if (index < 0) fail(404, "NOT_FOUND", "Тег не найден");
      state.tags.splice(index, 1);
      state.customers.forEach((customer) => {
        customer.tags = customer.tags.filter((item) => item.id !== second);
      });
      saveState();
      return null;
    }
  }

  // ---------- Customers ----------
  if (first === "customers") {
    if (!second && method === "GET") {
      const page = intQuery(query, "page", 1);
      const pageSize = intQuery(query, "page_size", 20, 1, 100);
      const q = (stringQuery(query, "q") ?? "").trim().toLowerCase();
      const qDigits = q.replace(/\D/g, "");
      const status = stringQuery(query, "status");
      const tagId = stringQuery(query, "tag_id");
      const sort = stringQuery(query, "sort") ?? "-created_at";
      let items = [...state.customers];
      if (status) items = items.filter((item) => item.status === status);
      if (tagId) items = items.filter((item) => item.tags.some((tag) => tag.id === tagId));
      if (q) {
        items = items.filter((item) => {
          const haystack = `${item.last_name} ${item.first_name} ${item.middle_name ?? ""} ${item.email ?? ""}`.toLowerCase();
          const phoneDigits = (item.phone ?? "").replace(/\D/g, "");
          return haystack.includes(q) || (qDigits.length >= 3 && phoneDigits.includes(qDigits));
        });
      }
      items.sort((a, b) => {
        switch (sort) {
          case "created_at":
            return a.created_at.localeCompare(b.created_at);
          case "last_name":
            return a.last_name.localeCompare(b.last_name, "ru");
          case "-last_name":
            return b.last_name.localeCompare(a.last_name, "ru");
          default:
            return b.created_at.localeCompare(a.created_at);
        }
      });
      return paging(items, page, pageSize);
    }
    if (!second && method === "POST") {
      const errors: { path: string; message: string }[] = [];
      validateRequiredText(
        [
          ["last_name", body.last_name, "Фамилия"],
          ["first_name", body.first_name, "Имя"],
        ],
        errors,
      );
      const email = normalizeOptional(body.email);
      if (email && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) errors.push({ path: "email", message: "Некорректный email" });
      if (errors.length) throwValidation(errors);
      const phone = normalizeOptional(body.phone);
      if (phone) {
        const digits = phone.replace(/\D/g, "");
        if (state.customers.some((item) => (item.phone ?? "").replace(/\D/g, "") === digits) && digits.length >= 6) {
          fail(409, "DUPLICATE_PHONE", "Клиент с таким телефоном уже существует");
        }
      }
      const tagIds = Array.isArray(body.tag_ids) ? body.tag_ids.map(String) : [];
      const customer: Customer = {
        id: randomId(),
        last_name: String(body.last_name).trim(),
        first_name: String(body.first_name).trim(),
        middle_name: normalizeOptional(body.middle_name),
        phone,
        email,
        birth_date: normalizeOptional(body.birth_date),
        notes: String(body.notes ?? "").trim(),
        status: "ACTIVE",
        tags: state.tags.filter((tag) => tagIds.includes(tag.id)),
        created_at: nowIso(),
        updated_at: nowIso(),
      };
      state.customers.push(customer);
      saveState();
      return customer;
    }
    if (second && !third) {
      const customer = state.customers.find((item) => item.id === second);
      if (!customer) fail(404, "NOT_FOUND", "Клиент не найден");
      if (method === "GET") return customerDetail(state, customer);
      if (method === "PATCH") {
        const errors: { path: string; message: string }[] = [];
        const next: Customer = { ...customer };
        for (const field of ["last_name", "first_name"] as const) {
          if (field in body) {
            const value = body[field];
            if (typeof value !== "string" || !value.trim()) errors.push({ path: field, message: field === "last_name" ? "Фамилия: обязательное поле" : "Имя: обязательное поле" });
            else next[field] = value.trim();
          }
        }
        if ("middle_name" in body) next.middle_name = normalizeOptional(body.middle_name);
        if ("phone" in body) {
          const phone = normalizeOptional(body.phone);
          if (phone) {
            const digits = phone.replace(/\D/g, "");
            if (digits.length >= 6 && state.customers.some((item) => item.id !== customer.id && (item.phone ?? "").replace(/\D/g, "") === digits)) {
              fail(409, "DUPLICATE_PHONE", "Клиент с таким телефоном уже существует");
            }
          }
          next.phone = phone;
        }
        if ("email" in body) {
          const email = normalizeOptional(body.email);
          if (email && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) errors.push({ path: "email", message: "Некорректный email" });
          next.email = email;
        }
        if ("birth_date" in body) next.birth_date = normalizeOptional(body.birth_date);
        if ("notes" in body) next.notes = String(body.notes ?? "").trim();
        if ("status" in body) {
          if (body.status === "ACTIVE" || body.status === "ARCHIVED") next.status = body.status;
        }
        if ("tag_ids" in body) {
          const ids = Array.isArray(body.tag_ids) ? body.tag_ids.map(String) : [];
          next.tags = state.tags.filter((tag) => ids.includes(tag.id));
        }
        if (errors.length) throwValidation(errors);
        if (session.role !== "ADMIN" && next.status === "ARCHIVED" && customer.status !== "ARCHIVED") {
          fail(403, "FORBIDDEN", "Архивировать клиентов может только администратор");
        }
        next.updated_at = nowIso();
        Object.assign(customer, next);
        saveState();
        return customer;
      }
    }
    if (second && third === "interactions") {
      const customer = state.customers.find((item) => item.id === second);
      if (!customer) fail(404, "NOT_FOUND", "Клиент не найден");
      if (method === "GET") {
        const page = intQuery(query, "page", 1);
        const pageSize = intQuery(query, "page_size", 20, 1, 100);
        const items = state.interactions
          .filter((item) => item.customer_id === customer.id)
          .sort((a, b) => b.created_at.localeCompare(a.created_at));
        return paging(items, page, pageSize);
      }
      if (method === "POST") {
        const content = String(body.content ?? "").trim();
        if (!content) throwValidation([{ path: "content", message: "Содержание: обязательное поле" }]);
        const interaction: Interaction = {
          id: randomId(),
          customer_id: customer.id,
          type: (body.type as Interaction["type"]) ?? "NOTE",
          content,
          author_user_id: session.user.id,
          author_full_name: session.user.full_name,
          created_at: nowIso(),
        };
        state.interactions.push(interaction);
        saveState();
        return interaction;
      }
    }
    if (second && third === "stats" && method === "GET") {
      const customer = state.customers.find((item) => item.id === second);
      if (!customer) fail(404, "NOT_FOUND", "Клиент не найден");
      return customerStats(state, customer.id);
    }
  }

  // ---------- Employees ----------
  if (first === "employees") {
    if (!second && method === "GET") {
      requireAdmin(state);
      const page = intQuery(query, "page", 1);
      const pageSize = intQuery(query, "page_size", 20, 1, 100);
      const q = (stringQuery(query, "q") ?? "").toLowerCase();
      const status = stringQuery(query, "status");
      const serviceId = stringQuery(query, "service_id");
      let items = [...state.employees];
      if (status) items = items.filter((item) => item.status === status);
      if (serviceId) items = items.filter((item) => item.service_ids.includes(serviceId));
      if (q) items = items.filter((item) => fullName(item).toLowerCase().includes(q) || (item.email ?? "").toLowerCase().includes(q) || (item.phone ?? "").replace(/\D/g, "").includes(q.replace(/\D/g, "")));
      items.sort((a, b) => a.last_name.localeCompare(b.last_name, "ru"));
      return paging(items, page, pageSize);
    }
    if (!second && method === "POST") {
      requireAdmin(state);
      const errors: { path: string; message: string }[] = [];
      validateRequiredText(
        [
          ["last_name", body.last_name, "Фамилия"],
          ["first_name", body.first_name, "Имя"],
        ],
        errors,
      );
      if (errors.length) throwValidation(errors);
      const employee: Employee = {
        id: randomId(),
        last_name: String(body.last_name).trim(),
        first_name: String(body.first_name).trim(),
        middle_name: normalizeOptional(body.middle_name),
        phone: normalizeOptional(body.phone),
        email: normalizeOptional(body.email),
        specializations: Array.isArray(body.specializations) ? body.specializations.map(String) : [],
        bio: normalizeOptional(body.bio),
        color: String(body.color ?? "#0F8460"),
        status: (body.status as Employee["status"]) ?? "ACTIVE",
        service_ids: [],
        created_at: nowIso(),
        updated_at: nowIso(),
      };
      state.employees.push(employee);
      state.schedules[employee.id] = { weekly_rules: buildDefaultWeekly(), overrides: [], time_off: [] };
      saveState();
      return employeeDetail(state, employee);
    }
    if (second && !third) {
      const employee = state.employees.find((item) => item.id === second);
      if (!employee) fail(404, "NOT_FOUND", "Сотрудник не найден");
      if (session.role === "EMPLOYEE" && session.employeeId !== employee.id) {
        fail(403, "FORBIDDEN", "Сотрудник может просматривать только свой профиль");
      }
      if (method === "GET") return employeeDetail(state, employee);
      if (method === "PATCH") {
        requireAdmin(state);
        const errors: { path: string; message: string }[] = [];
        const fields = ["last_name", "first_name"] as const;
        for (const field of fields) {
          if (field in body) {
            const value = body[field];
            if (typeof value !== "string" || !value.trim()) errors.push({ path: field, message: "Обязательное поле" });
            else employee[field] = value.trim();
          }
        }
        if (errors.length) throwValidation(errors);
        if ("middle_name" in body) employee.middle_name = normalizeOptional(body.middle_name);
        if ("phone" in body) employee.phone = normalizeOptional(body.phone);
        if ("email" in body) employee.email = normalizeOptional(body.email);
        if ("specializations" in body) employee.specializations = Array.isArray(body.specializations) ? body.specializations.map(String) : [];
        if ("bio" in body) employee.bio = normalizeOptional(body.bio);
        if ("color" in body) employee.color = String(body.color);
        if ("status" in body && body.status) employee.status = body.status as Employee["status"];
        employee.updated_at = nowIso();
        saveState();
        return employeeDetail(state, employee);
      }
    }
    if (second && third === "services" && method === "PUT") {
      requireAdmin(state);
      const employee = state.employees.find((item) => item.id === second);
      if (!employee) fail(404, "NOT_FOUND", "Сотрудник не найден");
      const serviceIds = Array.isArray(body.service_ids) ? body.service_ids.map(String) : [];
      state.services.forEach((service) => {
        service.employee_ids = service.employee_ids.filter((id) => id !== employee.id);
        if (serviceIds.includes(service.id)) service.employee_ids.push(employee.id);
      });
      employee.service_ids = state.services.filter((service) => service.employee_ids.includes(employee.id)).map((service) => service.id);
      employee.updated_at = nowIso();
      saveState();
      return employeeDetail(state, employee);
    }
    if (second && third === "schedule" && !fourth && method === "GET") {
      const employee = state.employees.find((item) => item.id === second);
      if (!employee) fail(404, "NOT_FOUND", "Сотрудник не найден");
      return { employee_id: employee.id, ...state.schedules[employee.id] };
    }
    if (second && third === "schedule" && fourth === "weekly" && method === "PUT") {
      requireAdmin(state);
      const employee = state.employees.find((item) => item.id === second);
      if (!employee) fail(404, "NOT_FOUND", "Сотрудник не найден");
      const rules = Array.isArray(body.rules) ? body.rules : [];
      const weekly_rules: ScheduleRule[] = [];
      const errors: { path: string; message: string }[] = [];
      rules.forEach((raw, index) => {
        const item = raw as Record<string, unknown>;
        const weekday = Number(item.weekday);
        const start = String(item.start_time ?? "");
        const end = String(item.end_time ?? "");
        const kind = item.kind === "BREAK" ? "BREAK" : "WORK";
        if (!Number.isInteger(weekday) || weekday < 0 || weekday > 6) errors.push({ path: `rules.${index}.weekday`, message: "Некорректный день недели" });
        if (!/^\d{2}:\d{2}$/.test(start) || !/^\d{2}:\d{2}$/.test(end)) errors.push({ path: `rules.${index}.start_time`, message: "Время в формате ЧЧ:ММ" });
        else if (minutesOf(start) >= minutesOf(end)) errors.push({ path: `rules.${index}.end_time`, message: "Начало должно быть раньше окончания" });
        weekly_rules.push({ id: randomId(), weekday, start_time: start, end_time: end, kind });
      });
      if (errors.length) throwValidation(errors);
      state.schedules[employee.id].weekly_rules = weekly_rules;
      saveState();
      return weekly_rules;
    }
    if (second && third === "time-off") {
      const employee = state.employees.find((item) => item.id === second);
      if (!employee) fail(404, "NOT_FOUND", "Сотрудник не найден");
      const schedule = state.schedules[employee.id];
      if (!fourth && method === "GET") return [...schedule.time_off].sort((a, b) => a.start_date.localeCompare(b.start_date));
      if (!fourth && method === "POST") {
        requireAdmin(state);
        const start = String(body.start_date ?? "");
        const end = String(body.end_date ?? start);
        const errors: { path: string; message: string }[] = [];
        if (!/^\d{4}-\d{2}-\d{2}$/.test(start)) errors.push({ path: "start_date", message: "Укажите дату начала" });
        if (!/^\d{4}-\d{2}-\d{2}$/.test(end)) errors.push({ path: "end_date", message: "Укажите дату окончания" });
        if (!errors.length && start > end) errors.push({ path: "end_date", message: "Дата начала не может быть позже даты окончания" });
        if (errors.length) throwValidation(errors);
        const item: TimeOff = {
          id: randomId(),
          employee_id: employee.id,
          start_date: start,
          end_date: end,
          reason: normalizeOptional(body.reason),
          created_at: nowIso(),
        };
        schedule.time_off.push(item);
        saveState();
        return item;
      }
      if (fourth && method === "DELETE") {
        requireAdmin(state);
        const index = schedule.time_off.findIndex((item) => item.id === fourth);
        if (index < 0) fail(404, "NOT_FOUND", "Отсутствие не найдено");
        schedule.time_off.splice(index, 1);
        saveState();
        return null;
      }
    }
  }

  // ---------- Categories ----------
  if (first === "service-categories") {
    if (!second && method === "GET") return [...state.categories].sort((a, b) => a.sort_order - b.sort_order || a.name.localeCompare(b.name, "ru"));
    if (!second && method === "POST") {
      requireAdmin(state);
      const name = String(body.name ?? "").trim();
      if (!name) throwValidation([{ path: "name", message: "Название категории: обязательное поле" }]);
      if (state.categories.some((item) => item.name.toLowerCase() === name.toLowerCase())) fail(409, "DUPLICATE_NAME", "Категория с таким названием уже существует");
      const category = {
        id: randomId(),
        name,
        description: normalizeOptional(body.description),
        sort_order: Number(body.sort_order ?? 0),
        created_at: nowIso(),
        updated_at: nowIso(),
      };
      state.categories.push(category);
      saveState();
      return category;
    }
    if (second && method === "PATCH") {
      requireAdmin(state);
      const category = state.categories.find((item) => item.id === second);
      if (!category) fail(404, "NOT_FOUND", "Категория не найдена");
      if (body.name !== undefined) {
        const name = String(body.name).trim();
        if (!name) throwValidation([{ path: "name", message: "Название категории: обязательное поле" }]);
        if (state.categories.some((item) => item.id !== category.id && item.name.toLowerCase() === name.toLowerCase())) fail(409, "DUPLICATE_NAME", "Категория с таким названием уже существует");
        category.name = name;
        state.services.forEach((service) => {
          if (service.category_id === category.id) service.category_name = name;
        });
      }
      if ("description" in body) category.description = normalizeOptional(body.description);
      if (body.sort_order !== undefined) category.sort_order = Number(body.sort_order);
      category.updated_at = nowIso();
      saveState();
      return category;
    }
    if (second && method === "DELETE") {
      requireAdmin(state);
      const index = state.categories.findIndex((item) => item.id === second);
      if (index < 0) fail(404, "NOT_FOUND", "Категория не найдена");
      if (state.services.some((service) => service.category_id === second)) fail(409, "DEPENDENT_ENTITIES_EXIST", "В категории есть услуги. Сначала перенесите или удалите их.");
      state.categories.splice(index, 1);
      saveState();
      return null;
    }
  }

  // ---------- Services ----------
  if (first === "services") {
    if (!second && method === "GET") {
      const page = intQuery(query, "page", 1);
      const pageSize = intQuery(query, "page_size", 50, 1, 100);
      const q = (stringQuery(query, "q") ?? "").toLowerCase();
      const categoryId = stringQuery(query, "category_id");
      const employeeId = stringQuery(query, "employee_id");
      const isActive = stringQuery(query, "is_active");
      let items = [...state.services];
      if (q) items = items.filter((item) => item.name.toLowerCase().includes(q));
      if (categoryId) items = items.filter((item) => item.category_id === categoryId);
      if (employeeId) items = items.filter((item) => item.employee_ids.includes(employeeId));
      if (isActive === "true") items = items.filter((item) => item.is_active);
      if (isActive === "false") items = items.filter((item) => !item.is_active);
      const order = new Map(state.categories.map((item) => [item.id, item.sort_order]));
      items.sort((a, b) => (order.get(a.category_id ?? "") ?? 999) - (order.get(b.category_id ?? "") ?? 999) || a.name.localeCompare(b.name, "ru"));
      return paging(items, page, pageSize);
    }
    if (!second && method === "POST") {
      requireAdmin(state);
      const errors: { path: string; message: string }[] = [];
      if (typeof body.name !== "string" || !body.name.trim()) errors.push({ path: "name", message: "Название услуги: обязательное поле" });
      const price = Number(body.price_minor);
      if (!Number.isInteger(price) || price < 0) errors.push({ path: "price_minor", message: "Укажите корректную стоимость" });
      const duration = Number(body.duration_minutes);
      if (!Number.isInteger(duration) || duration < 5 || duration > 1440) errors.push({ path: "duration_minutes", message: "Длительность от 5 до 1440 минут" });
      if (errors.length) throwValidation(errors);
      const category = state.categories.find((item) => item.id === body.category_id);
      const service: Service = {
        id: randomId(),
        category_id: category?.id ?? null,
        category_name: category?.name ?? null,
        name: String(body.name).trim(),
        description: normalizeOptional(body.description),
        price_minor: price,
        currency: state.tenant.currency,
        duration_minutes: duration,
        buffer_before_minutes: Number(body.buffer_before_minutes ?? 10),
        buffer_after_minutes: Number(body.buffer_after_minutes ?? 15),
        is_active: true,
        employee_ids: [],
        created_at: nowIso(),
        updated_at: nowIso(),
      };
      state.services.push(service);
      saveState();
      return service;
    }
    if (second && !third) {
      const service = state.services.find((item) => item.id === second);
      if (!service) fail(404, "NOT_FOUND", "Услуга не найдена");
      if (method === "GET") return service;
      if (method === "PATCH") {
        requireAdmin(state);
        const errors: { path: string; message: string }[] = [];
        if ("name" in body) {
          const name = String(body.name ?? "").trim();
          if (!name) errors.push({ path: "name", message: "Название услуги: обязательное поле" });
          else service.name = name;
        }
        if ("description" in body) service.description = normalizeOptional(body.description);
        if ("category_id" in body) {
          const category = state.categories.find((item) => item.id === body.category_id);
          service.category_id = category?.id ?? null;
          service.category_name = category?.name ?? null;
        }
        if ("price_minor" in body) {
          const price = Number(body.price_minor);
          if (!Number.isInteger(price) || price < 0) errors.push({ path: "price_minor", message: "Некорректная стоимость" });
          else service.price_minor = price;
        }
        if ("duration_minutes" in body) {
          const duration = Number(body.duration_minutes);
          if (!Number.isInteger(duration) || duration < 5 || duration > 1440) errors.push({ path: "duration_minutes", message: "Длительность от 5 до 1440 минут" });
          else service.duration_minutes = duration;
        }
        if ("buffer_before_minutes" in body) service.buffer_before_minutes = Math.max(0, Math.min(240, Number(body.buffer_before_minutes)));
        if ("buffer_after_minutes" in body) service.buffer_after_minutes = Math.max(0, Math.min(240, Number(body.buffer_after_minutes)));
        if ("is_active" in body && typeof body.is_active === "boolean") service.is_active = body.is_active;
        if (errors.length) throwValidation(errors);
        service.updated_at = nowIso();
        saveState();
        return service;
      }
    }
    if (second && third === "employees" && method === "PUT") {
      requireAdmin(state);
      const service = state.services.find((item) => item.id === second);
      if (!service) fail(404, "NOT_FOUND", "Услуга не найдена");
      const employeeIds = Array.isArray(body.employee_ids) ? body.employee_ids.map(String) : [];
      service.employee_ids = state.employees.filter((employee) => employeeIds.includes(employee.id)).map((employee) => employee.id);
      state.employees.forEach((employee) => {
        employee.service_ids = employee.service_ids.filter((id) => id !== service.id);
        if (service.employee_ids.includes(employee.id)) employee.service_ids.push(service.id);
      });
      service.updated_at = nowIso();
      saveState();
      return service;
    }
  }

  // ---------- Availability ----------
  if (first === "availability" && second === "slots" && method === "GET") {
    const serviceId = stringQuery(query, "service_id");
    const employeeId = stringQuery(query, "employee_id");
    const dateFrom = stringQuery(query, "date_from");
    const dateTo = stringQuery(query, "date_to");
    if (!serviceId || !employeeId || !dateFrom || !dateTo) {
      throwValidation([
        { path: "service_id", message: "Выберите услугу" },
        { path: "employee_id", message: "Выберите специалиста" },
        { path: "date_from", message: "Укажите дату" },
      ]);
    }
    const service = state.services.find((item) => item.id === serviceId);
    if (!service) fail(404, "NOT_FOUND", "Услуга не найдена");
    const employee = state.employees.find((item) => item.id === employeeId);
    if (!employee) fail(404, "NOT_FOUND", "Сотрудник не найден");
    if (!service.employee_ids.includes(employee.id)) fail(409, "SERVICE_NOT_AVAILABLE_FOR_EMPLOYEE", "Сотрудник не оказывает выбранную услугу");
    if (session.role === "EMPLOYEE" && session.employeeId !== employee.id) fail(403, "FORBIDDEN", "Сотрудник может просматривать только свою доступность");
    const span = Math.max(0, diffDaysKey(dateFrom, dateTo));
    if (span > 31) throwValidation([{ path: "date_to", message: "Диапазон дат не должен превышать 31 день" }]);
    const step = Math.max(5, state.tenant.slot_step_minutes);
    const now = Date.now();
    const minLead = state.tenant.min_lead_minutes * 60000;
    const maxAdvance = state.tenant.max_advance_days * 86400000;
    const days: Array<{ date: string; slots: Array<{ start_at: string; end_at: string }> }> = [];
    for (let i = 0; i <= span; i += 1) {
      const dayKey = addDaysKey(dateFrom, i);
      const { work, breaks } = intervalsForDay(state, employee.id, dayKey);
      const slots: Array<{ start_at: string; end_at: string }> = [];
      if (work.length > 0) {
        const dayStartMs = new Date(zonedToUtcIso(dayKey, "00:00", state.tenant.timezone)).getTime();
        if (dayStartMs <= now + maxAdvance + 86400000) {
          const appointments = state.appointments.filter(
            (item) => item.employee_id === employee.id && (item.status === "BOOKED" || item.status === "CONFIRMED") && dateKeyOf(item.starts_at, state.tenant.timezone) === dayKey,
          );
          for (const [workStart, workEnd] of work) {
            for (let start = workStart; start + service.duration_minutes <= workEnd; start += step) {
              const end = start + service.duration_minutes;
              const blockStart = start - service.buffer_before_minutes;
              const blockEnd = end + service.buffer_after_minutes;
              if (breaks.some(([bStart, bEnd]) => overlaps(start, end, bStart, bEnd))) continue;
              const startIso = zonedToUtcIso(dayKey, `${String(Math.floor(start / 60)).padStart(2, "0")}:${String(start % 60).padStart(2, "0")}`, state.tenant.timezone);
              const startMs = new Date(startIso).getTime();
              if (startMs < now + minLead) continue;
              if (startMs > now + maxAdvance) continue;
              const blockStartMs = startMs - service.buffer_before_minutes * 60000;
              const blockEndMs = new Date(startMs + (service.duration_minutes + service.buffer_after_minutes) * 60000).getTime();
              void blockStart;
              void blockEnd;
              const conflict = appointments.some(
                (item) =>
                  new Date(item.blocked_start_at).getTime() < blockEndMs &&
                  new Date(item.blocked_end_at).getTime() > blockStartMs,
              );
              if (conflict) continue;
              slots.push({
                start_at: startIso,
                end_at: new Date(startMs + service.duration_minutes * 60000).toISOString(),
              });
            }
          }
        }
      }
      days.push({ date: dayKey, slots });
    }
    return { timezone: state.tenant.timezone, service_id: service.id, employee_id: employee.id, days };
  }

  // ---------- Appointments ----------
  if (first === "appointments") {
    if (!second && method === "GET") {
      if (session.role === "CUSTOMER") fail(403, "FORBIDDEN", "Недостаточно прав");
      const page = intQuery(query, "page", 1);
      const pageSize = intQuery(query, "page_size", 20, 1, 100);
      const dateFrom = stringQuery(query, "date_from");
      const dateTo = stringQuery(query, "date_to");
      const employeeId = stringQuery(query, "employee_id");
      const customerId = stringQuery(query, "customer_id");
      const serviceId = stringQuery(query, "service_id");
      const statuses = listQuery(query, "status");
      const q = (stringQuery(query, "q") ?? "").trim().toLowerCase();
      const sort = stringQuery(query, "sort") ?? "starts_at";
      let items = [...state.appointments];
      if (session.role === "EMPLOYEE") {
        items = items.filter((item) => item.employee_id === session.employeeId);
      } else if (employeeId) {
        items = items.filter((item) => item.employee_id === employeeId);
      }
      if (customerId) items = items.filter((item) => item.customer_id === customerId);
      if (serviceId) items = items.filter((item) => item.service_id === serviceId);
      if (statuses.length) items = items.filter((item) => statuses.includes(item.status));
      if (dateFrom) items = items.filter((item) => dateKeyOf(item.starts_at, state.tenant.timezone) >= dateFrom);
      if (dateTo) items = items.filter((item) => dateKeyOf(item.starts_at, state.tenant.timezone) <= dateTo);
      if (q) {
        items = items.filter((item) => {
          const customer = state.customers.find((c) => c.id === item.customer_id);
          const text = `${customer ? fullName(customer) : ""} ${item.service_name} ${customer?.phone ?? ""}`.toLowerCase();
          return text.includes(q);
        });
      }
      items.sort((a, b) => (sort === "-starts_at" ? b.starts_at.localeCompare(a.starts_at) : a.starts_at.localeCompare(b.starts_at)) || a.id.localeCompare(b.id));
      const decorated = items.map((item) => decorateAppointment(state, item));
      return paging(decorated, page, pageSize);
    }
    if (!second && method === "POST") {
      if (session.role === "CUSTOMER") fail(403, "FORBIDDEN", "Недостаточно прав");
      const errors: { path: string; message: string }[] = [];
      const customer = state.customers.find((item) => item.id === body.customer_id);
      const service = state.services.find((item) => item.id === body.service_id);
      const employee = state.employees.find((item) => item.id === body.employee_id);
      if (!customer) errors.push({ path: "customer_id", message: "Выберите клиента" });
      if (!service) errors.push({ path: "service_id", message: "Выберите услугу" });
      if (!employee) errors.push({ path: "employee_id", message: "Выберите специалиста" });
      const startsAt = typeof body.starts_at === "string" ? body.starts_at : "";
      if (!startsAt || Number.isNaN(new Date(startsAt).getTime())) errors.push({ path: "starts_at", message: "Укажите дату и время" });
      if (session.role === "EMPLOYEE" && employee && employee.id !== session.employeeId) errors.push({ path: "employee_id", message: "Сотрудник может записывать только к себе" });
      if (errors.length) throwValidation(errors);
      if (!customer || !service || !employee) throwValidation(errors);
      if (!service.is_active) fail(409, "SERVICE_INACTIVE", "Услуга недоступна для записи");
      if (!service.employee_ids.includes(employee.id)) fail(409, "SERVICE_NOT_AVAILABLE_FOR_EMPLOYEE", "Сотрудник не оказывает выбранную услугу");
      const discount = (body.discount as DiscountInput | null | undefined) ?? null;
      const snapshot = makeAppointmentSnapshot(service, new Date(startsAt).toISOString(), discount);
      if (discount && discount.type === "PERCENT" && (discount.value < 0 || discount.value > 100)) {
        throwValidation([{ path: "discount.value", message: "Процент скидки должен быть от 0 до 100" }]);
      }
      if (hasConflict(state, employee.id, snapshot.blocked_start_at, snapshot.blocked_end_at)) {
        fail(409, "APPOINTMENT_SLOT_CONFLICT", "Выбранное время уже занято. Выберите другой слот.", { employee_id: employee.id });
      }
      const appointment: Appointment = {
        id: randomId(),
        status: "BOOKED",
        ...snapshot,
        customer_id: customer.id,
        employee_id: employee.id,
        service_id: service.id,
        customer: {
          id: customer.id,
          last_name: customer.last_name,
          first_name: customer.first_name,
          middle_name: customer.middle_name,
          phone: customer.phone,
          email: customer.email,
        },
        employee: {
          id: employee.id,
          last_name: employee.last_name,
          first_name: employee.first_name,
          middle_name: employee.middle_name,
          color: employee.color,
        },
        service_name: service.name,
        client_comment: normalizeOptional(body.client_comment),
        internal_note: normalizeOptional(body.internal_note),
        cancellation_reason: null,
        cancelled_at: null,
        cancelled_by_user_id: null,
        created_by_user_id: session.user.id,
        updated_by_user_id: session.user.id,
        created_at: nowIso(),
        updated_at: nowIso(),
        payment_summary: {
          total_due_minor: snapshot.total_due_minor,
          paid_minor: 0,
          refunded_minor: 0,
          balance_minor: snapshot.total_due_minor,
          payment_status: "UNPAID",
        },
        allowed_actions: [],
      };
      state.appointments.push(appointment);
      addEvent(state, appointment.id, "CREATED", { to: "BOOKED", changes: { starts_at: { from: null, to: snapshot.starts_at } }, actor: session });
      // notifications
      customerRecipient(state, customer, appointment, "appointment_booked", `appointment:${appointment.id}:booked`, new Date());
      createReminder(state, customer, appointment);
      notifyStaffNewAppointment(state, appointment, session);
      saveState();
      return decorateAppointment(state, appointment);
    }
    if (second && !third) {
      const appointment = state.appointments.find((item) => item.id === second);
      if (!appointment) fail(404, "NOT_FOUND", "Запись не найдена");
      if (session.role === "EMPLOYEE" && appointment.employee_id !== session.employeeId) fail(403, "FORBIDDEN", "Можно просматривать только свои записи");
      if (method === "GET") return decorateAppointment(state, appointment);
      if (method === "PATCH") {
        const terminal = appointment.status === "COMPLETED" || appointment.status === "CANCELLED" || appointment.status === "NO_SHOW";
        const editableKeys = ["service_id", "employee_id", "starts_at", "discount"];
        const wantsStructuralEdit = editableKeys.some((key) => key in body && body[key] !== undefined);
        if (terminal && wantsStructuralEdit) {
          fail(409, "INVALID_STATUS_TRANSITION", "Завершённую, отменённую запись или неявку можно только комментировать", { from_status: appointment.status, to_status: appointment.status });
        }
        const changes: Record<string, { from: unknown; to: unknown }> = {};
        const next = { ...appointment };
        let rescheduled = false;
        let newService: Service | undefined = state.services.find((item) => item.id === appointment.service_id);
        let newEmployeeId = appointment.employee_id;
        let newStartsAt = appointment.starts_at;
        let newDiscount: DiscountInput = { type: appointment.discount_type, value: appointment.discount_value };
        if (!terminal) {
          if ("service_id" in body && body.service_id && body.service_id !== appointment.service_id) {
            newService = state.services.find((item) => item.id === body.service_id);
            if (!newService) throwValidation([{ path: "service_id", message: "Услуга не найдена" }]);
            if (!newService.is_active) fail(409, "SERVICE_INACTIVE", "Услуга недоступна для записи");
            rescheduled = true;
          }
          if ("employee_id" in body && body.employee_id && body.employee_id !== appointment.employee_id) {
            const employee = state.employees.find((item) => item.id === body.employee_id);
            if (!employee) throwValidation([{ path: "employee_id", message: "Сотрудник не найден" }]);
            if (session.role === "EMPLOYEE" && employee.id !== session.employeeId) throwValidation([{ path: "employee_id", message: "Сотрудник может записывать только к себе" }]);
            newEmployeeId = employee.id;
            rescheduled = true;
          }
          if ("starts_at" in body && body.starts_at) {
            const value = new Date(String(body.starts_at));
            if (Number.isNaN(value.getTime())) throwValidation([{ path: "starts_at", message: "Некорректная дата и время" }]);
            if (value.toISOString() !== appointment.starts_at) {
              newStartsAt = value.toISOString();
              rescheduled = true;
            }
          }
          if ("discount" in body) {
            const raw = body.discount as DiscountInput | null;
            newDiscount = raw ? { type: raw.type, value: raw.value } : { type: "NONE", value: 0 };
            if (newDiscount.type === "PERCENT" && (newDiscount.value < 0 || newDiscount.value > 100)) throwValidation([{ path: "discount.value", message: "Процент скидки должен быть от 0 до 100" }]);
          }
          if (newService && (rescheduled || (newDiscount.type !== appointment.discount_type || newDiscount.value !== appointment.discount_value))) {
            if (!newService.employee_ids.includes(newEmployeeId)) fail(409, "SERVICE_NOT_AVAILABLE_FOR_EMPLOYEE", "Сотрудник не оказывает выбранную услугу");
            const snapshot = makeAppointmentSnapshot(newService, newStartsAt, newDiscount);
            if (rescheduled && hasConflict(state, newEmployeeId, snapshot.blocked_start_at, snapshot.blocked_end_at, appointment.id)) {
              fail(409, "APPOINTMENT_SLOT_CONFLICT", "Выбранное время уже занято. Выберите другой слот.");
            }
            if (rescheduled) {
              changes.starts_at = { from: appointment.starts_at, to: snapshot.starts_at };
              if (newService.id !== appointment.service_id) changes.service_id = { from: appointment.service_id, to: newService.id };
              if (newEmployeeId !== appointment.employee_id) changes.employee_id = { from: appointment.employee_id, to: newEmployeeId };
            }
            if (newDiscount.type !== appointment.discount_type || newDiscount.value !== appointment.discount_value) {
              changes.discount = { from: { type: appointment.discount_type, value: appointment.discount_value }, to: newDiscount };
            }
            Object.assign(next, snapshot, {
              service_id: newService.id,
              employee_id: newEmployeeId,
              service_name: newService.name,
            });
          }
        }
        if ("client_comment" in body) {
          const comment = normalizeOptional(body.client_comment);
          if (comment !== appointment.client_comment) changes.client_comment = { from: appointment.client_comment, to: comment };
          next.client_comment = comment;
        }
        if ("internal_note" in body) {
          const note = normalizeOptional(body.internal_note);
          if (note !== appointment.internal_note) changes.internal_note = { from: appointment.internal_note, to: note };
          next.internal_note = note;
        }
        if (Object.keys(changes).length === 0) {
          return decorateAppointment(state, appointment);
        }
        Object.assign(appointment, next);
        appointment.updated_by_user_id = session.user.id;
        appointment.updated_at = nowIso();
        addEvent(state, appointment.id, rescheduled ? "RESCHEDULED" : "UPDATED", {
          from: appointment.status,
          to: appointment.status,
          changes,
          actor: session,
        });
        if (rescheduled) {
          cancelPendingNotifications(state, appointment.id);
          const customer = state.customers.find((item) => item.id === appointment.customer_id);
          const eventsCount = state.events[appointment.id]?.length ?? 2;
          const revision = Math.max(eventsCount, 2);
          customerRecipient(state, customer, appointment, "appointment_rescheduled", `appointment:${appointment.id}:rescheduled:rev${revision}`, new Date());
          createReminder(state, customer, appointment, revision);
        }
        saveState();
        return decorateAppointment(state, appointment);
      }
    }
    if (second && third === "events" && method === "GET") {
      const appointment = state.appointments.find((item) => item.id === second);
      if (!appointment) fail(404, "NOT_FOUND", "Запись не найдена");
      return [...(state.events[appointment.id] ?? [])].sort((a, b) => a.created_at.localeCompare(b.created_at) || a.id.localeCompare(b.id));
    }
    if (second && third && ["confirm", "cancel", "complete", "no-show"].includes(third) && method === "POST") {
      const appointment = state.appointments.find((item) => item.id === second);
      if (!appointment) fail(404, "NOT_FOUND", "Запись не найдена");
      if (session.role === "EMPLOYEE" && appointment.employee_id !== session.employeeId) fail(403, "FORBIDDEN", "Можно изменять только свои записи");
      const startsMs = new Date(appointment.starts_at).getTime();
      if (third === "confirm") {
        if (appointment.status !== "BOOKED") fail(409, "INVALID_STATUS_TRANSITION", "Подтвердить можно только забронированную запись", { from_status: appointment.status, to_status: "CONFIRMED" });
        appointment.status = "CONFIRMED";
        addEvent(state, appointment.id, "CONFIRMED", { from: "BOOKED", to: "CONFIRMED", actor: session });
        const customer = state.customers.find((item) => item.id === appointment.customer_id);
        customerRecipient(state, customer, appointment, "appointment_confirmed", `appointment:${appointment.id}:confirmed`, new Date());
      } else if (third === "cancel") {
        if (appointment.status !== "BOOKED" && appointment.status !== "CONFIRMED") fail(409, "INVALID_STATUS_TRANSITION", "Эту запись уже нельзя отменить", { from_status: appointment.status, to_status: "CANCELLED" });
        const previous = appointment.status;
        appointment.status = "CANCELLED";
        appointment.cancellation_reason = normalizeOptional(body.reason);
        appointment.cancelled_at = nowIso();
        appointment.cancelled_by_user_id = session.user.id;
        addEvent(state, appointment.id, "CANCELLED", { from: previous, to: "CANCELLED", comment: appointment.cancellation_reason, actor: session });
        cancelPendingNotifications(state, appointment.id);
        const customer = state.customers.find((item) => item.id === appointment.customer_id);
        customerRecipient(state, customer, appointment, "appointment_cancelled", `appointment:${appointment.id}:cancelled`, new Date());
      } else {
        const target: AppointmentStatus = third === "complete" ? "COMPLETED" : "NO_SHOW";
        if (appointment.status !== "BOOKED" && appointment.status !== "CONFIRMED") fail(409, "INVALID_STATUS_TRANSITION", "Запись уже завершена", { from_status: appointment.status, to_status: target });
        if (Date.now() < startsMs) fail(409, "INVALID_STATUS_TRANSITION", "Отметить визит можно только после начала записи", { from_status: appointment.status, to_status: target, reason: "APPOINTMENT_NOT_STARTED" });
        const previous = appointment.status;
        appointment.status = target;
        addEvent(state, appointment.id, target, { from: previous, to: target, comment: normalizeOptional(body.comment), actor: session });
        cancelPendingNotifications(state, appointment.id);
        if (target === "COMPLETED") {
          const customer = state.customers.find((item) => item.id === appointment.customer_id);
          customerRecipient(state, customer, appointment, "appointment_completed", `appointment:${appointment.id}:completed`, new Date());
        }
      }
      appointment.updated_by_user_id = session.user.id;
      appointment.updated_at = nowIso();
      saveState();
      return decorateAppointment(state, appointment);
    }
    if (second && third === "payments" && method === "POST") {
      const appointment = state.appointments.find((item) => item.id === second);
      if (!appointment) fail(404, "NOT_FOUND", "Запись не найдена");
      if (session.role === "EMPLOYEE" && appointment.employee_id !== session.employeeId) fail(403, "FORBIDDEN", "Можно принимать оплату только по своим записям");
      if (appointment.status === "CANCELLED") {
        fail(409, "PAYMENT_NOT_ALLOWED", "Нельзя принять оплату по отменённой записи", { status: appointment.status });
      }
      const amount = Number(body.amount_minor);
      if (!Number.isInteger(amount) || amount <= 0) throwValidation([{ path: "amount_minor", message: "Сумма должна быть больше нуля" }]);
      const summaryBefore = summaryOf(state, appointment.id, appointment.total_due_minor);
      if (summaryBefore.balance_minor <= 0 || amount > summaryBefore.balance_minor) {
        fail(409, "PAYMENT_EXCEEDS_BALANCE", "Сумма превышает остаток к оплате", { balance_minor: Math.max(summaryBefore.balance_minor, 0), amount_minor: amount });
      }
      const paidAtInput = typeof body.paid_at === "string" && body.paid_at ? new Date(body.paid_at) : new Date();
      if (Number.isNaN(paidAtInput.getTime())) throwValidation([{ path: "paid_at", message: "Некорректная дата оплаты" }]);
      const payment: Payment = {
        id: randomId(),
        appointment_id: appointment.id,
        kind: "RECEIVED",
        amount_minor: amount,
        method: (body.method as Payment["method"]) ?? "CARD",
        paid_at: paidAtInput.toISOString(),
        note: normalizeOptional(body.note),
        created_by_user_id: session.user.id,
        created_at: nowIso(),
      };
      state.payments.push(payment);
      const summaryAfter = summaryOf(state, appointment.id, appointment.total_due_minor);
      addEvent(state, appointment.id, "PAYMENT_RECORDED", {
        comment: payment.note,
        actor: session,
        changes: {
          payment_id: payment.id,
          appointment_id: appointment.id,
          kind: "RECEIVED",
          amount_minor: payment.amount_minor,
          currency: appointment.currency,
          method: payment.method,
          paid_at: payment.paid_at,
          payment_summary: summaryAfter,
        },
      });
      appointment.updated_by_user_id = session.user.id;
      appointment.updated_at = nowIso();
      saveState();
      return { payment, payment_summary: summaryAfter };
    }
  }

  // ---------- Payments ----------
  if (first === "payments") {
    if (!second && method === "GET") {
      if (session.role === "CUSTOMER") fail(403, "FORBIDDEN", "Недостаточно прав");
      const page = intQuery(query, "page", 1);
      const pageSize = intQuery(query, "page_size", 20, 1, 100);
      const dateFrom = stringQuery(query, "date_from");
      const dateTo = stringQuery(query, "date_to");
      const appointmentId = stringQuery(query, "appointment_id");
      const customerId = stringQuery(query, "customer_id");
      const methods = listQuery(query, "method");
      const kinds = listQuery(query, "kind");
      const tz = state.tenant.timezone;
      let items = [...state.payments];
      if (session.role === "EMPLOYEE") {
        const ownIds = new Set(state.appointments.filter((item) => item.employee_id === session.employeeId).map((item) => item.id));
        items = items.filter((item) => ownIds.has(item.appointment_id));
      }
      if (appointmentId) items = items.filter((item) => item.appointment_id === appointmentId);
      if (customerId) {
        const customerAppointments = new Set(state.appointments.filter((item) => item.customer_id === customerId).map((item) => item.id));
        items = items.filter((item) => customerAppointments.has(item.appointment_id));
      }
      if (methods.length) items = items.filter((item) => methods.includes(item.method));
      if (kinds.length) items = items.filter((item) => kinds.includes(item.kind));
      if (dateFrom) items = items.filter((item) => dateKeyOf(item.paid_at, tz) >= dateFrom);
      if (dateTo) items = items.filter((item) => dateKeyOf(item.paid_at, tz) <= dateTo);
      items.sort((a, b) => b.paid_at.localeCompare(a.paid_at) || b.created_at.localeCompare(a.created_at) || b.id.localeCompare(a.id));
      return paging(items, page, pageSize);
    }
    if (second && third === "refund" && method === "POST") {
      if (session.role !== "ADMIN") fail(403, "FORBIDDEN", "Возвраты доступны только администратору");
      const original = state.payments.find((item) => item.id === second);
      if (!original) fail(404, "NOT_FOUND", "Платёж не найден");
      if (original.kind !== "RECEIVED") fail(409, "PAYMENT_NOT_REFUNDABLE", "Возврат возможен только по поступлению", { payment_id: original.id, kind: original.kind });
      const appointment = state.appointments.find((item) => item.id === original.appointment_id);
      if (!appointment) fail(404, "NOT_FOUND", "Запись не найдена");
      const amount = Number(body.amount_minor);
      if (!Number.isInteger(amount) || amount <= 0) throwValidation([{ path: "amount_minor", message: "Сумма возврата должна быть больше нуля" }]);
      const before = summaryOf(state, appointment.id, appointment.total_due_minor);
      const netPaid = before.paid_minor - before.refunded_minor;
      if (amount > netPaid) fail(409, "REFUND_EXCEEDS_PAID", "Сумма возврата превышает оплаченную сумму", { net_paid_minor: netPaid, amount_minor: amount });
      const refundBody = body as unknown as { method?: Payment["method"]; note?: string | null };
      const refund: Payment = {
        id: randomId(),
        appointment_id: appointment.id,
        kind: "REFUND",
        amount_minor: amount,
        method: (refundBody.method as Payment["method"] | undefined) ?? original.method,
        paid_at: nowIso(),
        note: normalizeOptional(refundBody.note),
        created_by_user_id: session.user.id,
        created_at: nowIso(),
      };
      state.payments.push(refund);
      const after = summaryOf(state, appointment.id, appointment.total_due_minor);
      addEvent(state, appointment.id, "REFUND_RECORDED", {
        comment: refund.note,
        actor: session,
        changes: {
          payment_id: refund.id,
          original_payment_id: original.id,
          appointment_id: appointment.id,
          kind: "REFUND",
          amount_minor: refund.amount_minor,
          currency: appointment.currency,
          method: refund.method,
          paid_at: refund.paid_at,
          payment_summary: after,
        },
      });
      appointment.updated_by_user_id = session.user.id;
      appointment.updated_at = nowIso();
      saveState();
      return { payment: refund, payment_summary: after };
    }
  }

  // ---------- Notification templates ----------
  if (first === "notification-templates") {
    requireAdmin(state);
    if (!second && method === "GET") {
      const order = ["appointment_booked", "appointment_confirmed", "appointment_rescheduled", "appointment_reminder", "appointment_completed", "appointment_cancelled", "staff_new_appointment"];
      const channelOrder = ["IN_APP", "EMAIL", "SMS", "TELEGRAM", "PUSH"];
      const items = [...state.templates].sort(
        (a, b) => order.indexOf(a.code) - order.indexOf(b.code) || channelOrder.indexOf(a.channel) - channelOrder.indexOf(b.channel),
      );
      return {
        items,
        available_placeholders: DEMO_PLACEHOLDERS,
        channels: channelOrder.map((channel) => ({ channel, configured: CHANNEL_CONFIGURED[channel] === true })),
      };
    }
    if (second && method === "PATCH") {
      const template = state.templates.find((item) => item.id === second);
      if (!template) fail(404, "NOT_FOUND", "Шаблон уведомления не найден");
      const allowed = new Set(["subject", "body", "is_active"]);
      const unknownKeys = Object.keys(body).filter((key) => !allowed.has(key));
      const errors: { path: string; message: string }[] = unknownKeys.map((key) => ({ path: key, message: "Лишнее поле" }));
      const next = { ...template };
      if ("subject" in body) {
        if (typeof body.subject !== "string" || !body.subject.trim()) errors.push({ path: "subject", message: "Тема: обязательное поле" });
        else if (body.subject.trim().length > 255) errors.push({ path: "subject", message: "Тема: не более 255 символов" });
        else next.subject = body.subject.trim();
      }
      if ("body" in body) {
        if (typeof body.body !== "string" || !body.body.trim()) errors.push({ path: "body", message: "Текст: обязательное поле" });
        else if (body.body.trim().length > 10000) errors.push({ path: "body", message: "Текст: не более 10 000 символов" });
        else next.body = body.body.trim();
      }
      if ("is_active" in body) {
        if (typeof body.is_active !== "boolean") errors.push({ path: "is_active", message: "Некорректное значение" });
        else next.is_active = body.is_active;
      }
      if (errors.length) throwValidation(errors);
      template.subject = next.subject;
      template.body = next.body;
      template.is_active = next.is_active;
      template.updated_at = nowIso();
      saveState();
      return template;
    }
  }

  // ---------- Notifications journal ----------
  if (first === "notifications") {
    requireAdmin(state);
    if (!second && method === "GET") {
      processDueNotifications(state);
      const page = intQuery(query, "page", 1);
      const pageSize = intQuery(query, "page_size", 20, 1, 100);
      const status = stringQuery(query, "status");
      const channel = stringQuery(query, "channel");
      const eventType = stringQuery(query, "event_type");
      const appointmentId = stringQuery(query, "appointment_id");
      const customerId = stringQuery(query, "customer_id");
      const dateFrom = stringQuery(query, "date_from");
      const dateTo = stringQuery(query, "date_to");
      const tz = state.tenant.timezone;
      if (dateFrom && dateTo && dateFrom > dateTo) throwValidation([{ path: "date_to", message: "Дата окончания раньше даты начала" }]);
      if (dateFrom && dateTo && diffDaysKey(dateFrom, dateTo) > 365) throwValidation([{ path: "date_to", message: "Диапазон дат не должен превышать 366 дней" }]);
      let items = [...state.notifications];
      if (status) items = items.filter((item) => item.status === status);
      if (channel) items = items.filter((item) => item.channel === channel);
      if (eventType) items = items.filter((item) => item.event_type === eventType);
      if (appointmentId) items = items.filter((item) => item.appointment_id === appointmentId);
      if (customerId) {
        const known = new Set(state.appointments.filter((item) => item.customer_id === customerId).map((item) => item.id));
        items = items.filter((item) => (item.appointment_id ? known.has(item.appointment_id) : false));
      }
      if (dateFrom) items = items.filter((item) => dateKeyOf(item.created_at, tz) >= dateFrom);
      if (dateTo) items = items.filter((item) => dateKeyOf(item.created_at, tz) <= dateTo);
      items.sort((a, b) => b.created_at.localeCompare(a.created_at) || b.id.localeCompare(a.id));
      return paging(items.map(toNotificationRead), page, pageSize);
    }
    if (second && !third) {
      if (method === "GET") {
        processDueNotifications(state);
        const notification = state.notifications.find((item) => item.id === second);
        if (!notification) fail(404, "NOT_FOUND", "Уведомление не найдено");
        return toNotificationDetail(notification);
      }
    }
    if (second && third === "retry" && method === "POST") {
      const notification = state.notifications.find((item) => item.id === second);
      if (!notification) fail(404, "NOT_FOUND", "Уведомление не найдено");
      if (notification.status !== "FAILED") {
        fail(409, "INVALID_STATUS_TRANSITION", "Повторить отправку можно только для уведомлений со статусом «Ошибка»", { from_status: notification.status, to_status: "PENDING" });
      }
      notification.status = "PENDING";
      notification.attempts = 0;
      notification.next_attempt_at = null;
      notification.locked_at = null;
      notification.locked_by = null;
      notification.scheduled_for = nowIso();
      saveState();
      return toNotificationDetail(notification);
    }
  }

  // ---------- Staff inbox ----------
  if (first === "me" && second === "notifications") {
    if (session.role !== "ADMIN" && session.role !== "EMPLOYEE") fail(403, "FORBIDDEN", "Недостаточно прав");
    if (!third && method === "GET") {
      processDueNotifications(state);
      const page = intQuery(query, "page", 1);
      const pageSize = intQuery(query, "page_size", 20, 1, 100);
      const unreadOnly = stringQuery(query, "unread_only") === "true";
      const own = state.notifications.filter(
        (item) => item.channel === "IN_APP" && item.recipient_user_id === session.user.id && item.status !== "CANCELLED",
      );
      const unreadCount = own.filter((item) => !item.read_at).length;
      let items = unreadOnly ? own.filter((item) => !item.read_at) : own;
      items = [...items].sort((a, b) => b.created_at.localeCompare(a.created_at) || b.id.localeCompare(a.id));
      const paged = paging(items.map(toNotificationRead), page, pageSize);
      return { ...paged, unread_count: unreadCount };
    }
    if (third === "read-all" && !fourth && method === "POST") {
      const own = state.notifications.filter(
        (item) => item.channel === "IN_APP" && item.recipient_user_id === session.user.id && item.status !== "CANCELLED" && !item.read_at,
      );
      const stamp = nowIso();
      own.forEach((item) => {
        item.read_at = stamp;
      });
      saveState();
      return { updated: own.length, unread_count: 0 };
    }
    if (third && fourth === "read" && method === "POST") {
      const notification = state.notifications.find(
        (item) =>
          item.id === third &&
          item.channel === "IN_APP" &&
          item.recipient_user_id === session.user.id &&
          item.status !== "CANCELLED",
      );
      if (!notification) fail(404, "NOT_FOUND", "Уведомление не найдено");
      if (!notification.read_at) {
        notification.read_at = nowIso();
        saveState();
      }
      return toNotificationRead(notification);
    }
  }

  fail(404, "NOT_FOUND", "Запрашиваемый ресурс не найден");
}

// ---------------------------------------------------------------------------
// Builders
// ---------------------------------------------------------------------------

function buildDefaultWeekly(): ScheduleRule[] {
  const rules: ScheduleRule[] = [];
  for (let weekday = 0; weekday < 5; weekday += 1) {
    rules.push({ id: randomId(), weekday, start_time: "09:00", end_time: "18:00", kind: "WORK" });
    rules.push({ id: randomId(), weekday, start_time: "13:00", end_time: "14:00", kind: "BREAK" });
  }
  return rules;
}

function customerStats(state: DemoState, customerId: string): CustomerStats {
  const appointments = state.appointments.filter((item) => item.customer_id === customerId);
  const completed = appointments.filter((item) => item.status === "COMPLETED");
  const completedIds = new Set(completed.map((item) => item.id));
  const paid = state.payments.filter((item) => item.kind === "RECEIVED" && completedIds.has(item.appointment_id)).reduce((sum, item) => sum + item.amount_minor, 0);
  const refunded = state.payments.filter((item) => item.kind === "REFUND").filter((item) => appointments.some((a) => a.id === item.appointment_id)).reduce((sum, item) => sum + item.amount_minor, 0);
  const completedTimes = completed.map((item) => item.starts_at).sort();
  const upcoming = appointments.filter((item) => (item.status === "BOOKED" || item.status === "CONFIRMED") && new Date(item.starts_at).getTime() > Date.now()).map((item) => item.starts_at).sort();
  return {
    total_visits: completed.length,
    cancellations: appointments.filter((item) => item.status === "CANCELLED").length,
    no_shows: appointments.filter((item) => item.status === "NO_SHOW").length,
    total_paid_minor: paid,
    total_refunded_minor: refunded,
    average_check_minor: completed.length ? Math.round(paid / completed.length) : 0,
    first_visit_at: completedTimes[0] ?? null,
    last_visit_at: completedTimes[completedTimes.length - 1] ?? null,
    next_appointment_at: upcoming[0] ?? null,
  };
}

function customerDetail(state: DemoState, customer: Customer): CustomerDetail {
  return { ...customer, stats: customerStats(state, customer.id) };
}

function employeeDetail(state: DemoState, employee: Employee): EmployeeDetail {
  const services: ServiceBrief[] = state.services
    .filter((service) => employee.service_ids.includes(service.id))
    .map((service) => ({
      id: service.id,
      name: service.name,
      price_minor: service.price_minor,
      currency: service.currency,
      duration_minutes: service.duration_minutes,
      is_active: service.is_active,
    }));
  const membership = state.memberships.find((item) => item.employee_id === employee.id && item.role === "EMPLOYEE");
  const user = membership ? state.users.find((item) => item.id === membership.user_id) : undefined;
  return {
    ...employee,
    services,
    access: user ? { user_id: user.id, email: user.email, last_login_at: null } : null,
  };
}

export { DEMO_PASSWORD, DEMO_TENANT_SLUG, initialsOf, tenantSummary };
export type { DemoUser };

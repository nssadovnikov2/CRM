import type {
  Appointment,
  AppointmentCreateInput,
  AppointmentEvent,
  AppointmentUpdateInput,
  AvailabilityResponse,
  CategoryInput,
  Customer,
  CustomerDetail,
  CustomerInput,
  Employee,
  EmployeeDetail,
  EmployeeInput,
  Interaction,
  MyNotificationsPage,
  NotificationDetail,
  NotificationItem,
  NotificationTemplate,
  NotificationTemplatesResponse,
  Page,
  Payment,
  PaymentCreateInput,
  PaymentResult,
  RefundInput,
  ScheduleResponse,
  Service,
  ServiceCategory,
  ServiceInput,
  SessionResponse,
  Tag,
  TagInput,
  TenantRead,
  TenantUpdateInput,
  TenantUser,
  TimeOff,
  TokenResponse,
  WeeklyRule,
} from "@/types/api";
import { http, IS_DEMO, refreshAccessToken, setAccessToken } from "./http";

type QueryValue = string | number | boolean | null | undefined | string[] | number[];
type Query = Record<string, QueryValue>;

export interface AppointmentListParams {
  date_from?: string;
  date_to?: string;
  employee_id?: string;
  customer_id?: string;
  service_id?: string;
  status?: string[];
  q?: string;
  page?: number;
  page_size?: number;
  sort?: "starts_at" | "-starts_at";
}

export interface PaymentListParams {
  date_from?: string;
  date_to?: string;
  customer_id?: string;
  appointment_id?: string;
  method?: string[];
  kind?: string[];
  page?: number;
  page_size?: number;
}

export interface NotificationListParams {
  status?: string;
  channel?: string;
  event_type?: string;
  appointment_id?: string;
  customer_id?: string;
  date_from?: string;
  date_to?: string;
  page?: number;
  page_size?: number;
}

function compact<T extends object>(value: T): Query {
  const result: Record<string, QueryValue> = {};
  for (const [key, item] of Object.entries(value)) {
    if (item === undefined || item === null || item === "") continue;
    if (Array.isArray(item) && item.length === 0) continue;
    result[key] = item as QueryValue;
  }
  return result;
}

export const authApi = {
  async login(email: string, password: string, tenantSlug?: string): Promise<TokenResponse> {
    const result = await http.post<TokenResponse>(
      "/auth/login",
      { email, password, ...(tenantSlug ? { tenant_slug: tenantSlug } : {}) },
      { skipAuth: true, skipRefresh: true },
    );
    setAccessToken(result.access_token);
    return result;
  },
  async restore(): Promise<SessionResponse | null> {
    const token = await refreshAccessToken();
    if (!token) return null;
    try {
      return await http.get<SessionResponse>("/auth/me");
    } catch {
      setAccessToken(null);
      return null;
    }
  },
  async logout(): Promise<void> {
    try {
      await http.post("/auth/logout", undefined, { skipRefresh: true });
    } catch {
      // even if the endpoint fails, clear local state
    } finally {
      setAccessToken(null);
    }
  },
  me: () => http.get<SessionResponse>("/auth/me"),
};

export const tenantApi = {
  get: () => http.get<TenantRead>("/tenant"),
  update: (payload: TenantUpdateInput) => http.patch<TenantRead>("/tenant", payload),
};

export interface UserCreateInput {
  email: string;
  full_name: string;
  password: string;
  role: "ADMIN" | "EMPLOYEE" | "CUSTOMER";
  employee_id?: string | null;
  customer_id?: string | null;
}

export const usersApi = {
  list: (params: Query = {}) => http.get<Page<TenantUser>>("/users", params),
  create: (payload: UserCreateInput) => http.post<TenantUser>("/users", payload),
  resetPassword: (id: string, newPassword: string) =>
    http.post<void>(`/users/${id}/reset-password`, { new_password: newPassword }),
};

export const tagsApi = {
  list: () => http.get<Tag[]>("/tags"),
  create: (payload: TagInput) => http.post<Tag>("/tags", payload),
  update: (id: string, payload: Partial<TagInput>) => http.patch<Tag>(`/tags/${id}`, payload),
  remove: (id: string) => http.delete<void>(`/tags/${id}`),
};

export const customersApi = {
  list: (params: {
    page?: number;
    page_size?: number;
    q?: string;
    status?: string;
    tag_id?: string;
    sort?: string;
  }) => http.get<Page<Customer>>("/customers", compact(params)),
  get: (id: string) => http.get<CustomerDetail>(`/customers/${id}`),
  create: (payload: CustomerInput) => http.post<Customer>("/customers", payload),
  update: (id: string, payload: Partial<CustomerInput>) => http.patch<Customer>(`/customers/${id}`, payload),
  interactions: (id: string, params: { page?: number; page_size?: number } = {}) =>
    http.get<Page<Interaction>>(`/customers/${id}/interactions`, compact(params)),
  addInteraction: (id: string, payload: { type: Interaction["type"]; content: string }) =>
    http.post<Interaction>(`/customers/${id}/interactions`, payload),
};

export const employeesApi = {
  list: (params: { page?: number; page_size?: number; q?: string; status?: string; service_id?: string } = {}) =>
    http.get<Page<Employee>>("/employees", compact(params)),
  get: (id: string) => http.get<EmployeeDetail>(`/employees/${id}`),
  create: (payload: EmployeeInput) => http.post<EmployeeDetail>("/employees", payload),
  update: (id: string, payload: Partial<EmployeeInput>) => http.patch<EmployeeDetail>(`/employees/${id}`, payload),
  setServices: (id: string, serviceIds: string[]) =>
    http.put<EmployeeDetail>(`/employees/${id}/services`, { service_ids: serviceIds }),
  schedule: (id: string) => http.get<ScheduleResponse>(`/employees/${id}/schedule`),
  setWeekly: (id: string, rules: Array<Omit<WeeklyRule, "id">>) =>
    http.put<WeeklyRule[]>(`/employees/${id}/schedule/weekly`, { rules }),
  timeOff: (id: string) => http.get<TimeOff[]>(`/employees/${id}/time-off`),
  addTimeOff: (id: string, payload: { start_date: string; end_date: string; reason?: string | null }) =>
    http.post<TimeOff>(`/employees/${id}/time-off`, payload),
  removeTimeOff: (id: string, timeOffId: string) =>
    http.delete<void>(`/employees/${id}/time-off/${timeOffId}`),
};

export const catalogApi = {
  categories: () => http.get<ServiceCategory[]>("/service-categories"),
  createCategory: (payload: CategoryInput) => http.post<ServiceCategory>("/service-categories", payload),
  updateCategory: (id: string, payload: Partial<CategoryInput>) =>
    http.patch<ServiceCategory>(`/service-categories/${id}`, payload),
  removeCategory: (id: string) => http.delete<void>(`/service-categories/${id}`),
  services: (params: {
    page?: number;
    page_size?: number;
    q?: string;
    category_id?: string;
    is_active?: boolean;
    employee_id?: string;
  } = {}) => http.get<Page<Service>>("/services", compact(params)),
  createService: (payload: ServiceInput) => http.post<Service>("/services", payload),
  updateService: (id: string, payload: Partial<ServiceInput>) => http.patch<Service>(`/services/${id}`, payload),
  setServiceEmployees: (id: string, employeeIds: string[]) =>
    http.put<Service>(`/services/${id}/employees`, { employee_ids: employeeIds }),
};

export const availabilityApi = {
  slots: (params: { service_id: string; employee_id: string; date_from: string; date_to: string }) =>
    http.get<AvailabilityResponse>("/availability/slots", params),
};

export const appointmentsApi = {
  list: (params: AppointmentListParams) => http.get<Page<Appointment>>("/appointments", compact(params)),
  get: (id: string) => http.get<Appointment>(`/appointments/${id}`),
  create: (payload: AppointmentCreateInput) => http.post<Appointment>("/appointments", payload),
  update: (id: string, payload: AppointmentUpdateInput) => http.patch<Appointment>(`/appointments/${id}`, payload),
  confirm: (id: string) => http.post<Appointment>(`/appointments/${id}/confirm`),
  cancel: (id: string, reason?: string | null) => http.post<Appointment>(`/appointments/${id}/cancel`, { reason: reason ?? null }),
  complete: (id: string) => http.post<Appointment>(`/appointments/${id}/complete`),
  noShow: (id: string, comment?: string | null) =>
    http.post<Appointment>(`/appointments/${id}/no-show`, { comment: comment ?? null }),
  events: (id: string) => http.get<AppointmentEvent[]>(`/appointments/${id}/events`),
  recordPayment: (id: string, payload: PaymentCreateInput) =>
    http.post<PaymentResult>(`/appointments/${id}/payments`, payload),
};

export const paymentsApi = {
  list: (params: PaymentListParams) => http.get<Page<Payment>>("/payments", compact(params)),
  refund: (id: string, payload: RefundInput) => http.post<PaymentResult>(`/payments/${id}/refund`, payload),
};

export const notificationsApi = {
  list: (params: NotificationListParams) => http.get<Page<NotificationItem>>("/notifications", compact(params)),
  get: (id: string) => http.get<NotificationDetail>(`/notifications/${id}`),
  retry: (id: string) => http.post<NotificationDetail>(`/notifications/${id}/retry`),
  templates: () => http.get<NotificationTemplatesResponse>("/notification-templates"),
  updateTemplate: (
    id: string,
    payload: { subject?: string; body?: string; is_active?: boolean },
  ) => http.patch<NotificationTemplate>(`/notification-templates/${id}`, payload),
  my: (params: { unread_only?: boolean; page?: number; page_size?: number } = {}) =>
    http.get<MyNotificationsPage>("/me/notifications", compact(params)),
  markRead: (id: string) => http.post<NotificationItem>(`/me/notifications/${id}/read`),
  markAllRead: () => http.post<{ updated: number; unread_count: number }>("/me/notifications/read-all"),
};

export { IS_DEMO };

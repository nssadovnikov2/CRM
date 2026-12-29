export type Role = "ADMIN" | "EMPLOYEE" | "CUSTOMER";
export type AppointmentStatus = "BOOKED" | "CONFIRMED" | "COMPLETED" | "CANCELLED" | "NO_SHOW";
export type AppointmentAction = "CONFIRM" | "CANCEL" | "COMPLETE" | "NO_SHOW" | "EDIT" | "EDIT_COMMENTS";
export type PaymentStatus = "NOT_REQUIRED" | "UNPAID" | "REFUNDED" | "PARTIALLY_PAID" | "PAID";
export type PaymentMethod = "CASH" | "CARD" | "TRANSFER" | "OTHER";
export type PaymentKind = "RECEIVED" | "REFUND";
export type DiscountType = "NONE" | "PERCENT" | "FIXED";
export type AppointmentEventType = AppointmentEvent["type"];

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface UserRead {
  id: string;
  email: string;
  full_name: string;
  is_active: boolean;
}

export interface TenantSummary {
  id: string;
  name: string;
  slug: string;
  timezone: string;
  currency: string;
}

export interface TenantRead extends TenantSummary {
  description: string | null;
  contact_email: string | null;
  contact_phone: string | null;
  address: string | null;
  slot_step_minutes: number;
  min_lead_minutes: number;
  max_advance_days: number;
  reminder_hours_before: number;
  cancellation_cutoff_hours: number;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface MembershipRead {
  id: string;
  role: Role;
  employee_id: string | null;
  customer_id: string | null;
  is_active: boolean;
}

export interface SessionResponse {
  user: UserRead;
  tenant: TenantSummary;
  membership: MembershipRead;
}

export interface TokenResponse extends SessionResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
}

export interface Tag {
  id: string;
  name: string;
  color: string;
  created_at: string;
  updated_at: string;
}

export interface Customer {
  id: string;
  last_name: string;
  first_name: string;
  middle_name: string | null;
  phone: string | null;
  email: string | null;
  birth_date: string | null;
  notes: string;
  status: "ACTIVE" | "ARCHIVED";
  tags: Tag[];
  created_at: string;
  updated_at: string;
}

export interface CustomerStats {
  total_visits: number;
  cancellations: number;
  no_shows: number;
  total_paid_minor: number;
  total_refunded_minor: number;
  average_check_minor: number;
  first_visit_at: string | null;
  last_visit_at: string | null;
  next_appointment_at: string | null;
}

export interface CustomerDetail extends Customer {
  stats: CustomerStats;
}

export interface ServiceBrief {
  id: string;
  name: string;
  price_minor: number;
  currency: string;
  duration_minutes: number;
  is_active: boolean;
}

export interface ServiceCategory {
  id: string;
  name: string;
  description: string | null;
  sort_order: number;
  created_at: string;
  updated_at: string;
}

export interface Service {
  id: string;
  category_id: string | null;
  category_name: string | null;
  name: string;
  description: string | null;
  price_minor: number;
  currency: string;
  duration_minutes: number;
  buffer_before_minutes: number;
  buffer_after_minutes: number;
  is_active: boolean;
  employee_ids: string[];
  created_at: string;
  updated_at: string;
}

export interface Employee {
  id: string;
  last_name: string;
  first_name: string;
  middle_name: string | null;
  phone: string | null;
  email: string | null;
  specializations: string[];
  bio: string | null;
  color: string;
  status: "ACTIVE" | "INACTIVE" | "DISMISSED";
  service_ids: string[];
  created_at: string;
  updated_at: string;
}

export interface EmployeeDetail extends Employee {
  services: ServiceBrief[];
  access: { user_id: string; email: string; last_login_at: string | null } | null;
}

export interface PaymentSummary {
  total_due_minor: number;
  paid_minor: number;
  refunded_minor: number;
  balance_minor: number;
  payment_status: PaymentStatus;
}

export interface AppointmentCustomer {
  id: string;
  last_name: string;
  first_name: string;
  middle_name: string | null;
  phone: string | null;
  email: string | null;
}

export interface AppointmentEmployee {
  id: string;
  last_name: string;
  first_name: string;
  middle_name: string | null;
  color: string;
}

export interface Appointment {
  id: string;
  status: AppointmentStatus;
  starts_at: string;
  ends_at: string;
  blocked_start_at: string;
  blocked_end_at: string;
  customer_id: string;
  employee_id: string;
  service_id: string;
  customer: AppointmentCustomer;
  employee: AppointmentEmployee;
  service_name: string;
  duration_minutes: number;
  buffer_before_minutes: number;
  buffer_after_minutes: number;
  base_price_minor: number;
  currency: string;
  discount_type: DiscountType;
  discount_value: number;
  discount_amount_minor: number;
  total_due_minor: number;
  client_comment: string | null;
  internal_note: string | null;
  cancellation_reason: string | null;
  cancelled_at: string | null;
  cancelled_by_user_id: string | null;
  created_by_user_id: string | null;
  updated_by_user_id: string | null;
  created_at: string;
  updated_at: string;
  payment_summary: PaymentSummary;
  allowed_actions: AppointmentAction[];
}

export interface AppointmentEvent {
  id: string;
  appointment_id: string;
  actor_user_id: string | null;
  actor_full_name: string | null;
  type:
    | "CREATED"
    | "UPDATED"
    | "RESCHEDULED"
    | "CONFIRMED"
    | "CANCELLED"
    | "COMPLETED"
    | "NO_SHOW"
    | "PAYMENT_RECORDED"
    | "REFUND_RECORDED";
  from_status: AppointmentStatus | null;
  to_status: AppointmentStatus | null;
  comment: string | null;
  changes: Record<string, unknown> | null;
  created_at: string;
}

export interface Payment {
  id: string;
  appointment_id: string;
  kind: PaymentKind;
  amount_minor: number;
  method: PaymentMethod;
  paid_at: string;
  note: string | null;
  created_by_user_id: string | null;
  created_at: string;
}

export interface PaymentResult {
  payment: Payment;
  payment_summary: PaymentSummary;
}

export interface AvailabilitySlot {
  start_at: string;
  end_at: string;
}

export interface AvailabilityDay {
  date: string;
  slots: AvailabilitySlot[];
}

export interface AvailabilityResponse {
  timezone: string;
  service_id: string;
  employee_id: string;
  days: AvailabilityDay[];
}

export interface NotificationItem {
  id: string;
  template_id: string | null;
  appointment_id: string | null;
  channel: "IN_APP" | "EMAIL" | "SMS" | "TELEGRAM" | "PUSH";
  event_type:
    | "appointment_booked"
    | "appointment_confirmed"
    | "appointment_cancelled"
    | "appointment_rescheduled"
    | "appointment_reminder"
    | "appointment_completed"
    | "staff_new_appointment";
  recipient_type: "USER" | "CUSTOMER";
  recipient_user_id: string | null;
  recipient_customer_id: string | null;
  recipient_address: string | null;
  subject: string;
  status: "PENDING" | "PROCESSING" | "SENT" | "FAILED" | "SKIPPED" | "CANCELLED";
  scheduled_for: string;
  attempts: number;
  next_attempt_at: string | null;
  sent_at: string | null;
  read_at: string | null;
  created_at: string;
}

export interface NotificationDetail extends NotificationItem {
  body: string;
  payload: Record<string, unknown>;
  last_error: string | null;
  locked_at: string | null;
  locked_by: string | null;
  recipient_name: string | null;
}

export interface MyNotificationsPage extends Page<NotificationItem> {
  unread_count: number;
}

export interface NotificationTemplate {
  id: string;
  code: NotificationItem["event_type"];
  channel: NotificationItem["channel"];
  subject: string;
  body: string;
  is_active: boolean;
  channel_configured: boolean;
  available_placeholders: string[];
  created_at: string;
  updated_at: string;
}

export interface NotificationTemplatesResponse {
  items: NotificationTemplate[];
  available_placeholders: string[];
  channels: { channel: NotificationItem["channel"]; configured: boolean }[];
}

export interface TenantUser {
  id: string;
  membership_id: string;
  email: string;
  full_name: string;
  role: Role;
  employee_id: string | null;
  customer_id: string | null;
  is_active: boolean;
  last_login_at: string | null;
  created_at: string;
}

export interface Interaction {
  id: string;
  customer_id: string;
  type: "NOTE" | "CALL" | "MESSAGE" | "OTHER";
  content: string;
  author_user_id: string | null;
  author_full_name: string | null;
  created_at: string;
}

export interface WeeklyRule {
  id?: string;
  weekday: number;
  start_time: string;
  end_time: string;
  kind: "WORK" | "BREAK";
}

export interface TimeOff {
  id: string;
  start_date: string;
  end_date: string;
  reason: string | null;
  created_at: string;
}

export interface ScheduleResponse {
  employee_id: string;
  weekly_rules: WeeklyRule[];
  overrides: Array<{
    date: string;
    kind: "DAY_OFF" | "CUSTOM_HOURS";
    note: string | null;
    intervals: WeeklyRule[];
  }>;
  time_off: TimeOff[];
}

export interface CustomerInput {
  last_name: string;
  first_name: string;
  middle_name?: string | null;
  phone?: string | null;
  email?: string | null;
  birth_date?: string | null;
  notes?: string | null;
  tag_ids?: string[];
  status?: "ACTIVE" | "ARCHIVED" | "INACTIVE";
}

export interface EmployeeInput {
  last_name: string;
  first_name: string;
  middle_name?: string | null;
  phone?: string | null;
  email?: string | null;
  specializations?: string[];
  bio?: string | null;
  color?: string;
  status?: Employee["status"];
}

export interface ServiceInput {
  name: string;
  category_id?: string | null;
  description?: string | null;
  price_minor: number;
  duration_minutes: number;
  buffer_before_minutes: number;
  buffer_after_minutes: number;
  is_active?: boolean;
}

export interface DiscountInput {
  type: DiscountType;
  value: number;
}

export interface AppointmentCreateInput {
  customer_id: string;
  service_id: string;
  employee_id: string;
  starts_at: string;
  client_comment?: string | null;
  internal_note?: string | null;
  discount?: DiscountInput | null;
}

export interface AppointmentUpdateInput {
  service_id?: string;
  employee_id?: string;
  starts_at?: string;
  client_comment?: string | null;
  internal_note?: string | null;
  discount?: DiscountInput | null;
}

export interface PaymentCreateInput {
  amount_minor: number;
  method: PaymentMethod;
  paid_at?: string;
  note?: string | null;
}

export interface RefundInput {
  amount_minor: number;
  method?: PaymentMethod;
  note?: string | null;
}

export interface TenantUpdateInput {
  name?: string;
  description?: string | null;
  contact_email?: string | null;
  contact_phone?: string | null;
  address?: string | null;
  timezone?: string;
  currency?: string;
  slot_step_minutes?: number;
  min_lead_minutes?: number;
  max_advance_days?: number;
  reminder_hours_before?: number;
  cancellation_cutoff_hours?: number;
}

export interface CategoryInput {
  name: string;
  description?: string | null;
  sort_order?: number;
}

export interface TagInput {
  name: string;
  color?: string;
}


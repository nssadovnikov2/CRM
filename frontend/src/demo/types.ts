import type {
  Appointment,
  AppointmentEvent,
  Customer,
  Employee,
  NotificationDetail,
  NotificationTemplate,
  Payment,
  Service,
  ServiceCategory,
  Tag,
  TenantRead,
  UserRead,
} from "@/types/api";

export interface DemoMembership {
  id: string;
  user_id: string;
  role: "ADMIN" | "EMPLOYEE" | "CUSTOMER";
  employee_id: string | null;
  customer_id: string | null;
  is_active: boolean;
}

export interface DemoUser extends UserRead {
  password: string;
}

export interface ScheduleRule {
  id: string;
  weekday: number;
  start_time: string;
  end_time: string;
  kind: "WORK" | "BREAK";
}

export interface ScheduleOverride {
  date: string;
  kind: "DAY_OFF" | "CUSTOM_HOURS";
  note: string | null;
  intervals: { start_time: string; end_time: string; kind: "WORK" | "BREAK" }[];
}

export interface TimeOff {
  id: string;
  employee_id: string;
  start_date: string;
  end_date: string;
  reason: string | null;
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

export interface DemoNotification extends NotificationDetail {
  dedupe_key: string;
}

export interface DemoState {
  version: number;
  seeded_at: string;
  tenant: TenantRead;
  users: DemoUser[];
  memberships: DemoMembership[];
  tags: Tag[];
  customers: Customer[];
  employees: Employee[];
  categories: ServiceCategory[];
  services: Service[];
  schedules: Record<string, { weekly_rules: ScheduleRule[]; overrides: ScheduleOverride[]; time_off: TimeOff[] }>;
  appointments: Appointment[];
  events: Record<string, AppointmentEvent[]>;
  payments: Payment[];
  notifications: DemoNotification[];
  templates: NotificationTemplate[];
  interactions: Interaction[];
  sessionUserId: string | null;
}

export type DemoRole = "ADMIN" | "EMPLOYEE" | "CUSTOMER";

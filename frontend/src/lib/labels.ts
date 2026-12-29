import type {
  AppointmentStatus,
  Employee,
  NotificationItem,
  PaymentMethod,
  PaymentStatus,
  Role,
} from "@/types/api";

export const ROLE_LABEL: Record<Role, string> = {
  ADMIN: "Администратор",
  EMPLOYEE: "Специалист",
  CUSTOMER: "Клиент",
};

export const APPOINTMENT_STATUS_LABEL: Record<AppointmentStatus, string> = {
  BOOKED: "Забронирована",
  CONFIRMED: "Подтверждена",
  COMPLETED: "Завершена",
  CANCELLED: "Отменена",
  NO_SHOW: "Неявка",
};

export const APPOINTMENT_STATUS_STYLE: Record<AppointmentStatus, string> = {
  BOOKED: "bg-sky-50 text-sky-700 border-sky-200/70",
  CONFIRMED: "bg-brand-50 text-brand-700 border-brand-200/70",
  COMPLETED: "bg-ink-100 text-ink-700 border-ink-200",
  CANCELLED: "bg-rose-50 text-rose-700 border-rose-200/70",
  NO_SHOW: "bg-amber-50 text-amber-800 border-amber-200/70",
};

export const APPOINTMENT_DOT: Record<AppointmentStatus, string> = {
  BOOKED: "bg-sky-500",
  CONFIRMED: "bg-brand-500",
  COMPLETED: "bg-ink-500",
  CANCELLED: "bg-rose-500",
  NO_SHOW: "bg-amber-500",
};

export const PAYMENT_STATUS_LABEL: Record<PaymentStatus, string> = {
  NOT_REQUIRED: "Не требуется",
  UNPAID: "Не оплачено",
  PARTIALLY_PAID: "Частично оплачено",
  PAID: "Оплачено",
  REFUNDED: "Возврат",
};

export const PAYMENT_STATUS_STYLE: Record<PaymentStatus, string> = {
  NOT_REQUIRED: "bg-ink-100 text-ink-600 border-ink-200",
  UNPAID: "bg-amber-50 text-amber-800 border-amber-200/70",
  PARTIALLY_PAID: "bg-sky-50 text-sky-700 border-sky-200/70",
  PAID: "bg-brand-50 text-brand-700 border-brand-200/70",
  REFUNDED: "bg-violet-50 text-violet-700 border-violet-200/70",
};

export const PAYMENT_METHOD_LABEL: Record<PaymentMethod, string> = {
  CASH: "Наличные",
  CARD: "Карта",
  TRANSFER: "Перевод",
  OTHER: "Другое",
};

export const DISCOUNT_TYPE_LABEL = {
  NONE: "Без скидки",
  PERCENT: "Процент",
  FIXED: "Фиксированная сумма",
} as const;

export const EMPLOYEE_STATUS_LABEL: Record<Employee["status"], string> = {
  ACTIVE: "Работает",
  INACTIVE: "Неактивен",
  DISMISSED: "Уволен",
};

export const NOTIFICATION_EVENT_LABEL: Record<NotificationItem["event_type"], string> = {
  appointment_booked: "Запись создана",
  appointment_confirmed: "Запись подтверждена",
  appointment_cancelled: "Запись отменена",
  appointment_rescheduled: "Запись перенесена",
  appointment_reminder: "Напоминание",
  appointment_completed: "Визит завершён",
  staff_new_appointment: "Новая запись (сотруднику)",
};

export const NOTIFICATION_STATUS_LABEL: Record<NotificationItem["status"], string> = {
  PENDING: "В очереди",
  PROCESSING: "Отправляется",
  SENT: "Отправлено",
  FAILED: "Ошибка",
  SKIPPED: "Пропущено",
  CANCELLED: "Отменено",
};

export const NOTIFICATION_STATUS_STYLE: Record<NotificationItem["status"], string> = {
  PENDING: "bg-sky-50 text-sky-700 border-sky-200/70",
  PROCESSING: "bg-violet-50 text-violet-700 border-violet-200/70",
  SENT: "bg-brand-50 text-brand-700 border-brand-200/70",
  FAILED: "bg-rose-50 text-rose-700 border-rose-200/70",
  SKIPPED: "bg-ink-100 text-ink-600 border-ink-200",
  CANCELLED: "bg-ink-100 text-ink-400 border-ink-200",
};

export const NOTIFICATION_CHANNEL_LABEL: Record<NotificationItem["channel"], string> = {
  IN_APP: "В приложении",
  EMAIL: "Email",
  SMS: "SMS",
  TELEGRAM: "Telegram",
  PUSH: "Push",
};

export const PLACEHOLDER_LABEL: Record<string, string> = {
  customer_name: "Имя клиента",
  service_name: "Название услуги",
  starts_at_local: "Дата и время визита",
  organization_name: "Название организации",
  employee_name: "Имя специалиста",
};

export const SPECIALIZATION_SUGGESTIONS = [
  "Лечебный массаж",
  "Классический массаж",
  "Спортивный массаж",
  "Детский массаж",
  "Лимфодренаж",
  "СПА-программы",
  "Стоун-терапия",
  "Косметология",
];

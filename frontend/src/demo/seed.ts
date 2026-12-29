import type {
  Appointment,
  AppointmentEvent,
  AppointmentEventType,
  AppointmentStatus,
  Customer,
  DiscountType,
  Employee,
  NotificationTemplate,
  Payment,
  PaymentMethod,
  PaymentSummary,
  Service,
  ServiceCategory,
  Tag,
} from "@/types/api";
import {
  addDaysKey,
  todayKey,
  weekdayIndex,
  zonedParts,
  zonedToUtcIso,
} from "@/lib/datetime";
import { toMinor } from "@/lib/utils";
import type {
  DemoNotification,
  DemoState,
  DemoUser,
  Interaction,
  ScheduleRule,
} from "./types";

export const DEMO_STORAGE_KEY = "balance-crm-demo-v1";
export const DEMO_TZ = "Europe/Moscow";
export const DEMO_TENANT_SLUG = "balance-demo";
export const DEMO_PASSWORD = "demo12345";

function mulberry32(seed: number): () => number {
  let a = seed;
  return () => {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

let idCounter = 0;
function nextId(prefix: number): string {
  idCounter += 1;
  return `${prefix.toString(16).padStart(8, "0")}-0000-4000-8000-${idCounter.toString(16).padStart(12, "0")}`;
}

export function paymentSummaryFor(
  totalDueMinor: number,
  payments: Pick<Payment, "appointment_id" | "kind" | "amount_minor">[],
  appointmentId: string,
): PaymentSummary {
  const own = payments.filter((item) => item.appointment_id === appointmentId);
  const paid = own.filter((item) => item.kind === "RECEIVED").reduce((sum, item) => sum + item.amount_minor, 0);
  const refunded = own.filter((item) => item.kind === "REFUND").reduce((sum, item) => sum + item.amount_minor, 0);
  const net = paid - refunded;
  const balance = Math.max(totalDueMinor - net, 0);
  let status: PaymentSummary["payment_status"];
  if (totalDueMinor === 0) status = "NOT_REQUIRED";
  else if (refunded > 0 && net === 0) status = "REFUNDED";
  else if (net === 0) status = "UNPAID";
  else if (net < totalDueMinor) status = "PARTIALLY_PAID";
  else status = "PAID";
  return {
    total_due_minor: totalDueMinor,
    paid_minor: paid,
    refunded_minor: refunded,
    balance_minor: balance,
    payment_status: status,
  };
}

export function pricingFor(
  basePriceMinor: number,
  type: DiscountType,
  value: number,
): { discount_amount_minor: number; total_due_minor: number } {
  let amount = 0;
  if (type === "PERCENT") amount = Math.floor((basePriceMinor * value) / 100);
  else if (type === "FIXED") amount = Math.min(value, basePriceMinor);
  return { discount_amount_minor: amount, total_due_minor: basePriceMinor - amount };
}

const DEFAULT_TEMPLATES: Omit<NotificationTemplate, "id" | "created_at" | "updated_at">[] = [
  {
    code: "appointment_booked",
    channel: "EMAIL",
    subject: "Запись создана — {{service_name}}",
    body: "Здравствуйте, {{customer_name}}!\n\nВы записаны в «{{organization_name}}» на услугу «{{service_name}}».\nСпециалист: {{employee_name}}.\nДата и время: {{starts_at_local}}.\n\nЕсли планы изменятся, пожалуйста, свяжитесь с администратором.",
    is_active: true,
    channel_configured: true,
    available_placeholders: [],
  },
  {
    code: "appointment_booked",
    channel: "IN_APP",
    subject: "Запись создана",
    body: "{{customer_name}}, вы записаны на «{{service_name}}» — {{starts_at_local}}. Специалист: {{employee_name}}.",
    is_active: true,
    channel_configured: true,
    available_placeholders: [],
  },
  {
    code: "appointment_confirmed",
    channel: "EMAIL",
    subject: "Запись подтверждена — {{service_name}}",
    body: "Здравствуйте, {{customer_name}}!\n\nВаша запись на услугу «{{service_name}}» в «{{organization_name}}» подтверждена.\nСпециалист: {{employee_name}}.\nДата и время: {{starts_at_local}}.",
    is_active: true,
    channel_configured: true,
    available_placeholders: [],
  },
  {
    code: "appointment_confirmed",
    channel: "IN_APP",
    subject: "Запись подтверждена",
    body: "Ваша запись на «{{service_name}}» подтверждена: {{starts_at_local}}, {{employee_name}}.",
    is_active: true,
    channel_configured: true,
    available_placeholders: [],
  },
  {
    code: "appointment_cancelled",
    channel: "EMAIL",
    subject: "Запись отменена — {{service_name}}",
    body: "Здравствуйте, {{customer_name}}!\n\nВаша запись на услугу «{{service_name}}» ({{starts_at_local}}) в «{{organization_name}}» отменена.",
    is_active: true,
    channel_configured: true,
    available_placeholders: [],
  },
  {
    code: "appointment_cancelled",
    channel: "IN_APP",
    subject: "Запись отменена",
    body: "Запись на «{{service_name}}» ({{starts_at_local}}) отменена.",
    is_active: true,
    channel_configured: true,
    available_placeholders: [],
  },
  {
    code: "appointment_rescheduled",
    channel: "EMAIL",
    subject: "Запись перенесена — {{service_name}}",
    body: "Здравствуйте, {{customer_name}}!\n\nВаша запись на услугу «{{service_name}}» перенесена.\nНовые дата и время: {{starts_at_local}}.\nСпециалист: {{employee_name}}.\nОрганизация: {{organization_name}}.",
    is_active: true,
    channel_configured: true,
    available_placeholders: [],
  },
  {
    code: "appointment_rescheduled",
    channel: "IN_APP",
    subject: "Запись перенесена",
    body: "Запись на «{{service_name}}» перенесена на {{starts_at_local}} ({{employee_name}}).",
    is_active: true,
    channel_configured: true,
    available_placeholders: [],
  },
  {
    code: "appointment_reminder",
    channel: "EMAIL",
    subject: "Напоминание о записи — {{service_name}}",
    body: "Здравствуйте, {{customer_name}}!\n\nНапоминаем о записи в «{{organization_name}}» на услугу «{{service_name}}».\nДата и время: {{starts_at_local}}.\nСпециалист: {{employee_name}}.",
    is_active: true,
    channel_configured: true,
    available_placeholders: [],
  },
  {
    code: "appointment_reminder",
    channel: "IN_APP",
    subject: "Напоминание о записи",
    body: "Напоминаем: «{{service_name}}» — {{starts_at_local}}, специалист {{employee_name}}.",
    is_active: true,
    channel_configured: true,
    available_placeholders: [],
  },
  {
    code: "appointment_completed",
    channel: "EMAIL",
    subject: "Спасибо за визит — {{organization_name}}",
    body: "Здравствуйте, {{customer_name}}!\n\nСпасибо, что посетили «{{organization_name}}». Будем рады видеть вас снова!",
    is_active: true,
    channel_configured: true,
    available_placeholders: [],
  },
  {
    code: "appointment_completed",
    channel: "IN_APP",
    subject: "Спасибо за визит",
    body: "Спасибо, что посетили «{{organization_name}}»! Будем рады видеть вас снова.",
    is_active: true,
    channel_configured: true,
    available_placeholders: [],
  },
  {
    code: "staff_new_appointment",
    channel: "IN_APP",
    subject: "Новая запись",
    body: "Новая запись: {{customer_name}} — «{{service_name}}», {{starts_at_local}}. Специалист: {{employee_name}}.",
    is_active: true,
    channel_configured: true,
    available_placeholders: [],
  },
];

export const DEMO_PLACEHOLDERS = [
  "customer_name",
  "service_name",
  "starts_at_local",
  "organization_name",
  "employee_name",
];

export function buildDemoState(): DemoState {
  idCounter = 10;
  const rng = mulberry32(20261229);
  const now = new Date();
  const nowIso = now.toISOString();
  const today = todayKey(DEMO_TZ);

  const tenantId = "10000000-0000-4000-8000-000000000001";
  const adminId = "20000000-0000-4000-8000-000000000001";
  const employeeUserIdOne = "20000000-0000-4000-8000-000000000002";
  const employeeUserIdTwo = "20000000-0000-4000-8000-000000000003";

  const users: DemoUser[] = [
    {
      id: adminId,
      email: "admin@demo.local",
      full_name: "Анна Воронцова",
      is_active: true,
      password: DEMO_PASSWORD,
    },
    {
      id: employeeUserIdOne,
      email: "employee@demo.local",
      full_name: "Елена Соколова",
      is_active: true,
      password: DEMO_PASSWORD,
    },
    {
      id: employeeUserIdTwo,
      email: "mikhail@demo.local",
      full_name: "Михаил Орлов",
      is_active: true,
      password: DEMO_PASSWORD,
    },
  ];

  const tagDefs: [string, string][] = [
    ["VIP", "#D97706"],
    ["Постоянный", "#0F8460"],
    ["Новый", "#0284C7"],
    ["Семья", "#7C3AED"],
    ["Корпоративный", "#475569"],
    ["Требует внимания", "#E11D48"],
  ];
  const tags: Tag[] = tagDefs.map(([name, color]) => ({
    id: nextId(3),
    name,
    color,
    created_at: nowIso,
    updated_at: nowIso,
  }));

  const employeeDefs: Array<{
    last: string;
    first: string;
    middle: string;
    phone: string;
    email: string;
    specs: string[];
    bio: string;
    color: string;
  }> = [
    {
      last: "Соколова",
      first: "Елена",
      middle: "Андреевна",
      phone: "+7 916 240-18-22",
      email: "elena@balance-demo.ru",
      specs: ["Лечебный массаж", "Лимфодренаж", "СПА-программы"],
      bio: "Старший массажист, стаж 12 лет. Специализируется на лечебном и лимфодренажном массаже, работает с хроническими болями в спине.",
      color: "#0F8460",
    },
    {
      last: "Орлов",
      first: "Михаил",
      middle: "Сергеевич",
      phone: "+7 925 733-51-08",
      email: "mikhail@balance-demo.ru",
      specs: ["Спортивный массаж", "Лечебный массаж", "Классический массаж"],
      bio: "Реабилитолог и спортивный массажист. Помогает восстановиться после тренировок и травм.",
      color: "#2563EB",
    },
    {
      last: "Лебедева",
      first: "Дарья",
      middle: "Игоревна",
      phone: "+7 903 118-64-70",
      email: "darya@balance-demo.ru",
      specs: ["СПА-программы", "Стоун-терапия", "Косметология"],
      bio: "Косметолог-эстетист, автор СПА-ритуалов кабинета. Особое внимание — уходу за лицом и телом.",
      color: "#A21CAF",
    },
    {
      last: "Кузнецов",
      first: "Артём",
      middle: "Павлович",
      phone: "+7 999 402-77-15",
      email: "artem@balance-demo.ru",
      specs: ["Классический массаж", "Стоун-терапия", "Спортивный массаж"],
      bio: "Массажист с медицинским образованием. Работает с осанкой и мышечными зажимами.",
      color: "#C2410C",
    },
  ];
  const employees: Employee[] = employeeDefs.map((def, index) => ({
    id: nextId(4),
    last_name: def.last,
    first_name: def.first,
    middle_name: def.middle,
    phone: def.phone,
    email: def.email,
    specializations: def.specs,
    bio: def.bio,
    color: def.color,
    status: "ACTIVE",
    service_ids: [],
    created_at: new Date(now.getTime() - (400 - index * 60) * 86400000).toISOString(),
    updated_at: nowIso,
  }));

  const catDefs: [string, string, string][] = [
    ["Массаж", "Классические и лечебные техники", "#0F8460"],
    ["СПА-программы", "Ритуалы для восстановления и расслабления", "#A21CAF"],
    ["Косметология", "Уход за лицом", "#0284C7"],
    ["Консультации", "Первичный приём и подбор программы", "#64748B"],
  ];
  const categories: ServiceCategory[] = catDefs.map(([name, description], index) => ({
    id: nextId(5),
    name,
    description,
    sort_order: index + 1,
    created_at: nowIso,
    updated_at: nowIso,
  }));
  const categoryId = (name: string) => categories.find((item) => item.name === name)!.id;

  const serviceDefs: Array<{
    name: string;
    category: string;
    price: number;
    duration: number;
    before?: number;
    after?: number;
    description: string;
    employees: number[];
  }> = [
    {
      name: "Классический массаж всего тела",
      category: "Массаж",
      price: 4500,
      duration: 60,
      before: 10,
      after: 15,
      description: "Глубокая проработка всех групп мышц: снимает напряжение, улучшает кровообращение и возвращает лёгкость.",
      employees: [0, 1, 3],
    },
    {
      name: "Лечебный массаж спины",
      category: "Массаж",
      price: 5200,
      duration: 60,
      before: 10,
      after: 15,
      description: "Прицельная работа с шейно-грудным и поясничным отделами. Помогает при болях и остеохондрозе.",
      employees: [0, 1, 3],
    },
    {
      name: "Лимфодренажный массаж",
      category: "Массаж",
      price: 6200,
      duration: 75,
      before: 10,
      after: 15,
      description: "Мягкая техника для снятия отёчности, вывода лишней жидкости и улучшения тонуса кожи.",
      employees: [0, 2],
    },
    {
      name: "Спортивный массаж",
      category: "Массаж",
      price: 5500,
      duration: 60,
      before: 10,
      after: 15,
      description: "Восстановительный массаж для активных людей: снимает крепатуру и ускоряет восстановление после нагрузок.",
      employees: [1, 3],
    },
    {
      name: "Детский массаж",
      category: "Массаж",
      price: 3800,
      duration: 45,
      before: 10,
      after: 10,
      description: "Бережный массаж для детей от 3 лет: укрепляет мышцы, улучшает осанку и сон.",
      employees: [0, 1],
    },
    {
      name: "Антицеллюлитный массаж",
      category: "Массаж",
      price: 5800,
      duration: 60,
      before: 10,
      after: 15,
      description: "Интенсивная проработка проблемных зон с лимфодренажным эффектом. Курсом от 8 процедур.",
      employees: [0, 2],
    },
    {
      name: "СПА-ритуал «Тишина»",
      category: "СПА-программы",
      price: 11500,
      duration: 120,
      before: 15,
      after: 20,
      description: "Два часа полного расслабления: пилинг, обёртывание, массаж и травяной чай в лаунж-зоне.",
      employees: [0, 2],
    },
    {
      name: "Стоун-терапия",
      category: "СПА-программы",
      price: 7900,
      duration: 90,
      before: 15,
      after: 20,
      description: "Горячие базальтовые камни прогревают мышцы и снимают глубокое напряжение.",
      employees: [2, 3],
    },
    {
      name: "Чистка лица ультразвуковая",
      category: "Косметология",
      price: 5400,
      duration: 60,
      before: 10,
      after: 15,
      description: "Деликатное очищение пор, выравнивание тона и свежесть кожи без агрессивного воздействия.",
      employees: [2],
    },
    {
      name: "Пилинг ферментативный",
      category: "Косметология",
      price: 4200,
      duration: 45,
      before: 10,
      after: 15,
      description: "Мягкое обновление кожи ферментами: уменьшает неровности и придаёт сияние.",
      employees: [2],
    },
    {
      name: "Консультация специалиста",
      category: "Консультации",
      price: 1500,
      duration: 30,
      before: 5,
      after: 10,
      description: "Первичный приём: оценка состояния, подбор программы и ответы на вопросы.",
      employees: [0, 1, 2, 3],
    },
  ];
  const services: Service[] = serviceDefs.map((def) => {
    const employeeIds = def.employees.map((index) => employees[index].id);
    return {
      id: nextId(6),
      category_id: categoryId(def.category),
      category_name: def.category,
      name: def.name,
      description: def.description,
      price_minor: def.price * 100,
      currency: "RUB",
      duration_minutes: def.duration,
      buffer_before_minutes: def.before ?? 10,
      buffer_after_minutes: def.after ?? 15,
      is_active: true,
      employee_ids: employeeIds,
      created_at: new Date(now.getTime() - 300 * 86400000).toISOString(),
      updated_at: nowIso,
    };
  });
  services.forEach((service) => {
    employees.forEach((employee) => {
      if (service.employee_ids.includes(employee.id)) employee.service_ids.push(service.id);
    });
  });

  // ---------- Schedules ----------
  const schedules: DemoState["schedules"] = {};
  const schedulePlan: Array<{ work: [number, string, string][]; break?: [number, number, string, string][] }> = [
    {
      work: [
        [0, "09:00", "19:00"],
        [1, "09:00", "19:00"],
        [2, "09:00", "19:00"],
        [3, "09:00", "19:00"],
        [4, "09:00", "19:00"],
        [5, "10:00", "16:00"],
      ],
      break: [
        [0, 1, "13:00", "14:00"],
        [2, 3, "13:00", "14:00"],
        [4, 2, "13:00", "14:00"],
        [5, 1, "13:00", "13:30"],
      ],
    },
    {
      work: [
        [0, "10:00", "20:00"],
        [1, "10:00", "20:00"],
        [2, "10:00", "20:00"],
        [3, "10:00", "20:00"],
        [4, "10:00", "20:00"],
        [5, "10:00", "17:00"],
      ],
      break: [
        [0, 1, "14:00", "15:00"],
        [2, 3, "14:00", "15:00"],
        [4, 2, "14:00", "15:00"],
      ],
    },
    {
      work: [
        [1, "11:00", "20:00"],
        [2, "11:00", "20:00"],
        [3, "11:00", "20:00"],
        [4, "11:00", "20:00"],
        [5, "11:00", "18:00"],
      ],
      break: [
        [1, 2, "15:00", "16:00"],
        [3, 4, "15:00", "16:00"],
      ],
    },
    {
      work: [
        [0, "09:00", "18:00"],
        [1, "09:00", "18:00"],
        [2, "09:00", "18:00"],
        [3, "09:00", "18:00"],
        [4, "09:00", "18:00"],
      ],
      break: [
        [0, 1, "13:00", "14:00"],
        [2, 3, "13:00", "14:00"],
        [4, 4, "13:00", "14:00"],
      ],
    },
  ];
  employees.forEach((employee, index) => {
    const plan = schedulePlan[index];
    const weekly_rules: ScheduleRule[] = [];
    plan.work.forEach(([weekday, start, end]) => {
      weekly_rules.push({ id: nextId(7), weekday, start_time: start, end_time: end, kind: "WORK" });
    });
    (plan.break ?? []).forEach(([weekday, , start, end]) => {
      weekly_rules.push({ id: nextId(7), weekday, start_time: start, end_time: end, kind: "BREAK" });
    });
    const time_off =
      index === 1
        ? [
            {
              id: nextId(8),
              employee_id: employee.id,
              start_date: addDaysKey(today, 18),
              end_date: addDaysKey(today, 22),
              reason: "Учебный отпуск",
              created_at: nowIso,
            },
          ]
        : index === 2
          ? [
              {
                id: nextId(8),
                employee_id: employee.id,
                start_date: addDaysKey(today, 9),
                end_date: addDaysKey(today, 9),
                reason: "Профильная конференция",
                created_at: nowIso,
              },
            ]
          : [];
    schedules[employee.id] = { weekly_rules, overrides: [], time_off };
  });

  // ---------- Customers ----------
  const customerDefs: Array<{
    last: string;
    first: string;
    middle?: string;
    phone: string;
    email: string;
    tags: string[];
    notes?: string;
    birth?: string;
    archived?: boolean;
  }> = [
    { last: "Ковалёва", first: "Алина", middle: "Владимировна", phone: "+7 916 384-21-07", email: "a.kovaleva@example.com", tags: ["VIP", "Постоянный"], notes: "Предпочитает лимфодренажный массаж и тишину в кабинете. Аллергия на эвкалипт.", birth: "1991-04-18" },
    { last: "Соколов", first: "Дмитрий", middle: "Андреевич", phone: "+7 925 617-43-90", email: "d.sokolov@example.com", tags: ["Постоянный"], notes: "Ходит по вторникам и четвергам после тренировок. Спина: поясничный отдел.", birth: "1986-11-02" },
    { last: "Белова", first: "Марина", middle: "Олеговна", phone: "+7 903 245-88-16", email: "m.belova@example.com", tags: ["Новый"], notes: "Пришла по рекомендации. Подарочный сертификат на СПА-ритуал.", birth: "1995-07-23" },
    { last: "Волков", first: "Сергей", middle: "Петрович", phone: "+7 917 802-35-64", email: "s.volkov@example.com", tags: ["Постоянный", "Семья"], notes: "Записывает супругу и дочь. Удобное время — после 18:00.", birth: "1980-02-14" },
    { last: "Морозова", first: "Екатерина", middle: "Ильинична", phone: "+7 926 410-72-39", email: "e.morozova@example.com", tags: ["VIP"], notes: "Корпоративный договор с компанией «Северный ветер». Счёт на организацию.", birth: "1989-09-30" },
    { last: "Лебедев", first: "Алексей", middle: "Викторович", phone: "+7 915 336-90-25", email: "a.lebedev@example.com", tags: ["Корпоративный"], notes: "Оплата по корпоративному договору, закрывающие документы в конце месяца.", birth: "1984-06-12" },
    { last: "Никитина", first: "Ольга", middle: "Романовна", phone: "+7 909 528-14-73", email: "o.nikitina@example.com", tags: ["Новый"], notes: "Первичная консультация по осанке.", birth: "1998-01-19" },
    { last: "Громов", first: "Павел", middle: "Сергеевич", phone: "+7 962 380-56-41", email: "p.gromov@example.com", tags: ["Постоянный"], notes: "Любит интенсивный спортивный массаж. Работает вахтовым методом.", birth: "1988-03-05" },
    { last: "Фёдорова", first: "Наталья", middle: "Михайловна", phone: "+7 916 774-20-58", email: "n.fedorova@example.com", tags: ["VIP", "Постоянный"], notes: "Курс антицеллюлитного массажа, по средам вечером.", birth: "1993-12-08" },
    { last: "Васильев", first: "Игорь", middle: "Николаевич", phone: "+7 985 201-66-32", email: "i.vasiliev@example.com", tags: [], notes: "Подарили сертификат на классический массаж.", birth: "1977-08-27" },
    { last: "Зайцева", first: "Юлия", middle: "Андреевна", phone: "+7 903 655-30-84", email: "y.zaytseva@example.com", tags: ["Семья"], notes: "Ходит вместе с мамой, удобно записывать в соседние слоты.", birth: "1992-05-16" },
    { last: "Павлов", first: "Роман", middle: "Дмитриевич", phone: "+7 926 118-47-52", email: "r.pavlov@example.com", tags: ["Требует внимания"], notes: "Дважды не предупредил об отмене. Напоминать звонком за день.", birth: "1983-10-11" },
    { last: "Смирнова", first: "Виктория", middle: "Алексеевна", phone: "+7 909 742-51-09", email: "v.smirnova@example.com", tags: ["Новый"], notes: "Интересуется уходом за лицом, чувствительная кожа.", birth: "1999-02-21" },
    { last: "Ершова", first: "Ксения", middle: "Валерьевна", phone: "+7 915 490-23-67", email: "k.ershova@example.com", tags: [], notes: "", birth: "1990-07-07" },
    { last: "Тихонов", first: "Андрей", middle: "Олегович", phone: "+7 962 815-39-20", email: "a.tikhonov@example.com", tags: ["Корпоративный"], notes: "Корпоративная программа wellbeing для сотрудников IT-компании.", birth: "1987-04-29" },
    { last: "Романова", first: "Инна", middle: "Сергеевна", phone: "+7 903 227-48-15", email: "i.romanova@example.com", tags: [], notes: "Переехала в другой город, карточка в архиве.", archived: true, birth: "1979-09-13" },
  ];
  const customers: Customer[] = customerDefs.map((def, index) => ({
    id: nextId(9),
    last_name: def.last,
    first_name: def.first,
    middle_name: def.middle ?? null,
    phone: def.phone,
    email: def.email,
    birth_date: def.birth ?? null,
    notes: def.notes ?? "",
    status: def.archived ? "ARCHIVED" : "ACTIVE",
    tags: def.tags.map((name) => tags.find((tag) => tag.name === name)!),
    created_at: new Date(now.getTime() - (420 - index * 19) * 86400000).toISOString(),
    updated_at: nowIso,
  }));
  const activeCustomers = customers.filter((item) => item.status === "ACTIVE");

  // ---------- Appointments ----------
  const appointments: Appointment[] = [];
  const events: Record<string, AppointmentEvent[]> = {};
  const payments: Payment[] = [];
  const usedWindow = new Map<string, Array<[number, number]>>();
  const paymentMethods: PaymentMethod[] = ["CARD", "CARD", "CARD", "CASH", "CASH", "TRANSFER", "OTHER"];
  const nowMs = now.getTime();
  const pick = <T,>(items: T[]): T => items[Math.floor(rng() * items.length)];
  const weightedCustomer = (): Customer => {
    const roll = rng();
    if (roll < 0.45) return activeCustomers[Math.floor(rng() * 9)];
    return activeCustomers[Math.floor(rng() * activeCustomers.length)];
  };
  const timeToMin = (value: string) => {
    const [h, m] = value.split(":").map(Number);
    return h * 60 + m;
  };

  function addEvent(
    appointmentId: string,
    type: AppointmentEventType,
    createdAt: string,
    options: {
      from?: AppointmentStatus | null;
      to?: AppointmentStatus | null;
      comment?: string | null;
      changes?: Record<string, unknown> | null;
      actorUserId?: string | null;
    } = {},
  ) {
    const list = events[appointmentId] ?? [];
    list.push({
      id: nextId(10),
      appointment_id: appointmentId,
      actor_user_id: options.actorUserId === undefined ? adminId : options.actorUserId,
      actor_full_name: options.actorUserId === null ? null : "Анна Воронцова",
      type,
      from_status: options.from ?? null,
      to_status: options.to ?? null,
      comment: options.comment ?? null,
      changes: options.changes ?? null,
      created_at: createdAt,
    });
    events[appointmentId] = list;
  }

  function addPayment(
    appointmentId: string,
    kind: Payment["kind"],
    amountMinor: number,
    method: PaymentMethod,
    paidAt: string,
    note: string | null = null,
  ): Payment {
    const payment: Payment = {
      id: nextId(11),
      appointment_id: appointmentId,
      kind,
      amount_minor: amountMinor,
      method,
      paid_at: paidAt,
      note,
      created_by_user_id: adminId,
      created_at: paidAt,
    };
    payments.push(payment);
    return payment;
  }

  for (let dayOffset = -42; dayOffset <= 22; dayOffset += 1) {
    const dayKey = addDaysKey(today, dayOffset);
    const weekday = weekdayIndex(dayKey);
    employees.forEach((employee, employeeIndex) => {
      const weekly = schedules[employee.id].weekly_rules.filter(
        (rule) => rule.weekday === weekday && rule.kind === "WORK",
      );
      if (weekly.length === 0) return;
      const work = weekly[0];
      const breaks = schedules[employee.id].weekly_rules.filter(
        (rule) => rule.weekday === weekday && rule.kind === "BREAK",
      );
      const key = `${dayKey}:${employee.id}`;
      const busy = usedWindow.get(key) ?? [];
      // realistic density: most weekdays have 1-3 bookings per specialist
      const densityRoll = rng();
      let count = 0;
      if (weekday === 5) count = densityRoll < 0.3 ? 0 : densityRoll < 0.7 ? 1 : 2;
      else count = densityRoll < 0.14 ? 0 : densityRoll < 0.45 ? 1 : densityRoll < 0.8 ? 2 : 3;
      if (employeeIndex === 2 && weekday === 0) count = 0;
      const compatible = services.filter((service) => service.employee_ids.includes(employee.id));
      const workStart = timeToMin(work.start_time);
      const workEnd = timeToMin(work.end_time);

      for (let k = 0; k < count; k += 1) {
        let placed = false;
        for (let attempt = 0; attempt < 18 && !placed; attempt += 1) {
          const service = pick(compatible.filter((item) => item.duration_minutes <= 120));
          const latestStart = workEnd - service.duration_minutes - 30;
          if (latestStart <= workStart) continue;
          const rawStart = workStart + Math.floor(rng() * Math.max(1, (latestStart - workStart) / 15)) * 15;
          const blockBefore = rawStart - service.buffer_before_minutes;
          const blockEnd = rawStart + service.duration_minutes + service.buffer_after_minutes;
          if (blockEnd > workEnd + 15) continue;
          if (breaks.some((b) => rawStart < timeToMin(b.end_time) + 10 && blockEnd > timeToMin(b.start_time) - 10)) continue;
          if (busy.some(([s, e]) => blockBefore < e + 10 && blockEnd > s - 10)) continue;
          // don't generate for past dates after 22 days back relative to today at some point; fine
          busy.push([blockBefore, blockEnd]);
          usedWindow.set(key, busy);
          placed = true;

          const startsAt = zonedToUtcIso(dayKey, `${String(Math.floor(rawStart / 60)).padStart(2, "0")}:${String(rawStart % 60).padStart(2, "0")}`, DEMO_TZ);
          const startsMs = new Date(startsAt).getTime();
          const endsAt = new Date(startsMs + service.duration_minutes * 60000).toISOString();
          const blockedStart = new Date(startsMs - service.buffer_before_minutes * 60000).toISOString();
          const blockedEnd = new Date(startsMs + (service.duration_minutes + service.buffer_after_minutes) * 60000).toISOString();

          let status: AppointmentStatus;
          if (startsMs + service.duration_minutes * 60000 <= nowMs) {
            const r = rng();
            if (r < 0.06) status = "CANCELLED";
            else if (r < 0.11) status = "NO_SHOW";
            else status = "COMPLETED";
          } else if (startsMs <= nowMs) {
            status = "CONFIRMED";
          } else {
            const r = rng();
            if (r < 0.05) status = "CANCELLED";
            else if (r < 0.72) status = "CONFIRMED";
            else status = "BOOKED";
          }

          const customer = weightedCustomer();
          const id = nextId(12);
          const createdMs = startsMs - (rng() < 0.5 ? (1 + Math.floor(rng() * 4)) * 86400000 : Math.floor(rng() * 6) * 3600000 + 1800000);
          const createdIso = new Date(Math.min(createdMs, nowMs - 900000)).toISOString();

          let discountType: DiscountType = "NONE";
          let discountValue = 0;
          const dRoll = rng();
          if (dRoll < 0.07) {
            discountType = "PERCENT";
            discountValue = 10;
          } else if (dRoll < 0.13) {
            discountType = "PERCENT";
            discountValue = 5;
          } else if (dRoll < 0.18 && service.price_minor > 400000) {
            discountType = "FIXED";
            discountValue = 50000;
          }
          const pricing = pricingFor(service.price_minor, discountType, discountValue);

          const appointment: Appointment = {
            id,
            status,
            starts_at: startsAt,
            ends_at: endsAt,
            blocked_start_at: blockedStart,
            blocked_end_at: blockedEnd,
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
            duration_minutes: service.duration_minutes,
            buffer_before_minutes: service.buffer_before_minutes,
            buffer_after_minutes: service.buffer_after_minutes,
            base_price_minor: service.price_minor,
            currency: service.currency,
            discount_type: discountType,
            discount_value: discountValue,
            discount_amount_minor: pricing.discount_amount_minor,
            total_due_minor: pricing.total_due_minor,
            client_comment: rng() < 0.18 ? pick(["Пожалуйста, без масел с сильным ароматом", "Нужна консультация перед сеансом", "Удобно начать на 10 минут позже", "Первое посещение, просьба встретить у входа"]) : null,
            internal_note: rng() < 0.12 ? pick(["Постоянный клиент — предложить курс", "Уточнить самочувствие после сеанса", "Есть подарочный сертификат"]) : null,
            cancellation_reason: status === "CANCELLED" ? pick(["Клиент заболел", "Изменились планы", "Перенос на другую дату", "Не смог приехать из-за пробок"]) : null,
            cancelled_at: status === "CANCELLED" ? new Date(Math.min(startsMs - 3600000, nowMs - 600000)).toISOString() : null,
            cancelled_by_user_id: status === "CANCELLED" ? adminId : null,
            created_by_user_id: adminId,
            updated_by_user_id: adminId,
            created_at: createdIso,
            updated_at: createdIso,
            payment_summary: {
              total_due_minor: pricing.total_due_minor,
              paid_minor: 0,
              refunded_minor: 0,
              balance_minor: pricing.total_due_minor,
              payment_status: "UNPAID",
            },
            allowed_actions: [],
          };

          addEvent(id, "CREATED", createdIso, { to: status === "BOOKED" ? "BOOKED" : null, changes: { starts_at: { from: null, to: startsAt } } });
          if (status === "CONFIRMED" || status === "COMPLETED" || status === "NO_SHOW" || (status === "CANCELLED" && rng() < 0.5)) {
            addEvent(id, "CONFIRMED", new Date(Math.min(startsMs - 7200000, nowMs - 900000)).toISOString(), { from: "BOOKED", to: "CONFIRMED" });
          }
          if (status === "COMPLETED") {
            addEvent(id, "COMPLETED", new Date(startsMs + service.duration_minutes * 60000 + 300000).toISOString(), { from: "CONFIRMED", to: "COMPLETED" });
          } else if (status === "NO_SHOW") {
            addEvent(id, "NO_SHOW", new Date(startsMs + 20 * 60000).toISOString(), { from: "CONFIRMED", to: "NO_SHOW", comment: "Клиент не пришёл и не предупредил" });
          } else if (status === "CANCELLED") {
            addEvent(id, "CANCELLED", appointment.cancelled_at ?? createdIso, { from: rng() < 0.5 ? "BOOKED" : "CONFIRMED", to: "CANCELLED", comment: appointment.cancellation_reason });
          }

          // Payments
          const method = pick(paymentMethods);
          if (status === "COMPLETED") {
            const payRoll = rng();
            if (payRoll < 0.8) {
              // paid in full; some split into prepayment + remainder
              if (rng() < 0.18 && pricing.total_due_minor >= 200000) {
                const first = Math.round(pricing.total_due_minor * 0.3);
                const p1 = addPayment(id, "RECEIVED", first, "CARD", new Date(createdMs + 600000).toISOString(), "Предоплата 30%");
                const p2 = addPayment(id, "RECEIVED", pricing.total_due_minor - first, method, new Date(startsMs + service.duration_minutes * 60000 + 120000).toISOString(), "Оплата на приёме");
                addEvent(id, "PAYMENT_RECORDED", p1.created_at, { actorUserId: adminId, changes: { payment_id: p1.id, kind: "RECEIVED", amount_minor: p1.amount_minor } });
                addEvent(id, "PAYMENT_RECORDED", p2.created_at, { actorUserId: adminId, changes: { payment_id: p2.id, kind: "RECEIVED", amount_minor: p2.amount_minor } });
              } else {
                const p1 = addPayment(id, "RECEIVED", pricing.total_due_minor, method, new Date(startsMs + service.duration_minutes * 60000 + 180000).toISOString(), null);
                addEvent(id, "PAYMENT_RECORDED", p1.created_at, { actorUserId: adminId, changes: { payment_id: p1.id, kind: "RECEIVED", amount_minor: p1.amount_minor } });
              }
            } else if (payRoll < 0.9) {
              const amount = Math.round((pricing.total_due_minor * 0.5) / 100) * 100;
              const p1 = addPayment(id, "RECEIVED", amount, method, new Date(startsMs + service.duration_minutes * 60000 + 180000).toISOString(), "Частичная оплата, остаток — позднее");
              addEvent(id, "PAYMENT_RECORDED", p1.created_at, { actorUserId: adminId, changes: { payment_id: p1.id, kind: "RECEIVED", amount_minor: amount } });
            }
          } else if (status === "CANCELLED") {
            if (rng() < 0.35) {
              const prepay = Math.round(pricing.total_due_minor * 0.3);
              const p1 = addPayment(id, "RECEIVED", prepay, "CARD", new Date(createdMs + 300000).toISOString(), "Предоплата при записи");
              addEvent(id, "PAYMENT_RECORDED", p1.created_at, { changes: { payment_id: p1.id, kind: "RECEIVED", amount_minor: prepay } });
              if (rng() < 0.7) {
                const refund = addPayment(id, "REFUND", prepay, "CARD", new Date(Math.max(new Date(appointment.cancelled_at ?? nowIso).getTime() + 600000, createdMs + 900000)).toISOString(), "Возврат предоплаты");
                addEvent(id, "REFUND_RECORDED", refund.created_at, { changes: { payment_id: refund.id, kind: "REFUND", amount_minor: prepay, original_payment_id: p1.id } });
              }
            }
          } else {
            // upcoming active appointments: some prepaid
            if (rng() < 0.32) {
              const prepay = Math.round(pricing.total_due_minor * (rng() < 0.5 ? 0.3 : 0.5));
              const p1 = addPayment(id, "RECEIVED", prepay, rng() < 0.7 ? "CARD" : "TRANSFER", new Date(Math.min(createdMs + 600000, nowMs - 120000)).toISOString(), "Предоплата при записи");
              addEvent(id, "PAYMENT_RECORDED", p1.created_at, { changes: { payment_id: p1.id, kind: "RECEIVED", amount_minor: prepay } });
            }
          }

          appointment.payment_summary = paymentSummaryFor(pricing.total_due_minor, payments, id);
          appointments.push(appointment);
        }
      }
    });
  }
  appointments.sort((a, b) => a.starts_at.localeCompare(b.starts_at));

  // ---------- Interactions ----------
  const interactions: Interaction[] = [];
  const interactionSamples: Array<[Interaction["type"], string, number]> = [
    ["CALL", "Уточнила самочувствие после сеанса, рекомендовала курс из 5 процедур.", 6],
    ["NOTE", "Постоянный клиент. Предпочитает специалиста Елену Андреевну.", 24],
    ["MESSAGE", "Отправили напоминание о записи и памятку по подготовке к сеансу.", 2],
    ["NOTE", "Обсудили программу: начать с лимфодренажного массажа, затем подключить СПА-ритуал.", 12],
  ];
  customers.slice(0, 10).forEach((customer, index) => {
    const sample = interactionSamples[index % interactionSamples.length];
    interactions.push({
      id: nextId(13),
      customer_id: customer.id,
      type: sample[0],
      content: sample[1],
      author_user_id: adminId,
      author_full_name: "Анна Воронцова",
      created_at: new Date(nowMs - sample[2] * 3600000).toISOString(),
    });
    if (index % 3 === 0) {
      const second = interactionSamples[(index + 1) % interactionSamples.length];
      interactions.push({
        id: nextId(13),
        customer_id: customer.id,
        type: second[0],
        content: second[1],
        author_user_id: adminId,
        author_full_name: "Анна Воронцова",
        created_at: new Date(nowMs - (sample[2] + 50) * 3600000).toISOString(),
      });
    }
  });

  // ---------- Templates ----------
  const templates: NotificationTemplate[] = DEFAULT_TEMPLATES.map((template) => ({
    ...template,
    id: nextId(14),
    available_placeholders: DEMO_PLACEHOLDERS,
    created_at: new Date(nowMs - 500 * 86400000).toISOString(),
    updated_at: new Date(nowMs - 500 * 86400000).toISOString(),
  }));

  // ---------- Notifications ----------
  const notifications: DemoNotification[] = [];
  const templateByKey = new Map(templates.map((template) => [`${template.code}:${template.channel}`, template]));
  const fmtLocalDate = (iso: string) => {
    const d = new Date(iso);
    const p = zonedParts(d, DEMO_TZ);
    const pad = (n: number) => String(n).padStart(2, "0");
    return `${pad(p.day)}.${pad(p.month)}.${p.year} ${pad(p.hour)}:${pad(p.minute)}`;
  };
  function render(template: NotificationTemplate, values: Record<string, string>): { subject: string; body: string } {
    const replace = (source: string) => source.replace(/\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}/g, (match, name: string) => values[name] ?? match);
    return { subject: replace(template.subject), body: replace(template.body) };
  }
  let notificationCounter = 0;
  function pushNotification(args: {
    appointment: Appointment;
    code: NotificationTemplate["code"];
    channel: NotificationTemplate["channel"];
    recipientType: "USER" | "CUSTOMER";
    recipientAddress: string | null;
    recipientUserId: string | null;
    recipientCustomerId: string | null;
    scheduledFor: Date;
    dedupeBase: string;
    status: DemoNotification["status"];
    createdAt?: string;
    sentAt?: string | null;
    readAt?: string | null;
    attempts?: number;
    lastError?: string | null;
    nextAttemptAt?: string | null;
  }): DemoNotification | null {
    const template = templateByKey.get(`${args.code}:${args.channel}`);
    if (!template || !template.is_active) return null;
    const appointment = args.appointment;
    const customer = customers.find((item) => item.id === appointment.customer_id);
    const employee = employees.find((item) => item.id === appointment.employee_id);
    const values: Record<string, string> = {
      customer_name: customer ? `${customer.last_name} ${customer.first_name}${customer.middle_name ? ` ${customer.middle_name}` : ""}` : "",
      service_name: appointment.service_name,
      starts_at_local: fmtLocalDate(appointment.starts_at),
      organization_name: tenantName,
      employee_name: employee ? `${employee.last_name} ${employee.first_name}` : "",
    };
    const rendered = render(template, values);
    notificationCounter += 1;
    const createdAt = args.createdAt ?? new Date().toISOString();
    const dedupeKey = `${args.dedupeBase}:${args.channel.toLowerCase()}:${args.recipientType === "CUSTOMER" ? `customer:${args.recipientCustomerId}` : `user:${args.recipientUserId}`}:${notificationCounter}`;
    const notification: DemoNotification = {
      id: nextId(15),
      template_id: template.id,
      appointment_id: appointment.id,
      channel: args.channel,
      event_type: args.code,
      recipient_type: args.recipientType,
      recipient_user_id: args.recipientUserId,
      recipient_customer_id: args.recipientCustomerId,
      recipient_address: args.recipientAddress,
      subject: rendered.subject,
      body: rendered.body,
      payload: values,
      last_error: args.lastError ?? null,
      locked_at: null,
      locked_by: null,
      recipient_name:
        args.recipientType === "CUSTOMER"
          ? values.customer_name
          : users.find((user) => user.id === args.recipientUserId)?.full_name ?? null,
      status: args.status,
      scheduled_for: args.scheduledFor.toISOString(),
      attempts: args.attempts ?? (args.status === "PENDING" || args.status === "CANCELLED" ? 0 : 1),
      next_attempt_at: args.nextAttemptAt ?? null,
      sent_at: args.sentAt ?? (args.status === "SENT" ? createdAt : null),
      read_at: args.readAt ?? null,
      created_at: createdAt,
      dedupe_key: dedupeKey,
    };
    notifications.push(notification);
    return notification;
  }
  // tenantName is hoisted below via function-scoped const; define now
  const tenantName = "Массажный кабинет «Баланс»";

  const notificationWindowStart = nowMs - 7 * 86400000;
  const notificationWindowEnd = nowMs + 10 * 86400000;
  let failedInjected = false;
  appointments.forEach((appointment) => {
    const startsMs = new Date(appointment.starts_at).getTime();
    if (startsMs < notificationWindowStart || startsMs > notificationWindowEnd) return;
    const customer = customers.find((item) => item.id === appointment.customer_id);
    const employee = employees.find((item) => item.id === appointment.employee_id);
    const employeeUser = employee ? users.find((user) => user.id === (employee.id === employees[0].id ? employeeUserIdOne : employee.id === employees[1].id ? employeeUserIdTwo : "")) : undefined;
    const beforeStart = (hours: number) => new Date(startsMs - hours * 3600000);
    const createdAt = new Date(Math.min(new Date(appointment.created_at).getTime(), nowMs - 3600000)).toISOString();
    const isPastVisit = startsMs + appointment.duration_minutes * 60000 <= nowMs;
    const isCancelled = appointment.status === "CANCELLED";

    // Booked email
    const bookedScheduled = new Date(Math.min(new Date(appointment.created_at).getTime() + 60000, nowMs - 600000));
    if (customer?.email) {
      if (!failedInjected && appointment.status === "CONFIRMED" && startsMs > nowMs && startsMs < nowMs + 5 * 86400000 && customer.email.endsWith("@example.com")) {
        failedInjected = true;
        pushNotification({
          appointment,
          code: "appointment_booked",
          channel: "EMAIL",
          recipientType: "CUSTOMER",
          recipientAddress: customer.email,
          recipientUserId: null,
          recipientCustomerId: customer.id,
          scheduledFor: bookedScheduled,
          dedupeBase: `appointment:${appointment.id}:booked`,
          status: "FAILED",
          createdAt,
          attempts: 2,
          lastError: "SMTPTimeoutError: connection timed out after 30s",
          nextAttemptAt: new Date(nowMs - 300000).toISOString(),
        });
      } else {
        pushNotification({
          appointment,
          code: "appointment_booked",
          channel: "EMAIL",
          recipientType: "CUSTOMER",
          recipientAddress: customer.email,
          recipientUserId: null,
          recipientCustomerId: customer.id,
          scheduledFor: bookedScheduled,
          dedupeBase: `appointment:${appointment.id}:booked`,
          status: isCancelled && isPastVisit ? "CANCELLED" : "SENT",
          createdAt,
          sentAt: new Date(bookedScheduled.getTime() + 4000).toISOString(),
        });
      }
    }
    // Reminder
    const reminderAt = beforeStart(24);
    const reminderStatus: DemoNotification["status"] = isCancelled ? "CANCELLED" : reminderAt.getTime() <= nowMs ? "SENT" : "PENDING";
    if (customer?.email && appointment.status !== "CANCELLED") {
      pushNotification({
        appointment,
        code: "appointment_reminder",
        channel: "EMAIL",
        recipientType: "CUSTOMER",
        recipientAddress: customer.email,
        recipientUserId: null,
        recipientCustomerId: customer.id,
        scheduledFor: reminderAt,
        dedupeBase: `appointment:${appointment.id}:reminder:24`,
        status: reminderStatus,
        createdAt,
        sentAt: reminderStatus === "SENT" ? new Date(Math.min(reminderAt.getTime() + 3000, nowMs - 60000)).toISOString() : null,
      });
    }
    if (employeeUser) {
      const staffRead = new Date(new Date(appointment.created_at).getTime() + 3600000).toISOString();
      pushNotification({
        appointment,
        code: "staff_new_appointment",
        channel: "IN_APP",
        recipientType: "USER",
        recipientAddress: null,
        recipientUserId: employeeUser.id,
        recipientCustomerId: null,
        scheduledFor: new Date(Math.min(new Date(appointment.created_at).getTime(), nowMs - 600000)),
        dedupeBase: `appointment:${appointment.id}:booked:staff`,
        status: isCancelled ? "CANCELLED" : "SENT",
        createdAt,
        sentAt: new Date(Math.min(new Date(appointment.created_at).getTime() + 1000, nowMs - 300000)).toISOString(),
        readAt: !isCancelled && startsMs < nowMs + 2 * 86400000 && rng() < 0.65 ? staffRead : null,
      });
    }
    // Confirmation / completion / cancellation history
    if (appointment.status === "CONFIRMED" || appointment.status === "COMPLETED" || appointment.status === "NO_SHOW") {
      if (customer?.email) {
        const confirmedAt = new Date(Math.min(startsMs - 7200000, nowMs - 1800000));
        pushNotification({
          appointment,
          code: "appointment_confirmed",
          channel: "EMAIL",
          recipientType: "CUSTOMER",
          recipientAddress: customer.email,
          recipientUserId: null,
          recipientCustomerId: customer.id,
          scheduledFor: confirmedAt,
          dedupeBase: `appointment:${appointment.id}:confirmed`,
          status: "SENT",
          createdAt: confirmedAt.toISOString(),
          sentAt: new Date(confirmedAt.getTime() + 2500).toISOString(),
        });
      }
    }
    if (appointment.status === "COMPLETED" && customer?.email && isPastVisit) {
      const completedAt = new Date(startsMs + appointment.duration_minutes * 60000 + 300000);
      pushNotification({
        appointment,
        code: "appointment_completed",
        channel: "EMAIL",
        recipientType: "CUSTOMER",
        recipientAddress: customer.email,
        recipientUserId: null,
        recipientCustomerId: customer.id,
        scheduledFor: completedAt,
        dedupeBase: `appointment:${appointment.id}:completed`,
        status: "SENT",
        createdAt: completedAt.toISOString(),
        sentAt: new Date(completedAt.getTime() + 2600).toISOString(),
      });
    }
    if (appointment.status === "CANCELLED" && customer?.email) {
      const cancelledAt = new Date(appointment.cancelled_at ?? appointment.updated_at);
      pushNotification({
        appointment,
        code: "appointment_cancelled",
        channel: "EMAIL",
        recipientType: "CUSTOMER",
        recipientAddress: customer.email,
        recipientUserId: null,
        recipientCustomerId: customer.id,
        scheduledFor: cancelledAt,
        dedupeBase: `appointment:${appointment.id}:cancelled`,
        status: "SENT",
        createdAt: cancelledAt.toISOString(),
        sentAt: new Date(cancelledAt.getTime() + 2500).toISOString(),
      });
    }
  });
  notifications.sort((a, b) => b.created_at.localeCompare(a.created_at));

  const tenant: DemoState["tenant"] = {
    id: tenantId,
    name: tenantName,
    slug: DEMO_TENANT_SLUG,
    description: "Массажный кабинет и студия восстановления в центре Москвы. Четыре специалиста, лечебный массаж, СПА-программы и уход за лицом.",
    contact_email: "hello@balance-demo.ru",
    contact_phone: "+7 495 120-45-45",
    address: "Москва, ул. Большая Дмитровка, 12, стр. 2",
    timezone: DEMO_TZ,
    currency: "RUB",
    slot_step_minutes: 15,
    min_lead_minutes: 60,
    max_advance_days: 60,
    reminder_hours_before: 24,
    cancellation_cutoff_hours: 6,
    is_active: true,
    created_at: new Date(nowMs - 500 * 86400000).toISOString(),
    updated_at: nowIso,
  };

  return {
    version: 1,
    seeded_at: nowIso,
    tenant,
    users,
    memberships: [
      { id: nextId(16), user_id: adminId, role: "ADMIN", employee_id: null, customer_id: null, is_active: true },
      { id: nextId(16), user_id: employeeUserIdOne, role: "EMPLOYEE", employee_id: employees[0].id, customer_id: null, is_active: true },
      { id: nextId(16), user_id: employeeUserIdTwo, role: "EMPLOYEE", employee_id: employees[1].id, customer_id: null, is_active: true },
    ],
    tags,
    customers,
    employees,
    categories,
    services,
    schedules,
    appointments,
    events,
    payments,
    notifications,
    templates,
    interactions,
    sessionUserId: null,
  };
}

// re-export for convenience
export { toMinor };

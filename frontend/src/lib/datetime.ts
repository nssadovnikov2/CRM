let activeTimeZone = "Europe/Moscow";

export function setActiveTimeZone(timeZone: string): void {
  activeTimeZone = timeZone || "Europe/Moscow";
}

export function getActiveTimeZone(): string {
  return activeTimeZone;
}

export interface ZonedParts {
  year: number;
  month: number;
  day: number;
  hour: number;
  minute: number;
  second: number;
}

const partsFormatterCache = new Map<string, Intl.DateTimeFormat>();

function partsFormatter(timeZone: string): Intl.DateTimeFormat {
  let formatter = partsFormatterCache.get(timeZone);
  if (!formatter) {
    formatter = new Intl.DateTimeFormat("en-GB", {
      timeZone,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hourCycle: "h23",
    });
    partsFormatterCache.set(timeZone, formatter);
  }
  return formatter;
}

export function zonedParts(value: string | Date, timeZone = activeTimeZone): ZonedParts {
  const date = typeof value === "string" ? new Date(value) : value;
  const parts = partsFormatter(timeZone).formatToParts(date);
  const get = (type: Intl.DateTimeFormatPartTypes): number =>
    Number(parts.find((part) => part.type === type)?.value ?? "0");
  return {
    year: get("year"),
    month: get("month"),
    day: get("day"),
    hour: get("hour"),
    minute: get("minute"),
    second: get("second"),
  };
}

function pad(value: number): string {
  return value < 10 ? `0${value}` : String(value);
}

export function dateKeyOf(value: string | Date, timeZone = activeTimeZone): string {
  const p = zonedParts(value, timeZone);
  return `${p.year}-${pad(p.month)}-${pad(p.day)}`;
}

export function todayKey(timeZone = activeTimeZone): string {
  return dateKeyOf(new Date(), timeZone);
}

export function parseDateKey(key: string): { year: number; month: number; day: number } {
  const [year, month, day] = key.split("-").map(Number);
  return { year, month, day };
}

function keyFromUtcDate(date: Date): string {
  return `${date.getUTCFullYear()}-${pad(date.getUTCMonth() + 1)}-${pad(date.getUTCDate())}`;
}

export function addDaysKey(key: string, days: number): string {
  const { year, month, day } = parseDateKey(key);
  const date = new Date(Date.UTC(year, month - 1, day + days));
  return keyFromUtcDate(date);
}

export function diffDaysKey(from: string, to: string): number {
  const a = parseDateKey(from);
  const b = parseDateKey(to);
  const aUtc = Date.UTC(a.year, a.month - 1, a.day);
  const bUtc = Date.UTC(b.year, b.month - 1, b.day);
  return Math.round((bUtc - aUtc) / 86_400_000);
}

/** Monday-based weekday index (0 = Monday ... 6 = Sunday). */
export function weekdayIndex(key: string): number {
  const { year, month, day } = parseDateKey(key);
  const jsDay = new Date(Date.UTC(year, month - 1, day)).getUTCDay();
  return (jsDay + 6) % 7;
}

export function startOfWeekKey(key: string): string {
  return addDaysKey(key, -weekdayIndex(key));
}

export function weekKeys(key: string): string[] {
  const start = startOfWeekKey(key);
  return Array.from({ length: 7 }, (_, index) => addDaysKey(start, index));
}

export function monthMatrix(year: number, month: number): string[] {
  const firstKey = `${year}-${pad(month)}-01`;
  const start = startOfWeekKey(firstKey);
  return Array.from({ length: 42 }, (_, index) => addDaysKey(start, index));
}

export function addMonths(year: number, month: number, delta: number): { year: number; month: number } {
  const zero = year * 12 + (month - 1) + delta;
  return { year: Math.floor(zero / 12), month: ((zero % 12) + 12) % 12 + 1 };
}

function timeZoneOffsetMs(date: Date, timeZone: string): number {
  const p = zonedParts(date, timeZone);
  const asUtc = Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute, p.second);
  return asUtc - Math.floor(date.getTime() / 1000) * 1000;
}

/** Convert a local date + HH:mm in the given timezone to a UTC ISO string. */
export function zonedToUtcIso(dateKey: string, time: string, timeZone = activeTimeZone): string {
  const { year, month, day } = parseDateKey(dateKey);
  const [hour, minute] = time.split(":").map(Number);
  const targetUtc = Date.UTC(year, month - 1, day, hour, minute, 0);
  let guess = targetUtc;
  for (let i = 0; i < 3; i += 1) {
    const offset = timeZoneOffsetMs(new Date(guess), timeZone);
    guess = targetUtc - offset;
  }
  return new Date(guess).toISOString();
}

export function minutesOfDay(value: string | Date, timeZone = activeTimeZone): number {
  const p = zonedParts(value, timeZone);
  return p.hour * 60 + p.minute + p.second / 60;
}

export function timeLabelOf(value: string | Date, timeZone = activeTimeZone): string {
  const p = zonedParts(value, timeZone);
  return `${pad(p.hour)}:${pad(p.minute)}`;
}

export function formatTime(value: string | Date, timeZone = activeTimeZone): string {
  return timeLabelOf(value, timeZone);
}

export function formatDate(value: string | Date, timeZone = activeTimeZone): string {
  const p = zonedParts(value, timeZone);
  return `${pad(p.day)}.${pad(p.month)}.${p.year}`;
}

export function formatDateKey(key: string): string {
  const { year, month, day } = parseDateKey(key);
  return `${pad(day)}.${pad(month)}.${year}`;
}

export function formatDateKeyShort(key: string): string {
  const { month, day } = parseDateKey(key);
  return `${pad(day)}.${pad(month)}`;
}

export function weekdayShort(key: string): string {
  const names = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"];
  return names[weekdayIndex(key)];
}

export function weekdayShortOfDate(value: string | Date, timeZone = activeTimeZone): string {
  return weekdayShort(dateKeyOf(value, timeZone));
}

export function monthName(month: number, form: "nominative" | "genitive" = "nominative"): string {
  const nominative = [
    "Январь",
    "Февраль",
    "Март",
    "Апрель",
    "Май",
    "Июнь",
    "Июль",
    "Август",
    "Сентябрь",
    "Октябрь",
    "Ноябрь",
    "Декабрь",
  ];
  const genitive = [
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
  ];
  return (form === "nominative" ? nominative : genitive)[month - 1] ?? "";
}

export function formatDateTime(value: string | Date, timeZone = activeTimeZone): string {
  const p = zonedParts(value, timeZone);
  return `${pad(p.day)}.${pad(p.month)}.${p.year} ${pad(p.hour)}:${pad(p.minute)}`;
}

export function formatDateLong(value: string | Date, timeZone = activeTimeZone): string {
  const p = zonedParts(value, timeZone);
  return `${p.day} ${monthName(p.month, "genitive")} ${p.year}`;
}

export function relativeDayLabel(key: string, timeZone = activeTimeZone): string {
  const today = todayKey(timeZone);
  const diff = diffDaysKey(today, key);
  if (diff === 0) return "Сегодня";
  if (diff === 1) return "Завтра";
  if (diff === -1) return "Вчера";
  return `${weekdayShort(key)}, ${formatDateKeyShort(key)}`;
}

export function isoDateKey(value: string | Date, timeZone = activeTimeZone): string {
  return dateKeyOf(value, timeZone);
}

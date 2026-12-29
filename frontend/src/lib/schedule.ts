import type { ScheduleResponse } from "@/types/api";
import { weekdayIndex, zonedToUtcIso } from "./datetime";

export function minutesOfTime(value: string): number {
  const [hours, minutes] = value.split(":").map(Number);
  return hours * 60 + minutes;
}

export function timeOfMinutes(total: number): string {
  const normalized = Math.max(0, Math.min(24 * 60, total));
  const hours = Math.floor(normalized / 60);
  const minutes = normalized % 60;
  return `${String(hours).padStart(2, "0")}:${String(minutes).padStart(2, "0")}`;
}

export function durationLabel(minutes: number): string {
  if (minutes < 60) return `${minutes} мин`;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  if (rest === 0) {
    const mod10 = hours % 10;
    const mod100 = hours % 100;
    const word = mod10 === 1 && mod100 !== 11 ? "час" : mod10 >= 2 && mod10 <= 4 && (mod100 < 10 || mod100 >= 20) ? "часа" : "часов";
    return `${hours} ${word}`;
  }
  return `${hours} ч ${rest} мин`;
}

export interface DayIntervals {
  work: Array<[number, number]>;
  breaks: Array<[number, number]>;
  isDayOff: boolean;
  /** Working hours of the day in minutes (sum of WORK intervals). */
  workMinutes: number;
}

export function intervalsForDate(schedule: ScheduleResponse | undefined, dateKey: string): DayIntervals {
  const empty: DayIntervals = { work: [], breaks: [], isDayOff: false, workMinutes: 0 };
  if (!schedule) return empty;

  const timeOff = schedule.time_off.find((item) => dateKey >= item.start_date && dateKey <= item.end_date);
  if (timeOff) return { ...empty, isDayOff: true };

  const override = schedule.overrides.find((item) => item.date === dateKey);
  if (override) {
    if (override.kind === "DAY_OFF") return { ...empty, isDayOff: true };
    const work = override.intervals
      .filter((item) => item.kind === "WORK")
      .map((item) => [minutesOfTime(item.start_time), minutesOfTime(item.end_time)] as [number, number]);
    const breaks = override.intervals
      .filter((item) => item.kind === "BREAK")
      .map((item) => [minutesOfTime(item.start_time), minutesOfTime(item.end_time)] as [number, number]);
    return {
      work,
      breaks,
      isDayOff: false,
      workMinutes: work.reduce((sum, [start, end]) => sum + (end - start), 0),
    };
  }

  const weekday = weekdayIndex(dateKey);
  const rules = schedule.weekly_rules.filter((rule) => rule.weekday === weekday);
  const work = rules
    .filter((rule) => rule.kind === "WORK")
    .map((rule) => [minutesOfTime(rule.start_time), minutesOfTime(rule.end_time)] as [number, number]);
  const breaks = rules
    .filter((rule) => rule.kind === "BREAK")
    .map((rule) => [minutesOfTime(rule.start_time), minutesOfTime(rule.end_time)] as [number, number]);
  return {
    work,
    breaks,
    isDayOff: false,
    workMinutes: work.reduce((sum, [start, end]) => sum + (end - start), 0),
  };
}

/** Whether a UTC instant falls inside the employee's working intervals for its local date. */
export function isWithinWorkIntervals(schedule: ScheduleResponse | undefined, startIso: string, endIso: string, timeZone: string, dateKey: string): boolean {
  if (!schedule) return true;
  const day = intervalsForDate(schedule, dateKey);
  if (day.work.length === 0) return false;
  const dayStart = new Date(zonedToUtcIso(dateKey, "00:00", timeZone)).getTime();
  const start = new Date(startIso).getTime() - dayStart;
  const end = new Date(endIso).getTime() - dayStart;
  const startMin = start / 60000;
  const endMin = end / 60000;
  return day.work.some(([from, to]) => startMin >= from - 0.01 && endMin <= to + 0.01);
}

import type { StatisticsActivityDay, StatisticsCoverage, StatisticsMetric } from "./api/agentApi";

export function monthlyCompletions(days: { day: string; completed: number }[]) {
  const months = new Map<string, number>();
  for (const day of days) {
    const month = day.day.slice(0, 7);
    months.set(month, (months.get(month) ?? 0) + day.completed);
  }
  return [...months].sort(([a], [b]) => a.localeCompare(b)).map(([label, value]) => ({ label, value }));
}

const calendarDate = new Intl.DateTimeFormat("en-US", {
  timeZone: "America/New_York", year: "numeric", month: "2-digit", day: "2-digit",
});

export function newYorkDate(value: Date | string) {
  const parts: Record<string, string> = {};
  for (const part of calendarDate.formatToParts(typeof value === "string" ? new Date(value) : value)) parts[part.type] = part.value;
  return `${parts.year}-${parts.month}-${parts.day}`;
}

export function retainedActivity(days: StatisticsActivityDay[], earliest: string | null) {
  if (!earliest) return [];
  const first = newYorkDate(earliest);
  return days.filter((day) => day.date >= first);
}

export function visibleActivity(days: StatisticsActivityDay[], year: number, earliest: string | null) {
  return retainedActivity(days, earliest).filter((day) => day.date.startsWith(`${year}-`));
}

export type CalendarCell = { date: string; day: StatisticsActivityDay | null; status: "observed" | "unavailable" | "future" };

export function calendarYear(year: number, days: StatisticsActivityDay[], earliest: string | null, today: string): CalendarCell[] {
  const first = earliest ? newYorkDate(earliest) : null;
  const observed = new Map(days.map((day) => [day.date, day]));
  const cells: CalendarCell[] = [];
  for (let date = new Date(Date.UTC(year, 0, 1)); date.getUTCFullYear() === year; date.setUTCDate(date.getUTCDate() + 1)) {
    const key = date.toISOString().slice(0, 10);
    const day = observed.get(key) ?? null;
    cells.push({ date: key, day: day && first && key >= first && key <= today ? day : null,
      status: key > today ? "future" : day && first && key >= first ? "observed" : "unavailable" });
  }
  return cells;
}

export function activityCategory(day: StatisticsActivityDay) {
  if (day.completed_cards > 0) return "completed";
  const hasTokens = day.total_tokens != null || day.token_data_status !== "unavailable";
  if (day.cards_created > 0 && hasTokens) return "creation_and_tokens";
  if (day.cards_created > 0) return "created";
  return hasTokens ? "tokens" : "none";
}

export function displayMetric(metric: StatisticsMetric | null | undefined, format: (value: number) => string) {
  return !metric || metric.coverage === "unavailable" || metric.value == null
    ? "Unavailable" : format(metric.value);
}

export function displayToken(value: number | null, coverage: StatisticsCoverage) {
  return coverage === "unavailable" || value == null ? "Unavailable" : new Intl.NumberFormat().format(value);
}

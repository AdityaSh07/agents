import type { Clause } from "./types";

const DAY = 86_400_000;

/** "2026-12-21" as a local date. `new Date(text)` would read it as UTC. */
export function toDate(text: string): Date {
  const [year, month, day] = text.split("-").map(Number);
  return new Date(year, month - 1, day);
}

export function toText(day: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${day.getFullYear()}-${pad(day.getMonth() + 1)}-${pad(day.getDate())}`;
}

export function addDays(day: Date, count: number): Date {
  return new Date(day.getFullYear(), day.getMonth(), day.getDate() + count);
}

export function daysBetween(from: Date, to: Date): number {
  return Math.round((to.getTime() - from.getTime()) / DAY);
}

export function startOfWeek(day: Date): Date {
  return addDays(day, -((day.getDay() + 6) % 7));
}

export function isWeekend(day: Date): boolean {
  return day.getDay() === 0 || day.getDay() === 6;
}

export function showDay(text: string): string {
  const day = toDate(text);
  const year = day.getFullYear() === new Date().getFullYear() ? undefined : "numeric";
  return day
    .toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", year })
    .replace(",", "");
}

export function showPeriod(start: string, end: string): string {
  return start === end ? showDay(start) : `${showDay(start)} to ${showDay(end)}`;
}

const rupees = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" });

export function money(amount: string | number): string {
  return rupees.format(Number(amount)).replace(/\.00$/, "");
}

/** The wording of a clause, without its id and title and the line breaks of the PDF page. */
export function clauseText({ clause_id, title, text }: Clause): string {
  const body = text.replace(clause_id, "").trim();
  const rest = body.startsWith(title) ? body.slice(title.length).trim() : body;
  return rest.replace(/(.{80,})\n/g, "$1 ");
}

export function plural(count: number, word: string): string {
  return `${count} ${word}${count === 1 ? "" : "s"}`;
}

export function ago(time: string): string {
  const minutes = Math.floor((Date.now() - new Date(time).getTime()) / 60_000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  if (minutes < 24 * 60) return `${plural(Math.floor(minutes / 60), "hour")} ago`;
  const days = Math.floor(minutes / (24 * 60));
  if (days < 7) return days === 1 ? "yesterday" : `${days} days ago`;
  return new Date(time).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
}

export function initials(name: string): string {
  const parts = name.split(/\s+/).filter(Boolean);
  return (parts[0]?.[0] ?? "") + (parts.length > 1 ? parts[parts.length - 1][0] : "");
}

export function firstName(name: string): string {
  return name.split(/\s+/)[0];
}

export function totalDays(items: { days: number }[]): number {
  return items.reduce((sum, item) => sum + item.days, 0);
}

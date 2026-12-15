import type { CSSProperties } from "react";

import { addDays, initials, isWeekend, showDay, showPeriod, startOfWeek, toDate, toText } from "../format";
import type { Away, Holiday, LeaveItem } from "../types";

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const MAX_WEEKS = 6;

/** A leave type always gets the same look, and its code is printed on every day as well. */
export function typeLook(code: string): string {
  return { CL: "a", EL: "b", SL: "c" }[code] ?? "d";
}

type Props = { items: LeaveItem[]; holidays?: Holiday[]; away?: Away[] };

/** The weeks around a leave request: days off, weekends, holidays and who else is away. */
export function LeaveCalendar({ items, holidays = [], away = [] }: Props) {
  const starts = items.map((i) => i.start).sort();
  const ends = items.map((i) => i.end).sort();
  const first = startOfWeek(toDate(starts[0]));
  const last = addDays(startOfWeek(toDate(ends[ends.length - 1])), 6);
  const days: Date[] = [];
  for (let day = first; day <= last; day = addDays(day, 1)) days.push(day);
  if (days.length > MAX_WEEKS * 7) return null; // the list of periods says enough

  return (
    <div className="calendar-wrap">
      <div className="calendar" role="img" aria-label={describe(items)}>
        {WEEKDAYS.map((name) => (
          <span key={name} className="calendar-weekday">
            {name}
          </span>
        ))}
        {days.map((day, index) => {
          const text = toText(day);
          const holiday = holidays.find((h) => h.date === text);
          const item = items.find((i) => i.start <= text && text <= i.end);
          const off = item && !isWeekend(day) && !holiday;
          const others = away.filter((a) => a.start <= text && text <= a.end);
          const look = off ? `day-${typeLook(item.leave_type)}` : isWeekend(day) ? "day-weekend" : "";
          const hint = [
            showDay(text),
            off && item.leave_type,
            holiday?.name,
            others.length > 0 && !isWeekend(day) && `${others.map((o) => o.name).join(", ")} away`,
          ];
          return (
            <span
              key={text}
              className={`day ${look} ${holiday ? "day-holiday" : ""}`}
              title={hint.filter(Boolean).join(" · ")}
              style={{ "--n": index } as CSSProperties}
            >
              <b>
                {day.getDate()}
                {(index === 0 || day.getDate() === 1) && (
                  <small>{day.toLocaleDateString("en-GB", { month: "short" })}</small>
                )}
              </b>
              <span>{off ? item.leave_type : holiday ? "Holiday" : ""}</span>
              {others.length > 0 && !isWeekend(day) && (
                <i>{others.map((o) => initials(o.name)).join(" ")}</i>
              )}
            </span>
          );
        })}
      </div>
      {(away.length > 0 || holidays.length > 0) && (
        <p className="muted small">
          {[
            ...holidays.map((h) => `${h.name} on ${showDay(h.date)}`),
            ...away.map((a) => `${initials(a.name)}: ${a.name} is away ${showPeriod(a.start, a.end)}`),
          ].join(". ")}
          .
        </p>
      )}
    </div>
  );
}

function describe(items: LeaveItem[]): string {
  return items.map((i) => `${i.days} ${i.leave_type}, ${showPeriod(i.start, i.end)}`).join("; ");
}

/** The same information in words. */
export function LeaveItems({ items, names }: { items: LeaveItem[]; names?: Record<string, string> }) {
  return (
    <ul className="leave-items">
      {items.map((i) => (
        <li key={i.start + i.leave_type}>
          <span className={`swatch day-${typeLook(i.leave_type)}`} aria-hidden />
          <span>
            <b className="number">{i.days}</b> {names?.[i.leave_type] ?? i.leave_type}
          </span>
          <span className="muted">{showPeriod(i.start, i.end)}</span>
        </li>
      ))}
    </ul>
  );
}

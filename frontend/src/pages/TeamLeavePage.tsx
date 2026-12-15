import { CalendarRange, ChevronLeft, ChevronRight } from "lucide-react";
import { useState } from "react";

import { useApi } from "../api";
import { Button, Empty, Loading, PageHead, Problem, StatusBadge } from "../components/ui";
import { addDays, daysBetween, isWeekend, showDay, showPeriod, startOfWeek, toDate, toText, totalDays } from "../format";
import type { TeamLeave } from "../types";

const DAYS = 28;

/** HR's view. Nothing can be changed here. */
export function TeamLeavePage() {
  const [start, setStart] = useState(() => startOfWeek(new Date()));
  const end = addDays(start, DAYS - 1);
  const { data, error, reload } = useApi<TeamLeave[]>(`/api/hr/leave?start=${toText(start)}&end=${toText(end)}`);
  const days = Array.from({ length: DAYS }, (_, i) => addDays(start, i));
  const people = [...new Set(data?.map((r) => r.employee))].sort();
  const today = toText(new Date());

  return (
    <div className="page-body">
      <PageHead title="Who is away">
        <div className="row">
          <button type="button" className="icon-button" aria-label="4 weeks earlier" onClick={() => setStart(addDays(start, -DAYS))}>
            <ChevronLeft size={20} aria-hidden />
          </button>
          <span className="range">
            {showDay(toText(start))} to {showDay(toText(end))}
          </span>
          <button type="button" className="icon-button" aria-label="4 weeks later" onClick={() => setStart(addDays(start, DAYS))}>
            <ChevronRight size={20} aria-hidden />
          </button>
          <Button onClick={() => setStart(startOfWeek(new Date()))}>Today</Button>
        </div>
      </PageHead>
      {error && !data && <Problem onRetry={reload}>{error}</Problem>}
      {!data && !error && <Loading />}
      {data?.length === 0 && <Empty icon={CalendarRange} title="Nobody is away in these weeks" />}
      {!!data?.length && (
        <>
          <p className="legend">
            <span>
              <i className="bar-approved" /> Approved
            </span>
            <span>
              <i className="bar-pending" /> Waiting for the manager
            </span>
          </p>
          <div className="timeline-scroll" aria-hidden>
            <div className="timeline">
              <span />
              <div className="timeline-days">
                {days.map((d) => (
                  <span key={toText(d)} className={`${isWeekend(d) ? "weekend" : ""} ${toText(d) === today ? "today" : ""}`}>
                    <small>{d.toLocaleDateString("en-GB", { weekday: "narrow" })}</small>
                    {d.getDate()}
                  </span>
                ))}
              </div>
              {people.map((name) => (
                <Row key={name} name={name} days={days} rows={data.filter((r) => r.employee === name)} />
              ))}
            </div>
          </div>
          <ul className="list">
            {data.map((r) => (
              <li key={r.id}>
                <StatusBadge status={r.status} />
                <div className="list-main">
                  <h2>{r.employee}</h2>
                  <p className="muted">{showPeriod(r.start, r.end)}</p>
                </div>
                <div className="list-side">
                  <b>{r.items.map((i) => `${i.days} ${i.leave_type}`).join(" + ")}</b>
                </div>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

function Row({ name, days, rows }: { name: string; days: Date[]; rows: TeamLeave[] }) {
  return (
    <>
      <span className="timeline-name">{name}</span>
      <div className="timeline-days timeline-row">
        {/* Each cell says its column, because the bars lie over the same cells */}
        {days.map((d, i) => (
          <span key={toText(d)} className={isWeekend(d) ? "weekend" : ""} style={{ gridColumn: i + 1 }} />
        ))}
        {rows.map((r) => {
          const from = Math.max(0, daysBetween(days[0], toDate(r.start)));
          const to = Math.min(days.length - 1, daysBetween(days[0], toDate(r.end)));
          return (
            <i
              key={r.id}
              className={r.status === "APPROVED" ? "bar-approved" : "bar-pending"}
              style={{ gridColumn: `${from + 1} / ${to + 2}` }}
              title={`${name}: ${showPeriod(r.start, r.end)}, ${totalDays(r.items)} working days`}
            />
          );
        })}
      </div>
    </>
  );
}

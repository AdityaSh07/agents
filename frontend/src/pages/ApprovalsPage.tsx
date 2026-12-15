import { ArrowLeft, Check, ClipboardCheck, X } from "lucide-react";
import { useState } from "react";
import { Link, NavLink, useNavigate, useParams } from "react-router";

import { post } from "../api";
import { ClaimAmounts } from "../components/ClaimAmounts";
import { LeaveCalendar, LeaveItems } from "../components/LeaveCalendar";
import { NoteLine } from "../components/PlanCard";
import { Button, Empty, Loading, PageHead, Problem } from "../components/ui";
import { ago, firstName, initials, money, plural, showDay, showPeriod, totalDays } from "../format";
import { useLive } from "../live";
import type { Clause, InboxItem } from "../types";

const link = (item: InboxItem) => `/manager/${item.kind}/${item.id}`;

export function ApprovalsPage() {
  const { inbox } = useLive();
  const { kind, id } = useParams();
  const navigate = useNavigate();
  const [done, setDone] = useState<string>();
  const items = inbox.data;
  // On a wide screen the first one is open until another is chosen
  const chosen = items?.find((i) => i.kind === kind && i.id === Number(id));
  const open = chosen ?? (kind ? undefined : items?.[0]);

  async function decided(message: string) {
    setDone(message);
    await inbox.reload();
    navigate("/manager", { replace: true });
  }

  return (
    <div className="page-body">
      <PageHead title="Approvals" />
      {done && (
        <p className="done" role="status">
          <Check size={16} strokeWidth={3} aria-hidden /> {done}
        </p>
      )}
      {inbox.error && !items && <Problem onRetry={inbox.reload}>{inbox.error}</Problem>}
      {!items && !inbox.error && <Loading />}
      {items?.length === 0 && (
        <Empty icon={ClipboardCheck} title="Nothing is waiting for you">
          New requests from your team will show up here.
        </Empty>
      )}
      {!!items?.length && (
        <div className={`approvals ${kind ? "approvals-detail" : ""}`}>
          <nav aria-label="Waiting requests">
            {items.map((item) => (
              <NavLink
                key={link(item)}
                to={link(item)}
                className={item === open ? "open" : ""}
                onClick={() => setDone(undefined)}
              >
                <span className="avatar" aria-hidden>
                  {initials(item.employee.name)}
                </span>
                <span>
                  <b>{item.employee.name}</b>
                  <small>
                    {item.kind === "leave" ? plural(totalDays(item.items), "day") + " of leave" : item.category}
                  </small>
                </span>
                <small>{item.kind === "leave" ? ago(item.created_at) : money(item.eligible)}</small>
              </NavLink>
            ))}
          </nav>
          {open ? (
            <Request key={link(open)} item={open} onDecided={decided} />
          ) : (
            <Empty icon={ClipboardCheck} title="This request was already decided">
              <Link to="/manager">See what is still waiting</Link>
            </Empty>
          )}
        </div>
      )}
    </div>
  );
}

function Request({ item, onDecided }: { item: InboxItem; onDecided: (message: string) => Promise<void> }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState<"approve" | "reject">();
  const [problem, setProblem] = useState<string>();
  const name = firstName(item.employee.name);

  async function decide(decision: "approve" | "reject") {
    setBusy(decision);
    setProblem(undefined);
    try {
      await post(`/api/manager/requests/${item.kind}/${item.id}/${decision}`, { note });
      const what = item.kind === "leave" ? "leave" : "claim";
      await onDecided(`You ${decision === "approve" ? "approved" : "rejected"} ${name}'s ${what}. ${name} has been told.`);
    } catch (error) {
      setProblem((error as Error).message);
      setBusy(undefined);
    }
  }

  return (
    <article className="panel approval">
      <Link to="/manager" className="back">
        <ArrowLeft size={16} aria-hidden /> All requests
      </Link>
      <header>
        <h2>
          {item.kind === "leave"
            ? `${item.employee.name} asks for ${plural(totalDays(item.items), "working day")} off`
            : `${item.employee.name} claims ${money(item.claimed)}`}
        </h2>
        <p className="muted">Sent {ago(item.created_at)}</p>
      </header>

      {item.kind === "leave" ? <LeaveDetails item={item} /> : <ClaimDetails item={item} />}

      {item.checks.length > 0 && (
        <section className="checks">
          <h3>Please check these yourself</h3>
          {item.checks.map((c) => (
            <NoteLine
              key={c.clause_id}
              icon="eye"
              id={c.clause_id}
              clauses={c.text ? [{ ...c, title: c.title ?? "", text: c.text } satisfies Clause] : []}
            >
              {c.note}
            </NoteLine>
          ))}
        </section>
      )}

      <footer>
        <label>
          Note to {name} (optional)
          <textarea rows={2} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />
        </label>
        {problem && <Problem>{problem}</Problem>}
        <div className="row">
          <Button look="main" icon={Check} busy={busy === "approve"} disabled={!!busy} onClick={() => decide("approve")}>
            Approve
          </Button>
          <Button look="danger" icon={X} busy={busy === "reject"} disabled={!!busy} onClick={() => decide("reject")}>
            Reject
          </Button>
        </div>
      </footer>
    </article>
  );
}

function LeaveDetails({ item }: { item: Extract<InboxItem, { kind: "leave" }> }) {
  const names = Object.fromEntries(item.balances.map((b) => [b.leave_type, b.name]));
  return (
    <>
      {item.reason && <p className="quote">{item.reason}</p>}
      <LeaveCalendar items={item.items} holidays={item.holidays} away={item.team_away} />
      <LeaveItems items={item.items} names={names} />
      <dl className="facts">
        <div>
          <dt>Team</dt>
          <dd>
            {item.team_away.length === 0
              ? "Nobody else is away"
              : item.team_away.map((a) => `${a.name}, ${showPeriod(a.start, a.end)}`).join("; ")}
          </dd>
        </div>
        <div>
          <dt>Days left after this</dt>
          {/* Waiting days are already taken off the balance */}
          <dd>{item.balances.map((b) => `${b.available} ${b.name.toLowerCase()}`).join(", ")}</dd>
        </div>
      </dl>
    </>
  );
}

function ClaimDetails({ item }: { item: Extract<InboxItem, { kind: "claim" }> }) {
  const receipt = `/api/manager/claims/${item.id}/receipt`;
  return (
    <>
      <ClaimAmounts claimed={item.claimed} eligible={item.eligible} flagged={item.flagged} />
      <dl className="facts">
        <div>
          <dt>For</dt>
          <dd>{item.category}</dd>
        </div>
        {item.merchant && (
          <div>
            <dt>Paid to</dt>
            <dd>{item.merchant}</dd>
          </div>
        )}
        <div>
          <dt>Date</dt>
          <dd>{showDay(item.expense_date)}</dd>
        </div>
      </dl>
      {item.notes.map((n) => (
        <NoteLine key={n} icon="info">
          {n}
        </NoteLine>
      ))}
      {item.has_receipt ? (
        <a className="receipt" href={receipt} target="_blank" rel="noreferrer" title="Open the receipt">
          <img src={receipt} alt={`Receipt from ${item.merchant || item.employee.name}`} />
        </a>
      ) : (
        <p className="muted">No receipt was attached.</p>
      )}
    </>
  );
}

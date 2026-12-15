import { Check, Eye, Info, Pencil, TriangleAlert, X } from "lucide-react";
import { useState, type ReactNode } from "react";

import type { Outcome } from "../chat/store";
import { plural, showDay, showPeriod, totalDays } from "../format";
import type { Clause, Decision, PlanCard as Plan, Proposal } from "../types";
import { ClaimAmounts } from "./ClaimAmounts";
import { ClauseChip } from "./ClauseChip";
import { LeaveCalendar, LeaveItems } from "./LeaveCalendar";
import { Markdown } from "./Markdown";
import { PlanEditor } from "./PlanEditor";
import { Button } from "./ui";

type Props = {
  card: Plan;
  outcome?: Outcome;
  active: boolean; // waiting for this person's decision
  onDecide: (decision: Decision) => void;
};

const OUTCOMES: Record<Outcome, string> = {
  approved: "Approved by you",
  rejected: "Not sent",
  changed: "Changed below",
};

/** The plan, shown from the data and never from the assistant's words. */
export function PlanCard({ card, outcome, active, onDecide }: Props) {
  const [editing, setEditing] = useState(false);
  const decide = (decision: Decision["decision"]) => onDecide({ card_id: card.card_id, decision });
  const names = Object.fromEntries(card.balances.map((b) => [b.leave_type, b.name]));
  const state = active
    ? "Needs your approval"
    : outcome
      ? OUTCOMES[outcome]
      : card.can_approve
        ? "Earlier plan"
        : "Can't be sent";

  return (
    <section className={`plan ${active ? "plan-active" : ""}`} aria-label="Plan">
      <header>
        <h2>Your plan</h2>
        <span className={`badge ${active ? "badge-approved" : ""}`}>{state}</span>
      </header>

      {editing ? (
        <PlanEditor
          card={card}
          names={names}
          onCancel={() => setEditing(false)}
          onSave={(edits) => {
            setEditing(false);
            onDecide({ card_id: card.card_id, decision: "edit", edits });
          }}
        />
      ) : (
        <>
          {card.items.map((item) => (
            <PlanItem key={item.step_id} item={item} card={card} names={names} />
          ))}
          <Balances card={card} />
          {card.answers.map((a) => (
            <div key={a.question} className="plan-item">
              <h3>{a.question}</h3>
              <Markdown>{a.answer}</Markdown>
              <Chips ids={a.cited_clause_ids} clauses={card.clauses} />
            </div>
          ))}
          {card.problems.map((p) => (
            <div key={p} className="plan-item">
              <NoteLine icon="warning">{p}</NoteLine>
            </div>
          ))}
          {active && (
            <footer>
              <Button look="main" icon={Check} onClick={() => decide("approve")}>
                Approve and send
              </Button>
              <Button icon={Pencil} onClick={() => setEditing(true)}>
                Change
              </Button>
              <Button look="quiet" icon={X} onClick={() => decide("reject")}>
                Don't send
              </Button>
              <p className="muted small">Nothing is sent until you approve.</p>
            </footer>
          )}
        </>
      )}
    </section>
  );
}

function PlanItem({ item, card, names }: { item: Proposal; card: Plan; names: Record<string, string> }) {
  return (
    <div className="plan-item">
      <ItemDetails item={item} card={card} names={names} />
      {item.violations.map((n) => (
        <NoteLine key={n.message} icon="warning" id={n.clause_id} clauses={card.clauses}>
          {n.message}
        </NoteLine>
      ))}
      {item.adjustments.map((n) => (
        <NoteLine key={n.message} icon="info" id={n.clause_id} clauses={card.clauses}>
          {n.message}
        </NoteLine>
      ))}
      {item.checks.length > 0 && (
        <div className="checks">
          <h4>Your manager will be asked to check</h4>
          {item.checks.map((c) => (
            <NoteLine key={c.clause_id} icon="eye" id={c.clause_id} clauses={card.clauses}>
              {c.note}
            </NoteLine>
          ))}
        </div>
      )}
    </div>
  );
}

function ItemDetails({ item, card, names }: { item: Proposal; card: Plan; names: Record<string, string> }) {
  const d = item.details;
  if (item.action === "submit_claim") {
    const about = [d.merchant, d.expense_date && showDay(d.expense_date)].filter(Boolean).join(", ");
    return (
      <>
        <h3>Expense claim: {d.category}</h3>
        {about && <p className="muted">{about}</p>}
        {d.claimed && (
          <ClaimAmounts claimed={d.claimed} eligible={item.ok ? d.eligible : undefined} flagged={d.flagged} />
        )}
      </>
    );
  }
  const cancel = item.action === "cancel_leave";
  const items = d.items ?? [];
  const title = cancel
    ? d.request_id
      ? `Cancel leave request ${d.request_id}`
      : "Cancel leave"
    : item.ok
      ? `${plural(totalDays(items), "working day")} of leave`
      : "Leave";
  return (
    <>
      <h3>{title}</h3>
      {d.reason && <p className="muted">{d.reason}</p>}
      {items.length > 0 && item.ok ? (
        <>
          {!cancel && <LeaveCalendar items={items} holidays={card.holidays} away={card.team_away} />}
          <LeaveItems items={items} names={names} />
        </>
      ) : (
        d.start && <p>{showPeriod(d.start, d.end ?? d.start)}</p>
      )}
    </>
  );
}

/** What will be left of each leave type that this plan uses. */
function Balances({ card }: { card: Plan }) {
  const used: Record<string, number> = {};
  for (const item of card.items) {
    if (item.action !== "submit_leave" || !item.ok) continue;
    for (const i of item.details.items ?? []) used[i.leave_type] = (used[i.leave_type] ?? 0) + i.days;
  }
  const rows = card.balances.filter((b) => used[b.leave_type]);
  if (rows.length === 0) return null;
  return (
    <div className="plan-item">
      <h4>Days left after this</h4>
      <dl className="after">
        {rows.map((b) => (
          <div key={b.leave_type}>
            <dt>{b.name}</dt>
            <dd className="number">
              <span className="muted">{b.available}</span> → {b.available - used[b.leave_type]}
            </dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

const ICONS = { info: Info, warning: TriangleAlert, eye: Eye };

type NoteProps = {
  icon: keyof typeof ICONS;
  children: ReactNode;
  id?: string | null;
  clauses?: Clause[];
};

export function NoteLine({ icon, children, id, clauses = [] }: NoteProps) {
  const Icon = ICONS[icon];
  return (
    <div className={`note note-${icon}`}>
      <Icon size={16} aria-hidden />
      <div>
        {children} {id && <ClauseChip id={id} clauses={clauses} />}
      </div>
    </div>
  );
}

export function Chips({ ids, clauses }: { ids: string[]; clauses: Clause[] }) {
  if (ids.length === 0) return null;
  return (
    <div className="chips">
      {ids.map((id) => (
        <ClauseChip key={id} id={id} clauses={clauses} />
      ))}
    </div>
  );
}

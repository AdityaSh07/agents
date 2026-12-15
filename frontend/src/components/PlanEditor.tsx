import { useState, type FormEvent } from "react";

import type { Changes, Edit, PlanCard, Proposal } from "../types";
import { Button } from "./ui";

type Props = {
  card: PlanCard;
  names: Record<string, string>;
  onSave: (edits: Edit[]) => void;
  onCancel: () => void;
};

/** The values shown on the plan, as the form starts. */
function current(item: Proposal): Changes {
  const d = item.details;
  if (item.action === "submit_claim") {
    return { claimed: String(d.claimed ?? ""), expense_date: d.expense_date ?? "", merchant: d.merchant ?? "" };
  }
  return {
    leave_type: d.requested_type ?? d.leave_type ?? "",
    start: d.start ?? "",
    end: d.end ?? "",
    reason: d.reason ?? "",
  };
}

/** Plain fields, so changing a plan does not depend on the assistant understanding it. */
export function PlanEditor({ card, names, onSave, onCancel }: Props) {
  const items = card.items.filter((i) => i.action !== "cancel_leave");
  const [values, setValues] = useState(() => items.map(current));
  const [removed, setRemoved] = useState<string[]>([]);

  const set = (index: number, change: Changes) =>
    setValues((all) => all.map((v, i) => (i === index ? { ...v, ...change } : v)));

  function save(event: FormEvent) {
    event.preventDefault();
    const edits: Edit[] = [];
    items.forEach((item, index) => {
      if (removed.includes(item.step_id)) {
        edits.push({ step_id: item.step_id, remove: true });
        return;
      }
      const before = current(item);
      const after = values[index];
      const changes: Changes = {};
      for (const key of Object.keys(after) as (keyof Changes)[]) {
        if (after[key] !== before[key] && after[key] !== "") changes[key] = after[key];
      }
      // A new first day keeps the last day that is on the screen
      if (changes.start && after.end) changes.end = after.end;
      if (Object.keys(changes).length > 0) edits.push({ step_id: item.step_id, changes });
    });
    if (edits.length > 0) onSave(edits);
    else onCancel();
  }

  return (
    <form className="plan-editor" onSubmit={save}>
      {items.map((item, index) => {
        const value = values[index];
        const gone = removed.includes(item.step_id);
        const isClaim = item.action === "submit_claim";
        return (
          <fieldset key={item.step_id}>
            <legend>{isClaim ? `Expense claim: ${item.details.category}` : "Leave"}</legend>
            {!gone && isClaim && (
              <>
                <label>
                  Amount in rupees
                  <input
                    type="number"
                    min="1"
                    max="99999999"
                    step="0.01"
                    required
                    value={value.claimed}
                    onChange={(e) => set(index, { claimed: e.target.value })}
                  />
                </label>
                <label>
                  Date of the expense
                  <input
                    type="date"
                    required
                    value={value.expense_date}
                    onChange={(e) => set(index, { expense_date: e.target.value })}
                  />
                </label>
                <label className="wide">
                  Paid to
                  <input
                    maxLength={200}
                    value={value.merchant}
                    onChange={(e) => set(index, { merchant: e.target.value })}
                  />
                </label>
              </>
            )}
            {!gone && !isClaim && (
              <>
                <label>
                  First day
                  <input
                    type="date"
                    required
                    value={value.start}
                    onChange={(e) => set(index, { start: e.target.value })}
                  />
                </label>
                <label>
                  Last day
                  <input
                    type="date"
                    required
                    min={value.start}
                    value={value.end}
                    onChange={(e) => set(index, { end: e.target.value })}
                  />
                </label>
                <label>
                  Type of leave
                  <select
                    value={value.leave_type}
                    onChange={(e) => set(index, { leave_type: e.target.value })}
                  >
                    {Object.entries(names).map(([code, name]) => (
                      <option key={code} value={code}>
                        {name}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Reason
                  <input
                    maxLength={500}
                    value={value.reason}
                    onChange={(e) => set(index, { reason: e.target.value })}
                  />
                </label>
              </>
            )}
            {card.items.length > 1 && (
              <label className="remove">
                <input
                  type="checkbox"
                  checked={gone}
                  onChange={(e) =>
                    setRemoved((all) =>
                      e.target.checked ? [...all, item.step_id] : all.filter((id) => id !== item.step_id),
                    )
                  }
                />
                Leave this out
              </label>
            )}
          </fieldset>
        );
      })}
      <footer>
        <Button look="main" type="submit">
          Update plan
        </Button>
        <Button look="quiet" onClick={onCancel}>
          Keep it as it is
        </Button>
        <p className="muted small">The company rules are checked again.</p>
      </footer>
    </form>
  );
}

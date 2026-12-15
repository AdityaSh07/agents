import { ListChecks } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router";

import { useApi } from "../api";
import { BalanceTiles } from "../components/Balances";
import { Button, Empty, Loading, PageHead, Problem, StatusBadge } from "../components/ui";
import { ago, money, plural, showDay, showPeriod, totalDays } from "../format";
import type { Balance, MyRequest, Status } from "../types";

const EVERY = 15_000;
const FILTERS: [string, Status[]][] = [
  ["All", ["PENDING", "APPROVED", "REJECTED", "CANCELLED"]],
  ["Waiting", ["PENDING"]],
  ["Approved", ["APPROVED"]],
  ["Not approved", ["REJECTED", "CANCELLED"]],
];

export function RequestsPage() {
  const balances = useApi<Balance[]>("/api/balances", EVERY);
  const requests = useApi<MyRequest[]>("/api/requests", EVERY);
  const [filter, setFilter] = useState(0);
  const navigate = useNavigate();
  const names = Object.fromEntries((balances.data ?? []).map((b) => [b.leave_type, b.name]));
  const shown = requests.data?.filter((r) => FILTERS[filter][1].includes(r.status));

  return (
    <div className="page-body">
      <PageHead title="My requests">
        <Button look="main" onClick={() => navigate("/chat")}>
          Ask for something
        </Button>
      </PageHead>

      {balances.error && !balances.data && <Problem onRetry={balances.reload}>{balances.error}</Problem>}
      {balances.data && <BalanceTiles balances={balances.data} />}

      {requests.error && !requests.data && <Problem onRetry={requests.reload}>{requests.error}</Problem>}
      {!requests.data && !requests.error && <Loading />}
      {requests.data && (
        <>
          <div className="filters" role="group" aria-label="Show">
            {FILTERS.map(([label, statuses], i) => {
              const count = requests.data!.filter((r) => statuses.includes(r.status)).length;
              return (
                <button key={label} type="button" aria-pressed={i === filter} onClick={() => setFilter(i)}>
                  {label} <span className="number">{count}</span>
                </button>
              );
            })}
          </div>
          {shown!.length === 0 ? (
            <Empty icon={ListChecks} title={filter === 0 ? "No requests yet" : "Nothing here"}>
              {filter === 0 && "Leave and claims you send will show up here."}
            </Empty>
          ) : (
            <ul className="list">
              {shown!.map((r) => (
                <li key={`${r.kind}-${r.id}`} className="request">
                  <StatusBadge status={r.status} />
                  <div className="list-main">
                    <h2>{r.kind === "leave" ? describeLeave(r.items, names) : `Claim: ${r.category}`}</h2>
                    <p className="muted">
                      {r.kind === "leave"
                        ? [showPeriod(r.start, r.end), r.reason].filter(Boolean).join(" · ")
                        : [showDay(r.expense_date), r.merchant].filter(Boolean).join(" · ")}
                    </p>
                    {r.decision_note && <p className="quote">{r.decision_note}</p>}
                  </div>
                  <div className="list-side">
                    {r.kind === "claim" ? (
                      <b>{money(r.eligible)}</b>
                    ) : (
                      <b>{plural(totalDays(r.items), "day")}</b>
                    )}
                    <span className="muted small">
                      {r.kind === "claim" && Number(r.flagged) > 0
                        ? `${money(r.claimed)} claimed`
                        : ago(r.created_at)}
                    </span>
                    {r.kind === "leave" && r.status === "PENDING" && (
                      <Button
                        look="quiet"
                        onClick={() =>
                          navigate("/chat", { state: { draft: `Cancel my leave request ${r.id}` } })
                        }
                      >
                        Cancel
                      </Button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </div>
  );
}

function describeLeave(items: { leave_type: string; days: number }[], names: Record<string, string>) {
  return items.map((i) => `${i.days} ${names[i.leave_type] ?? i.leave_type}`).join(" + ");
}

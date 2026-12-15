import type { Balance } from "../types";

/** One tick for each day of the year's leave: free, waiting for approval, or used. */
export function BalanceTiles({ balances }: { balances: Balance[] }) {
  return (
    <div className="tiles">
      {balances.map((b) => {
        const total = Math.max(b.quota, b.available + b.pending);
        const used = total - b.available - b.pending;
        return (
          <section key={b.leave_type} className="tile">
            <h3>{b.name}</h3>
            <p className="tile-number">
              <b className="number">{b.available}</b>
              <span className="muted">of {b.quota} days left</span>
            </p>
            <div className="ticks" aria-hidden>
              {Array.from({ length: total }, (_, i) => (
                <i
                  key={i}
                  className={i < b.available ? "tick-free" : i < b.available + b.pending ? "tick-waiting" : ""}
                />
              ))}
            </div>
            <p className="muted small">
              {used} used, {b.pending} waiting for approval
            </p>
          </section>
        );
      })}
    </div>
  );
}

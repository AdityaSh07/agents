import { money } from "../format";

type Props = { claimed: string | number; eligible?: string; flagged?: string };

/** How much of a claim is payable and how much is over the policy limit. */
export function ClaimAmounts({ claimed, eligible, flagged }: Props) {
  if (eligible === undefined) return <p className="amount">{money(claimed)}</p>;
  const over = Number(flagged);
  const share = (Number(eligible) / Number(claimed)) * 100;
  return (
    <div className="amounts">
      <p>
        <b className="amount">{money(eligible)}</b>
        <span className="muted">
          payable{over > 0 && ` of ${money(claimed)} claimed`}
        </span>
      </p>
      {over > 0 && (
        <div className="split" aria-hidden>
          <i style={{ width: `${share}%` }} />
          <i className="split-over" />
        </div>
      )}
    </div>
  );
}

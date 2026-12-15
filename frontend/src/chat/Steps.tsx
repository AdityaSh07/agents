import { Check, ChevronDown, X } from "lucide-react";

import { Spinner } from "../components/ui";
import { plural } from "../format";
import type { Step } from "./store";

type Props = { steps: Step[]; running: boolean; seconds?: number };

/** What the assistant is doing. Open while it works, one line afterwards. */
export function Steps({ steps, running, seconds }: Props) {
  if (steps.length === 0) return running ? <p className="steps-line"><Spinner /> Starting</p> : null;
  const list = (
    <ol className="steps">
      {steps.map((step, i) => (
        <li key={i} className={step.done ? (step.ok ? "step-ok" : "step-failed") : running ? "" : "step-failed"}>
          {step.done && step.ok ? (
            <Check size={14} strokeWidth={3} aria-hidden />
          ) : running && !step.done ? (
            <Spinner />
          ) : (
            <X size={14} strokeWidth={3} aria-hidden />
          )}
          {step.label}
        </li>
      ))}
    </ol>
  );
  if (running) return <div role="status">{list}</div>;
  return (
    <details className="steps-done">
      <summary>
        {plural(steps.length, "step")}
        {seconds !== undefined && `, ${seconds.toFixed(1)} seconds`}
        <ChevronDown size={14} aria-hidden />
      </summary>
      {list}
    </details>
  );
}

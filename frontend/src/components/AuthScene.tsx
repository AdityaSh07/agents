import { ArrowUp, Check, Paperclip } from "lucide-react";
import type { CSSProperties } from "react";

// The example from the handbook: at most 3 casual days in a row, and 2,500 rupees for a cab
const DAYS = [
  ["Mon", "CL"],
  ["Tue", "CL"],
  ["Wed", "CL"],
  ["Thu", "EL"],
  ["Fri", "EL"],
];
const delay = (step: number) => ({ "--d": `${step * 110}ms` }) as CSSProperties;

/** The picture beside the login form: one message turning into a plan. */
export function AuthScene() {
  return (
    <aside className="scene">
      <p className="scene-title">
        Ask in plain words.
        <br />
        Get a plan that follows the handbook.
      </p>
      <div className="scene-stack" aria-hidden>
        <div className="scene-plan">
          <div className="scene-row rise" style={delay(5)}>
            <b>5 days off</b>
            <span className="chip">LEAVE-4.1</span>
          </div>
          <div className="scene-days">
            {DAYS.map(([day, type], i) => (
              <span
                key={day}
                className={`pop ${type === "CL" ? "day-a" : "day-b"}`}
                style={delay(6 + i)}
              >
                <small>{day}</small>
                {type}
              </span>
            ))}
          </div>
          <div className="scene-row rise" style={delay(12)}>
            <b>Cab, ₹3,200</b>
            <span className="chip">EXP-3.2</span>
          </div>
          <div className="split grow" style={delay(13)}>
            <i style={{ width: "78.1%" }} />
            <i className="split-over" />
          </div>
          <div className="scene-row rise" style={delay(15)}>
            <span>₹2,500 payable</span>
            <span className="scene-approve">
              <Check size={15} strokeWidth={3} /> Approve
            </span>
          </div>
        </div>
        <div className="scene-message">
          <p>I need next week off for a wedding, and please claim my ₹3,200 cab.</p>
          <div className="scene-row">
            <span className="scene-file">
              <Paperclip size={14} /> cab-receipt.jpg
            </span>
            <span className="scene-send">
              <ArrowUp size={18} strokeWidth={2.6} />
            </span>
          </div>
        </div>
      </div>
    </aside>
  );
}

import { Link } from "react-router";

/** At the top of every page, so nobody takes this for a real company. */
export function DemoStrip() {
  return (
    <p className="demo-strip" role="note">
      <b>This is a demo, not a real company.</b> Please don't enter real personal details.{" "}
      <Link to="/about">About this demo</Link>
    </p>
  );
}

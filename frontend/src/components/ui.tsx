import type { LucideIcon } from "lucide-react";
import { Check, CircleAlert, RotateCw } from "lucide-react";
import type { ButtonHTMLAttributes, ReactNode } from "react";

import type { Status } from "../types";

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  look?: "main" | "plain" | "danger" | "quiet";
  icon?: LucideIcon;
  busy?: boolean;
};

export function Button({ look = "plain", icon: Icon, busy, children, ...rest }: ButtonProps) {
  return (
    <button type="button" {...rest} className={`button button-${look}`} disabled={rest.disabled || busy}>
      {busy ? <Spinner /> : Icon && <Icon size={17} aria-hidden />}
      {children}
    </button>
  );
}

export function Spinner() {
  return <span className="spinner" aria-hidden />;
}

export function Logo() {
  return (
    <span className="logo">
      <span className="logo-mark">
        <Check size={18} strokeWidth={3.4} aria-hidden />
      </span>
      PolicyPilot
    </span>
  );
}

const STATUS_WORDS: Record<Status, string> = {
  PENDING: "Waiting",
  APPROVED: "Approved",
  REJECTED: "Rejected",
  CANCELLED: "Cancelled",
};

export function StatusBadge({ status }: { status: Status }) {
  return <span className={`badge badge-${status.toLowerCase()}`}>{STATUS_WORDS[status]}</span>;
}

export function PageHead({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <header className="page-head">
      <h1>{title}</h1>
      {children}
    </header>
  );
}

export function Empty({ icon: Icon, title, children }: { icon: LucideIcon; title: string; children?: ReactNode }) {
  return (
    <div className="empty">
      <Icon size={26} aria-hidden />
      <h2>{title}</h2>
      {children && <div>{children}</div>}
    </div>
  );
}

export function Problem({ children, onRetry }: { children: ReactNode; onRetry?: () => void }) {
  return (
    <div className="problem" role="alert">
      <CircleAlert size={18} aria-hidden />
      <span>{children}</span>
      {onRetry && (
        <Button look="quiet" icon={RotateCw} onClick={onRetry}>
          Try again
        </Button>
      )}
    </div>
  );
}

export function Loading({ rows = 3 }: { rows?: number }) {
  return (
    <div className="loading" role="status" aria-label="Loading">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} />
      ))}
    </div>
  );
}

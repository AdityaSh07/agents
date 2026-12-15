// What the API sends. See backend/app/api and the event list in notes.md.

export type Role = "employee" | "manager" | "hr";
export type User = { id: number; name: string; email: string; role: Role };

export type LeaveItem = { leave_type: string; start: string; end: string; days: number };
export type Balance = {
  leave_type: string;
  name: string;
  available: number;
  pending: number;
  quota: number;
};
export type Away = { name: string; start: string; end: string };
export type Holiday = { date: string; name: string };

export type Clause = { clause_id: string; title: string; doc?: string; page?: number; text: string };
export type Note = { message: string; clause_id: string | null };
export type Check = { clause_id: string; note: string; title?: string; text?: string };

export type Action = "submit_leave" | "cancel_leave" | "submit_claim";

export type Proposal = {
  step_id: string;
  action: Action;
  title: string;
  ok: boolean;
  details: {
    items?: LeaveItem[];
    start?: string;
    end?: string;
    total_days?: number;
    requested_type?: string;
    leave_type?: string;
    reason?: string;
    request_id?: number;
    category?: string;
    merchant?: string;
    expense_date?: string;
    claimed?: string | number;
    eligible?: string;
    flagged?: string;
    units?: number;
    upload_id?: string | null;
  };
  adjustments: Note[];
  violations: Note[];
  checks: Check[];
};

export type PolicyAnswer = { question: string; answer: string; cited_clause_ids: string[]; verified: boolean };

export type PlanCard = {
  card_id: string;
  can_approve: boolean;
  items: Proposal[];
  balances: Balance[];
  team_away: Away[];
  holidays: Holiday[];
  answers: PolicyAnswer[];
  problems: string[];
  clauses: Clause[];
};

export type Changes = {
  leave_type?: string;
  start?: string;
  end?: string;
  reason?: string;
  claimed?: string;
  expense_date?: string;
  merchant?: string;
};
export type Edit = { step_id: string; remove?: boolean; changes?: Changes };
export type Decision = { card_id: string; decision: "approve" | "reject" | "edit"; edits?: Edit[] };

export type ChatEvent =
  | { type: "conversation"; id: string }
  | { type: "step_started"; step: string; label: string }
  | { type: "step_finished"; step: string; ok: boolean; ms: number; data?: unknown; message?: string }
  | { type: "token"; text: string }
  | { type: "citations"; clauses: Clause[]; verified: boolean }
  | { type: "plan_card"; card: PlanCard }
  | { type: "awaiting_approval"; card_id: string }
  | { type: "action_result"; outcomes: { ok: boolean; message: string }[] }
  | { type: "stopped" }
  | { type: "error"; message: string }
  | { type: "done" };

export type Conversation = { id: string; title: string; created_at: string };
export type ConversationDetail = {
  id: string;
  running: boolean;
  messages: {
    role: "user" | "assistant";
    text: string;
    citations: Clause[];
    plan_card: PlanCard | null;
  }[];
  plan_card: PlanCard | null;
};

export type Status = "PENDING" | "APPROVED" | "REJECTED" | "CANCELLED";

type RequestBase = { id: number; status: Status; decision_note: string | null; created_at: string };
export type MyRequest =
  | (RequestBase & { kind: "leave"; items: LeaveItem[]; start: string; end: string; reason: string })
  | (RequestBase & {
      kind: "claim";
      category: string;
      merchant: string;
      expense_date: string;
      claimed: string;
      eligible: string;
      flagged: string;
    });

type InboxBase = {
  id: number;
  created_at: string;
  employee: { id: number; name: string };
  checks: Check[];
};
export type InboxItem =
  | (InboxBase & {
      kind: "leave";
      start: string;
      end: string;
      items: LeaveItem[];
      reason: string;
      team_away: Away[];
      holidays: Holiday[];
      balances: Balance[];
    })
  | (InboxBase & {
      kind: "claim";
      category: string;
      merchant: string;
      expense_date: string;
      units: number;
      claimed: string;
      eligible: string;
      flagged: string;
      notes: string[];
      has_receipt: boolean;
    });

export type Notification = {
  id: number;
  title: string;
  body: string;
  read_at: string | null;
  created_at: string;
};
export type NotificationList = { unread: number; items: Notification[] };

export type TeamLeave = {
  id: number;
  employee: string;
  status: Status;
  start: string;
  end: string;
  items: LeaveItem[];
};

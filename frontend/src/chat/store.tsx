import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { useLocation, useNavigate } from "react-router";

import { get, post, stream, useApi } from "../api";
import { useLive } from "../live";
import type { ChatEvent, Clause, Conversation, ConversationDetail, Decision, PlanCard } from "../types";

export type Step = { name: string; label: string; done: boolean; ok: boolean; data?: unknown };
export type Outgoing = { text: string; uploadIds: string[]; images: string[] };
export type Outcome = "approved" | "rejected" | "changed";

export type UserTurn = { role: "user"; text: string; images: string[] };
export type AssistantTurn = {
  role: "assistant";
  text: string;
  steps: Step[];
  citations: Clause[];
  verified: boolean;
  card?: PlanCard;
  outcome?: Outcome;
  sent?: boolean; // something was submitted in this turn
  error?: string;
  retry?: Outgoing;
  startedAt?: number;
  seconds?: number;
};
export type Turn = UserTurn | AssistantTurn;

export type Chat = {
  turns: Turn[];
  running: boolean;
  submitting: boolean; // an approved plan, which cannot be stopped
  waiting: string | null; // id of the plan that needs a decision
  loadError?: string;
};

export const NEW = "new"; // the key of a chat that has no id yet
const EMPTY: Chat = { turns: [], running: false, submitting: false, waiting: null };
const CHECK_AGAIN = 1500;

type ChatStore = {
  chats: Record<string, Chat>;
  recent: Conversation[];
  load: (id: string) => Promise<void>;
  send: (key: string, message: Outgoing, again?: boolean) => Promise<void>;
  clearNew: () => void;
  decide: (id: string, decision: Decision) => Promise<void>;
  stop: (id: string) => Promise<void>;
};

const ChatContext = createContext<ChatStore>(null!);
export const useChats = () => useContext(ChatContext);

function reply(): AssistantTurn {
  return { role: "assistant", text: "", steps: [], citations: [], verified: true, startedAt: Date.now() };
}

/** What one event changes in the reply being written. */
function apply(turn: AssistantTurn, event: ChatEvent): AssistantTurn {
  switch (event.type) {
    case "step_started":
      return {
        ...turn,
        steps: [...turn.steps, { name: event.step, label: event.label, done: false, ok: true }],
      };
    case "step_finished": {
      const index = turn.steps.findIndex((s) => s.name === event.step && !s.done);
      const steps = turn.steps.map((s, i) =>
        i === index ? { ...s, done: true, ok: event.ok, data: event.data } : s,
      );
      return { ...turn, steps };
    }
    case "token":
      return { ...turn, text: turn.text + event.text };
    case "citations":
      return { ...turn, citations: event.clauses, verified: event.verified };
    case "plan_card":
      return { ...turn, card: event.card };
    case "action_result":
      return { ...turn, sent: event.outcomes.some((o) => o.ok) };
    case "error":
      return { ...turn, error: event.message };
    case "stopped":
      return { ...turn, text: `${turn.text}\n\nThis reply was stopped.`.trim() };
    default:
      return turn;
  }
}

function fromHistory(detail: ConversationDetail): Chat {
  const turns = detail.messages.map((m): Turn =>
    m.role === "user"
      ? { role: "user", text: m.text, images: [] }
      : {
          role: "assistant",
          text: m.text,
          steps: [],
          citations: m.citations,
          verified: true,
          card: m.plan_card ?? undefined,
        },
  );
  return {
    turns,
    running: detail.running,
    submitting: detail.running,
    waiting: detail.running ? null : (detail.plan_card?.card_id ?? null),
  };
}

export function ChatProvider({ children }: { children: ReactNode }) {
  const [chats, setChats] = useState<Record<string, Chat>>({});
  const { data: recent, reload: reloadRecent } = useApi<Conversation[]>("/api/conversations");
  const { notifications } = useLive();
  const navigate = useNavigate();
  const path = useRef("");
  path.current = useLocation().pathname;
  const streams = useRef(new Set<AbortController>());

  // Logging out closes every open reply
  useEffect(() => {
    const open = streams.current;
    return () => open.forEach((s) => s.abort());
  }, []);

  const update = useCallback((key: string, change: (chat: Chat) => Chat) => {
    setChats((all) => ({ ...all, [key]: change(all[key] ?? EMPTY) }));
  }, []);

  const load = useCallback(
    async (id: string) => {
      try {
        const detail = await get<ConversationDetail>(`/api/conversations/${encodeURIComponent(id)}`);
        update(id, () => fromHistory(detail));
        // Still submitting in the background, for example after a page reload
        if (detail.running) setTimeout(() => void load(id), CHECK_AGAIN);
      } catch (error) {
        update(id, (chat) => ({ ...chat, loadError: (error as Error).message }));
      }
    },
    [update],
  );

  /** Run one request and write its events into the last turn. Returns what went wrong, if anything. */
  async function run(
    key: string,
    url: string,
    body: unknown,
    retry?: Outgoing,
  ): Promise<string | undefined> {
    let id = key;
    let problem: string | undefined;
    const controller = new AbortController();
    streams.current.add(controller);
    const change = (edit: (turn: AssistantTurn) => AssistantTurn) =>
      update(id, (chat) => ({
        ...chat,
        turns: chat.turns.map((t, i) =>
          i === chat.turns.length - 1 && t.role === "assistant" ? edit(t) : t,
        ),
      }));
    const onEvent = (event: ChatEvent) => {
      if (event.type === "conversation" && id === NEW) {
        id = event.id;
        setChats(({ [NEW]: chat, ...others }) => ({ ...others, [id]: chat }));
        if (path.current === "/chat") navigate(`/chat/${id}`, { replace: true });
        void reloadRecent();
      } else if (event.type === "awaiting_approval") {
        update(id, (chat) => ({ ...chat, waiting: event.card_id }));
      } else {
        if (event.type === "error") problem = event.message;
        change((turn) => apply(turn, event));
      }
    };
    try {
      await stream(url, body, controller.signal, onEvent);
    } catch (error) {
      if (controller.signal.aborted) return undefined;
      problem = (error as Error).message;
    } finally {
      streams.current.delete(controller);
    }
    change((turn) => ({
      ...turn,
      error: problem,
      retry: problem ? retry : undefined,
      seconds: (Date.now() - (turn.startedAt ?? Date.now())) / 1000,
    }));
    update(id, (chat) => ({ ...chat, running: false, submitting: false }));
    return problem;
  }

  async function send(key: string, message: Outgoing, again = false) {
    update(key, (chat) => ({
      ...chat,
      running: true,
      waiting: null, // a new message replaces a plan that was waiting
      turns: [
        ...(again ? chat.turns.slice(0, -2) : chat.turns),
        { role: "user", text: message.text, images: message.images },
        reply(),
      ],
    }));
    await run(
      key,
      "/api/chat",
      {
        message: message.text,
        upload_ids: message.uploadIds,
        conversation_id: key === NEW ? null : key,
      },
      message,
    );
  }

  async function decide(id: string, decision: Decision) {
    const outcome = ({ approve: "approved", reject: "rejected", edit: "changed" } as const)[
      decision.decision
    ];
    update(id, (chat) => ({
      ...chat,
      running: true,
      submitting: decision.decision === "approve",
      waiting: null,
      turns: [
        ...chat.turns.map((t) =>
          t.role === "assistant" && t.card?.card_id === decision.card_id ? { ...t, outcome } : t,
        ),
        reply(),
      ],
    }));
    const url = `/api/chat/${encodeURIComponent(id)}/decision`;
    const problem = await run(id, url, decision);
    void notifications.reload();
    if (!problem) return;
    // It may have been decided in another tab, or the connection dropped while it was being
    // submitted. Show what the server knows, which also offers the plan again if it is needed.
    await load(id);
    update(id, (chat) => ({ ...chat, turns: [...chat.turns, { ...reply(), error: problem }] }));
  }

  function clearNew() {
    setChats((all) => {
      const { [NEW]: chat, ...others } = all;
      return chat && !chat.running ? others : all;
    });
  }

  async function stop(id: string) {
    await post(`/api/chat/${encodeURIComponent(id)}/stop`).catch(() => undefined);
  }

  return (
    <ChatContext value={{ chats, recent: recent ?? [], load, send, clearNew, decide, stop }}>
      {children}
    </ChatContext>
  );
}

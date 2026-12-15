import { ArrowUpRight } from "lucide-react";
import { useEffect, useRef, type ReactNode } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router";

import { useApi } from "../api";
import { useAuth } from "../auth";
import { Composer } from "../chat/Composer";
import { Steps } from "../chat/Steps";
import { NEW, useChats, type AssistantTurn, type Chat } from "../chat/store";
import { Markdown } from "../components/Markdown";
import { Chips, PlanCard } from "../components/PlanCard";
import { Loading, Problem } from "../components/ui";
import { firstName } from "../format";
import type { Balance } from "../types";

const SAMPLES = [
  ["Plan leave", "I need next week off for a family wedding"],
  ["Claim an expense", "I paid ₹450 for a cab yesterday, please claim it"],
  ["Do both at once", "I want Monday off next week, and claim ₹300 for a cab yesterday"],
  ["Check my leave", "How many leave days do I have left, and who is away next week?"],
  ["Ask about a policy", "How many casual leave days can I take in a row?"],
];

export function ChatPage() {
  const { id } = useParams();
  const key = id ?? NEW;
  const { chats, load, send, decide, stop } = useChats();
  const chat = chats[key];
  const draft = useLocation().state?.draft as string | undefined;

  useEffect(() => {
    if (id && !chats[id]) void load(id);
    // Only when another chat is opened, not each time one changes
  }, [id]);

  const composer = (
    <Composer
      key={key === NEW ? NEW : "chat"}
      draft={draft}
      running={chat?.running ?? false}
      canStop={key !== NEW && !chat?.submitting}
      onSend={(message) => void send(key, message)}
      onStop={() => void stop(key)}
    />
  );

  if (chat?.loadError) {
    return (
      <div className="page-body">
        <Problem>{chat.loadError}</Problem>
      </div>
    );
  }
  if (id && !chat) {
    return (
      <div className="page-body">
        <Loading />
      </div>
    );
  }
  if (!chat || chat.turns.length === 0) {
    return <Welcome composer={composer} onPick={(text) => void send(key, { text, uploadIds: [], images: [] })} />;
  }
  return (
    <div className="chat">
      <Turns
        key={key}
        chat={chat}
        onRetry={(turn) => turn.retry && void send(key, turn.retry, true)}
        onDecide={(decision) => void decide(key, decision)}
      />
      <div className="chat-bottom">{composer}</div>
    </div>
  );
}

function Welcome({ composer, onPick }: { composer: ReactNode; onPick: (text: string) => void }) {
  const { user } = useAuth();
  const { data: balances } = useApi<Balance[]>("/api/balances");
  return (
    <div className="welcome">
      <h1>Hi {firstName(user!.name)}, what do you need?</h1>
      {!!balances?.length && (
        <Link className="welcome-balance" to="/requests">
          You have {balances.map((b) => `${b.available} ${b.name.toLowerCase()}`).join(", ")} days left
          <ArrowUpRight size={15} aria-hidden />
        </Link>
      )}
      {composer}
      <ul className="samples">
        {SAMPLES.map(([title, text]) => (
          <li key={title}>
            <button type="button" onClick={() => onPick(text)}>
              <b>{title}</b>
              <span>{text}</span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

type TurnsProps = {
  chat: Chat;
  onRetry: (turn: AssistantTurn) => void;
  onDecide: (decision: Parameters<ReturnType<typeof useChats>["decide"]>[1]) => void;
};

function Turns({ chat, onRetry, onDecide }: TurnsProps) {
  const box = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const lastTop = useRef(0);
  const count = useRef(0);

  // Follow the reply, unless the reader has scrolled up. A new message always comes into view.
  useEffect(() => {
    if (chat.turns.length > count.current) follow.current = true;
    count.current = chat.turns.length;
    if (follow.current && box.current) box.current.scrollTop = box.current.scrollHeight;
  }, [chat]);

  return (
    <div
      ref={box}
      className="turns"
      onScroll={({ currentTarget: el }) => {
        // Only moving up means the reader left the end. The reply growing looks the same otherwise.
        if (el.scrollHeight - el.scrollTop - el.clientHeight < 80) follow.current = true;
        else if (el.scrollTop < lastTop.current) follow.current = false;
        lastTop.current = el.scrollTop;
      }}
    >
      <div className="turns-inner">
        {chat.turns.map((turn, i) =>
          turn.role === "user" ? (
            <div key={i} className="turn-user">
              {turn.images.map((url) => (
                <img key={url} src={url} alt="Attached receipt" />
              ))}
              <p>{turn.text}</p>
            </div>
          ) : (
            <Reply
              key={i}
              turn={turn}
              running={chat.running && i === chat.turns.length - 1}
              active={!chat.running && !!turn.card && turn.card.card_id === chat.waiting}
              onRetry={() => onRetry(turn)}
              onDecide={onDecide}
            />
          ),
        )}
      </div>
    </div>
  );
}

type ReplyProps = {
  turn: AssistantTurn;
  running: boolean;
  active: boolean;
  onRetry: () => void;
  onDecide: TurnsProps["onDecide"];
};

function Reply({ turn, running, active, onRetry, onDecide }: ReplyProps) {
  const navigate = useNavigate();
  return (
    <div className="turn-reply">
      <Steps steps={turn.steps} running={running} seconds={turn.seconds} />
      {/* A plan is shown from its data, so its text version is not needed */}
      {turn.text && !turn.card && <Markdown>{turn.text}</Markdown>}
      {turn.card && (
        <PlanCard card={turn.card} outcome={turn.outcome} active={active} onDecide={onDecide} />
      )}
      {!turn.card && <Chips ids={turn.citations.map((c) => c.clause_id)} clauses={turn.citations} />}
      {turn.sent && (
        <button type="button" className="text-link" onClick={() => navigate("/requests")}>
          See it in My requests <ArrowUpRight size={15} aria-hidden />
        </button>
      )}
      {turn.error && <Problem onRetry={turn.retry && !running ? onRetry : undefined}>{turn.error}</Problem>}
    </div>
  );
}

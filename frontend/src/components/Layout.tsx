import {
  Bell,
  CalendarRange,
  ClipboardCheck,
  ListChecks,
  LogOut,
  Menu,
  MessageSquarePlus,
  X,
  type LucideIcon,
} from "lucide-react";
import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router";

import { useAuth } from "../auth";
import { useChats } from "../chat/store";
import { initials } from "../format";
import { useLive } from "../live";
import type { Role } from "../types";
import { Logo } from "./ui";

type Item = { to: string; label: string; icon: LucideIcon; count?: number; onClick?: () => void };

const ROLES: Record<Role, string> = { employee: "Employee", manager: "Manager", hr: "HR" };

export function Layout() {
  const { user, logout } = useAuth();
  const { notifications, inbox } = useLive();
  const { recent, chats, clearNew } = useChats();
  const [open, setOpen] = useState(false); // the menu on small screens
  const { pathname } = useLocation();

  useEffect(() => setOpen(false), [pathname]);

  const items: Item[] = [
    { to: "/chat", label: "New chat", icon: MessageSquarePlus, onClick: clearNew },
    { to: "/requests", label: "My requests", icon: ListChecks },
    { to: "/inbox", label: "Notifications", icon: Bell, count: notifications.data?.unread },
  ];
  if (user!.role === "manager") {
    items.unshift({ to: "/manager", label: "Approvals", icon: ClipboardCheck, count: inbox.data?.length });
  }
  if (user!.role === "hr") {
    items.unshift({ to: "/hr", label: "Who is away", icon: CalendarRange });
  }
  const waiting = items.some((i) => i.count);

  return (
    <div className="shell">
      <header className="topbar">
        <Logo />
        <button
          type="button"
          className="icon-button"
          aria-label={open ? "Close menu" : "Open menu"}
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        >
          {open ? <X size={22} aria-hidden /> : <Menu size={22} aria-hidden />}
          {!open && waiting && <span className="dot" />}
        </button>
      </header>

      <aside className={`sidebar ${open ? "sidebar-open" : ""}`}>
        <Logo />
        <nav aria-label="Main">
          {items.map(({ to, label, icon: Icon, count, onClick }) => (
            <NavLink key={to} to={to} end={to === "/chat"} onClick={onClick}>
              <Icon size={19} aria-hidden />
              {label}
              {!!count && <span className="count">{count}</span>}
            </NavLink>
          ))}
        </nav>
        {recent.length > 0 && (
          <nav className="recent" aria-label="Recent chats">
            <h2>Recent chats</h2>
            <div>
              {recent.map((c) => (
                <NavLink key={c.id} to={`/chat/${c.id}`} title={c.title}>
                  <span>{c.title}</span>
                  {chats[c.id]?.running && <span className="dot dot-live" aria-label="Replying" />}
                  {chats[c.id]?.waiting && <span className="dot" aria-label="Needs your approval" />}
                </NavLink>
              ))}
            </div>
          </nav>
        )}
        <div className="account">
          <span className="avatar" aria-hidden>
            {initials(user!.name)}
          </span>
          <span>
            <b>{user!.name}</b>
            <small>{ROLES[user!.role]}</small>
          </span>
          <button type="button" className="icon-button" aria-label="Log out" title="Log out" onClick={logout}>
            <LogOut size={18} aria-hidden />
          </button>
        </div>
      </aside>
      {open && <div className="backdrop" onClick={() => setOpen(false)} />}

      <main className="page">
        <Outlet />
      </main>
    </div>
  );
}

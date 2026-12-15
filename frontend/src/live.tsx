import { createContext, useContext, type ReactNode } from "react";

import { useApi } from "./api";
import { useAuth } from "./auth";
import type { InboxItem, NotificationList } from "./types";

const EVERY = 15_000;

type Live = {
  notifications: ReturnType<typeof useApi<NotificationList>>;
  inbox: ReturnType<typeof useApi<InboxItem[]>>;
};

const LiveContext = createContext<Live>(null!);
/** Notifications and, for managers, waiting requests. Shared by the menu and the pages. */
export const useLive = () => useContext(LiveContext);

export function LiveProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  const notifications = useApi<NotificationList>("/api/notifications", EVERY);
  const inbox = useApi<InboxItem[]>(user?.role === "manager" ? "/api/manager/inbox" : null, EVERY);
  return <LiveContext value={{ notifications, inbox }}>{children}</LiveContext>;
}

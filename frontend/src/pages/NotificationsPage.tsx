import { Bell, CheckCheck } from "lucide-react";

import { Link } from "react-router";

import { post } from "../api";
import { HOME, useAuth } from "../auth";
import { Button, Empty, Loading, PageHead, Problem } from "../components/ui";
import { ago } from "../format";
import { useLive } from "../live";

export function NotificationsPage() {
  const { user } = useAuth();
  const { notifications } = useLive();
  const { data, error, reload } = notifications;

  async function read(ids: number[]) {
    await Promise.allSettled(ids.map((id) => post(`/api/notifications/${id}/read`)));
    await reload();
  }

  return (
    <div className="page-body page-narrow">
      <PageHead title="Notifications">
        {!!data?.unread && (
          <Button icon={CheckCheck} onClick={() => read(data.items.filter((n) => !n.read_at).map((n) => n.id))}>
            Mark all as read
          </Button>
        )}
      </PageHead>
      {error && !data && <Problem onRetry={reload}>{error}</Problem>}
      {!data && !error && <Loading />}
      {data?.items.length === 0 && (
        <Empty icon={Bell} title="Nothing new">
          You'll hear here when a request is sent or decided.
        </Empty>
      )}
      {!!data?.items.length && (
        <ul className="list">
          {data.items.map((n) => (
            <li key={n.id} className={`notification ${n.read_at ? "" : "notification-new"}`}>
              <div className="list-main">
                <h2>
                  {/* "Anita approved your leave" is about this person's own request */}
                  <Link
                    to={n.title.includes(" your ") ? "/requests" : HOME[user!.role]}
                    onClick={() => !n.read_at && void read([n.id])}
                  >
                    {n.title}
                  </Link>
                </h2>
                <p>{n.body}</p>
              </div>
              <div className="list-side">
                <span className="muted small">{ago(n.created_at)}</span>
                {!n.read_at && (
                  <Button look="quiet" onClick={() => read([n.id])}>
                    Mark as read
                  </Button>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

import { BrowserRouter, Navigate, Outlet, Route, Routes, useMatch } from "react-router";

import { AuthProvider, HOME, useAuth } from "./auth";
import { ChatProvider } from "./chat/store";
import { DemoStrip } from "./components/DemoStrip";
import { Layout } from "./components/Layout";
import { Spinner } from "./components/ui";
import { LiveProvider } from "./live";
import { AboutPage } from "./pages/AboutPage";
import { ApprovalsPage } from "./pages/ApprovalsPage";
import { AuthPage } from "./pages/AuthPage";
import { ChatPage } from "./pages/ChatPage";
import { NotificationsPage } from "./pages/NotificationsPage";
import { RequestsPage } from "./pages/RequestsPage";
import { TeamLeavePage } from "./pages/TeamLeavePage";
import type { Role } from "./types";

export function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <DemoStrip />
        <Routes>
          <Route path="/login" element={<AuthPage key="login" mode="login" />} />
          <Route path="/register" element={<AuthPage key="register" mode="register" />} />
          <Route element={<LoggedIn />}>
            <Route path="/chat/:id?" element={<ChatPage />} />
            <Route path="/requests" element={<RequestsPage />} />
            <Route path="/inbox" element={<NotificationsPage />} />
            <Route path="/about" element={<AboutPage />} />
            <Route element={<Only role="manager" />}>
              <Route path="/manager/:kind?/:id?" element={<ApprovalsPage />} />
            </Route>
            <Route element={<Only role="hr" />}>
              <Route path="/hr" element={<TeamLeavePage />} />
            </Route>
            <Route path="*" element={<GoHome />} />
          </Route>
        </Routes>
      </AuthProvider>
    </BrowserRouter>
  );
}

/** The key starts everything fresh when somebody else logs in. */
function LoggedIn() {
  const { user } = useAuth();
  const about = useMatch("/about"); // the only page here that needs no login
  if (user === undefined) {
    return (
      <div className="starting">
        <Spinner />
      </div>
    );
  }
  if (user === null) {
    if (!about) return <Navigate to="/login" replace />;
    return (
      <main className="page">
        <Outlet />
      </main>
    );
  }
  return (
    <LiveProvider key={user.id}>
      <ChatProvider>
        <Layout />
      </ChatProvider>
    </LiveProvider>
  );
}

/** Only hides the page. The API checks the role itself. */
function Only({ role }: { role: Role }) {
  return useAuth().user!.role === role ? <Outlet /> : <GoHome />;
}

function GoHome() {
  return <Navigate to={HOME[useAuth().user!.role]} replace />;
}

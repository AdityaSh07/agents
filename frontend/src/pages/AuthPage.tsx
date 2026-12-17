import { Eye, EyeOff } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, Navigate } from "react-router";

import { useApi } from "../api";
import { HOME, useAuth } from "../auth";
import { AuthScene } from "../components/AuthScene";
import { Logo, Problem, Spinner } from "../components/ui";
import type { Role } from "../types";

type Demo = { password: string; accounts: { name: string; email: string; role: Role }[] };

const ROLES: Record<Role, string> = { employee: "Employee", manager: "Manager", hr: "HR" };
const CAN: Record<Role, string> = {
  employee: "Ask for leave and claim expenses.",
  manager: "Approve or reject the team's requests. Another manager decides on yours.",
  hr: "See who is away.",
};

export function AuthPage({ mode }: { mode: "login" | "register" }) {
  const { user, error, login, register } = useAuth();
  const { data: demo } = useApi<Demo>("/api/demo/accounts"); // missing outside demo mode
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<Role>("employee");
  const [visible, setVisible] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string>();
  const isLogin = mode === "login";

  if (user) return <Navigate to={HOME[user.role]} replace />;

  async function attempt(action: () => Promise<void>) {
    setBusy(true);
    setProblem(undefined);
    try {
      await action();
    } catch (failure) {
      setProblem((failure as Error).message);
      setBusy(false);
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    void attempt(() => (isLogin ? login(email, password) : register(name, email, password, role)));
  }

  return (
    <div className="auth">
      <div className="auth-frame">
        <main className="auth-form">
          <Logo />
          <div className="auth-middle">
            <h1>{isLogin ? "Log in" : "Create your account"}</h1>
            {!isLogin && (
              <p className="muted">
                {demo && (
                  <>
                    Just testing? <Link to="/login">Use a demo account</Link>, it's easier and safer.{" "}
                  </>
                )}
                To sign up, use a made-up name and address, and a password you use nowhere else.
              </p>
            )}

            {isLogin && demo && (
              <section className="demo">
                <h2>Just testing? Use a demo account.</h2>
                <div>
                  {demo.accounts.map((p) => (
                    <button
                      key={p.email}
                      type="button"
                      disabled={busy}
                      onClick={() => attempt(() => login(p.email, demo.password))}
                    >
                      <b>{p.name}</b>
                      <span>{ROLES[p.role]}</span>
                    </button>
                  ))}
                </div>
                <p>It's the easiest and safest way. Visitors share these accounts, so others can see your chats.</p>
              </section>
            )}

            <form onSubmit={submit}>
              {!isLogin && demo && (
                <section className="demo">
                  <h2>Which role do you want to test?</h2>
                  <div>
                    {(Object.keys(ROLES) as Role[]).map((r) => (
                      <button key={r} type="button" aria-pressed={r === role} onClick={() => setRole(r)}>
                        <b>{ROLES[r]}</b>
                      </button>
                    ))}
                  </div>
                  <p>{CAN[role]}</p>
                </section>
              )}
              {!isLogin && (
                <label>
                  Full name
                  <input
                    autoComplete="name"
                    required
                    maxLength={100}
                    placeholder="Asha Verma"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                  />
                </label>
              )}
              <label>
                Email
                <input
                  type="email"
                  autoComplete="email"
                  required
                  maxLength={255}
                  placeholder="asha@demo"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                />
              </label>
              <label>
                Password
                <span className="password">
                  <input
                    type={visible ? "text" : "password"}
                    autoComplete={isLogin ? "current-password" : "new-password"}
                    required
                    minLength={isLogin ? undefined : 8}
                    maxLength={128}
                    placeholder={isLogin ? "Your password" : "At least 8 characters"}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                  />
                  <button
                    type="button"
                    className="icon-button"
                    aria-label={visible ? "Hide password" : "Show password"}
                    onClick={() => setVisible(!visible)}
                  >
                    {visible ? <EyeOff size={18} aria-hidden /> : <Eye size={18} aria-hidden />}
                  </button>
                </span>
              </label>
              {(problem ?? error) && <Problem>{problem ?? error}</Problem>}
              <button type="submit" className="auth-submit" disabled={busy}>
                {busy && <Spinner />}
                {isLogin ? "Log in" : "Create account"}
              </button>
            </form>

            <p className="auth-switch">
              {isLogin ? "New here? " : "Already have an account? "}
              <Link to={isLogin ? "/register" : "/login"} onClick={() => setProblem(undefined)}>
                {isLogin ? "Create an account" : "Log in"}
              </Link>
            </p>
          </div>
        </main>
        <AuthScene />
      </div>
    </div>
  );
}

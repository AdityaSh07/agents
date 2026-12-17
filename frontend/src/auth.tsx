import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

import { ApiError, get, post } from "./api";
import type { Role, User } from "./types";

type Auth = {
  user: User | null | undefined; // undefined while we find out
  error?: string;
  login: (email: string, password: string) => Promise<void>;
  register: (name: string, email: string, password: string, role: Role) => Promise<void>;
  logout: () => Promise<void>;
};

const AuthContext = createContext<Auth>(null!);
export const useAuth = () => useContext(AuthContext);

/** Where each person starts. */
export const HOME: Record<Role, string> = { employee: "/chat", manager: "/manager", hr: "/hr" };

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>();
  const [error, setError] = useState<string>();

  useEffect(() => {
    get<User>("/api/auth/me")
      .then(setUser)
      .catch((problem: ApiError) => {
        setUser(null);
        if (problem.status !== 401) setError(problem.message);
      });
    const loggedOut = () => setUser(null);
    window.addEventListener("logged-out", loggedOut);
    return () => window.removeEventListener("logged-out", loggedOut);
  }, []);

  const auth: Auth = {
    user,
    error,
    login: async (email, password) => setUser(await post<User>("/api/auth/login", { email, password })),
    register: async (name, email, password, role) =>
      setUser(await post<User>("/api/auth/register", { name, email, password, role })),
    logout: async () => {
      await post("/api/auth/logout");
      setUser(null);
    },
  };
  return <AuthContext value={auth}>{children}</AuthContext>;
}

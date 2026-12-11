import { createContext, ReactNode, useCallback, useContext, useEffect, useState } from "react";
import { api, tokenStore, User } from "./api";

interface Ctx { user: User | null; loading: boolean; signIn: (token: string, user: User) => void; signOut: () => void }
const AuthCtx = createContext<Ctx>({ user: null, loading: true, signIn: () => {}, signOut: () => {} });
export const useAuth = () => useContext(AuthCtx);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(!!tokenStore.get());

  const signOut = useCallback(() => { tokenStore.clear(); setUser(null); }, []);
  const signIn = useCallback((token: string, u: User) => { tokenStore.set(token); setUser(u); }, []);

  useEffect(() => {
    if (!tokenStore.get()) return;
    api.me().then(setUser).catch(() => tokenStore.clear()).finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    const expired = () => signOut();
    window.addEventListener("auth-expired", expired);
    return () => window.removeEventListener("auth-expired", expired);
  }, [signOut]);

  return <AuthCtx.Provider value={{ user, loading, signIn, signOut }}>{children}</AuthCtx.Provider>;
}

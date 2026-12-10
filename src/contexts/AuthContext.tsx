import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import type { ReactNode } from 'react';
import { ApiError, getAuthToken, setAuthToken } from '../services/api';
import * as authApi from '../services/authApi';
import type { User } from '../services/authApi';

interface AuthContextType {
  user: User | null;
  /** True until the stored session has been checked with the backend. */
  loading: boolean;
  login: (email: string, password: string) => Promise<User>;
  signup: (data: { username: string; email: string; password: string; name?: string }) => Promise<User>;
  logout: () => void;
  setUser: (user: User) => void;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export const AuthProvider = ({ children }: { children: ReactNode }) => {
  const [user, setUserState] = useState<User | null>(null);
  const [loading, setLoading] = useState<boolean>(() => !!getAuthToken());

  useEffect(() => {
    if (!getAuthToken()) return;
    let cancelled = false;
    authApi
      .fetchMe()
      .then(u => { if (!cancelled) setUserState(u); })
      .catch(err => {
        // Only drop the session when the token itself is rejected, not on network hiccups.
        if (err instanceof ApiError && err.status === 401) setAuthToken(null);
      })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    const res = await authApi.login({ email, password });
    setAuthToken(res.token);
    setUserState(res.user);
    return res.user;
  }, []);

  const signup = useCallback(async (data: { username: string; email: string; password: string; name?: string }) => {
    const res = await authApi.signup(data);
    setAuthToken(res.token);
    setUserState(res.user);
    return res.user;
  }, []);

  const logout = useCallback(() => {
    setAuthToken(null);
    setUserState(null);
  }, []);

  const value = useMemo(
    () => ({ user, loading, login, signup, logout, setUser: setUserState }),
    [user, loading, login, signup, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
};

// eslint-disable-next-line react-refresh/only-export-components
export const useAuth = () => {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used within an AuthProvider');
  return ctx;
};

import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react';
import { ApiError, UNAUTHORIZED_EVENT, api, clearToken, getToken, setToken } from './api';
import { DEMO_EMAIL, DEMO_PASSWORD } from './demo';
import type { AuthResponse, Organization, User } from '../types';

interface RegisterInput {
  email: string;
  password: string;
  full_name: string;
  organization_name: string;
}

interface AuthContextValue {
  user: User | null;
  organization: Organization | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  loginDemo: () => Promise<void>;
  register: (input: RegisterInput) => Promise<void>;
  logout: () => Promise<void>;
  refresh: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [organization, setOrganization] = useState<Organization | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const handleUnauthorized = () => {
      setUser(null);
      setOrganization(null);
    };
    window.addEventListener(UNAUTHORIZED_EVENT, handleUnauthorized);
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, handleUnauthorized);
  }, []);

  useEffect(() => {
    let cancelled = false;

    async function hydrate() {
      if (!getToken()) {
        if (!cancelled) setLoading(false);
        return;
      }

      try {
        const [me, org] = await Promise.all([
          api.get<User>('/auth/me', { timeoutMs: 20_000 }),
          api.get<Organization>('/organizations/current', { timeoutMs: 20_000 }),
        ]);
        if (!cancelled) {
          setUser(me);
          setOrganization(org);
        }
      } catch (caught) {
        if (!cancelled) {
          // Only discard the token when the server rejects it; transient wake-up
          // timeouts keep it so the next login attempt can reuse or refresh it.
          const isAuthError = caught instanceof ApiError && (caught.status === 401 || caught.status === 403);
          if (isAuthError) clearToken();
          setUser(null);
          setOrganization(null);
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }

    void hydrate();
    return () => {
      cancelled = true;
    };
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    const data = await api.post<AuthResponse>('/auth/login', { email, password }, { timeoutMs: 120_000 });
    setToken(data.access_token);
    setUser(data.user);
    setOrganization(data.organization);
  }, []);

  const loginDemo = useCallback(async () => {
    await login(DEMO_EMAIL, DEMO_PASSWORD);
  }, [login]);

  const register = useCallback(async (input: RegisterInput) => {
    const data = await api.post<AuthResponse>('/auth/register', input);
    setToken(data.access_token);
    setUser(data.user);
    setOrganization(data.organization);
  }, []);

  const logout = useCallback(async () => {
    try {
      await api.post('/auth/logout');
    } finally {
      clearToken();
      setUser(null);
      setOrganization(null);
    }
  }, []);

  const refresh = useCallback(async () => {
    const [me, org] = await Promise.all([
      api.get<User>('/auth/me'),
      api.get<Organization>('/organizations/current'),
    ]);
    setUser(me);
    setOrganization(org);
  }, []);

  return (
    <AuthContext.Provider value={{ user, organization, loading, login, loginDemo, register, logout, refresh }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) throw new Error('useAuth must be used within AuthProvider');
  return context;
}

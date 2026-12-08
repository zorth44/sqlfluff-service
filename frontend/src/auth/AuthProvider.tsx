import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import { apiGet, apiPost, UNAUTHORIZED_EVENT } from '@/api/client';
import type {
  AuthMode,
  AuthSession,
  OpsMeta,
  OpsUser,
  Permission,
  Role,
} from '@/api/types';

export const ROLE_ORDER: Record<Role, number> = {
  viewer: 0,
  operator: 1,
  admin: 2,
};

export const ALL_PERMISSIONS: readonly Permission[] = [
  'read.core',
  'read.sql_text',
  'mutate.job',
  'mutate.task',
  'tools.playground',
  'admin.instances',
  'admin.users',
  'admin.audit',
  'admin.diagnostics',
  'admin.settings',
];

export const ROLE_PERMISSIONS: Record<Role, readonly Permission[]> = {
  viewer: ['read.core'],
  operator: ['read.core', 'read.sql_text', 'mutate.job', 'mutate.task', 'tools.playground'],
  admin: ALL_PERMISSIONS,
};

export type AuthStatus = 'loading' | 'authenticated' | 'anonymous';

export interface AuthContextValue {
  status: AuthStatus;
  user: OpsUser | null;
  session: AuthSession | null;
  meta: OpsMeta | null;
  authMode: AuthMode;
  warning: string | null;
  permissions: ReadonlySet<Permission>;
  hasPermission: (permission: Permission) => boolean;
  hasRole: (minimum: Role) => boolean;
  login: (username: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  refresh: () => Promise<void>;
  isDemo: boolean;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function permissionsForRole(role: Role): ReadonlySet<Permission> {
  return new Set(ROLE_PERMISSIONS[role] ?? []);
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>('loading');
  const [session, setSession] = useState<AuthSession | null>(null);
  const [meta, setMeta] = useState<OpsMeta | null>(null);

  const applySession = useCallback((next: AuthSession | null) => {
    setSession(next);
    setStatus(next ? 'authenticated' : 'anonymous');
  }, []);

  // Deployment-controlled title (OPS_UI_TITLE) from /meta.
  useEffect(() => {
    if (meta?.title) document.title = meta.title;
  }, [meta]);

  const refresh = useCallback(async () => {
    try {
      const next = await apiGet<AuthSession>('/auth/session', { skipAuthRedirect: true });
      applySession(next);
    } catch {
      applySession(null);
    }
  }, [applySession]);

  useEffect(() => {
    let cancelled = false;
    const hydrate = async () => {
      const [metaResult, sessionResult] = await Promise.allSettled([
        apiGet<OpsMeta>('/meta', { skipAuthRedirect: true }),
        apiGet<AuthSession>('/auth/session', { skipAuthRedirect: true }),
      ]);
      if (cancelled) return;
      if (metaResult.status === 'fulfilled') setMeta(metaResult.value);
      if (sessionResult.status === 'fulfilled') {
        applySession(sessionResult.value);
      } else {
        applySession(null);
      }
    };
    void hydrate();

    const onUnauthorized = () => {
      setSession(null);
      setStatus('anonymous');
    };
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
    return () => {
      cancelled = true;
      window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
    };
  }, [applySession]);

  const login = useCallback(
    async (username: string, password: string) => {
      await apiPost<AuthSession>(
        '/auth/login',
        { username, password },
        { skipAuthRedirect: true },
      );
      const next = await apiGet<AuthSession>('/auth/session', { skipAuthRedirect: true });
      applySession(next);
    },
    [applySession],
  );

  const logout = useCallback(async () => {
    try {
      await apiPost('/auth/logout', undefined, { skipAuthRedirect: true });
    } catch {
      // The local session is cleared even if the BFF is unreachable.
    } finally {
      applySession(null);
    }
  }, [applySession]);

  const user = session?.user ?? null;
  const authMode: AuthMode = session?.auth_mode ?? meta?.auth_mode ?? 'local';
  const permissions = useMemo<ReadonlySet<Permission>>(() => {
    if (session?.permissions && session.permissions.length > 0) {
      return new Set(session.permissions);
    }
    return user ? permissionsForRole(user.role) : new Set<Permission>();
  }, [session, user]);
  const warning = session?.warning ?? null;

  const hasPermission = useCallback(
    (permission: Permission) => permissions.has(permission),
    [permissions],
  );

  const hasRole = useCallback(
    (minimum: Role) => (user ? ROLE_ORDER[user.role] >= ROLE_ORDER[minimum] : false),
    [user],
  );

  const value = useMemo<AuthContextValue>(
    () => ({
      status,
      user,
      session,
      meta,
      authMode,
      warning,
      permissions,
      hasPermission,
      hasRole,
      login,
      logout,
      refresh,
      isDemo: Boolean(meta?.demo_mode),
    }),
    [
      status,
      user,
      session,
      meta,
      authMode,
      warning,
      permissions,
      hasPermission,
      hasRole,
      login,
      logout,
      refresh,
    ],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) throw new Error('useAuth must be used inside AuthProvider');
  return context;
}

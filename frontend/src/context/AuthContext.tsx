import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { api, clearAuthStorage, clearDevBusinessContext, saveAuthTokens } from '../services/api';
import { applyAppearancePreferences } from '../pages/settings/theme';

export interface WorkspaceMembership {
  business_id: number;
  business_name: string;
  role: 'ADMIN' | 'ACCOUNTANT';
}

export interface AuthStateUser {
  id: number;
  email: string;
  full_name: string;
  role: 'DEVELOPER' | 'ADMIN' | 'ACCOUNTANT';
  is_developer: boolean;
  context_type: 'DEVELOPER' | 'BUSINESS';
  active_business_id: number | null;
  permissions: string[];
  memberships: WorkspaceMembership[];
  theme_mode: string;
}

interface AuthContextValue {
  user: AuthStateUser | null;
  loading: boolean;
  supportBusinessId: string | null;
  supportBusinessName: string | null;
  isSupportMode: boolean;
  hasPermission: (key: string) => boolean;
  refreshAuth: () => Promise<AuthStateUser | null>;
  switchContext: (contextType: 'DEVELOPER' | 'BUSINESS', businessId?: number) => Promise<void>;
  exitSupportMode: () => Promise<void>;
  signOut: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

const SUPPORT_READ_PERMS = new Set([
  'dashboard.read',
  'invoices.read',
  'customers.read',
  'products.read',
  'ledger.read',
  'payments.read',
  'reports.read',
  'audit_logs.read',
]);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<AuthStateUser | null>(null);
  const [loading, setLoading] = useState<boolean>(
    Boolean(localStorage.getItem('token') || localStorage.getItem('refresh_token'))
  );

  const refreshAuth = useCallback(async (): Promise<AuthStateUser | null> => {
    const token = localStorage.getItem('token') || localStorage.getItem('refresh_token');
    if (!token) {
      setUser(null);
      setLoading(false);
      return null;
    }
    setLoading(true);
    try {
      const me = await api<AuthStateUser>('/api/auth/me');
      setUser(me);
      if (me?.role) localStorage.setItem('user_role', me.role);
      if (me?.theme_mode) applyAppearancePreferences({ theme_mode: me.theme_mode });
      return me;
    } catch {
      setUser(null);
      return null;
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshAuth();
  }, [refreshAuth]);

  const supportBusinessId = localStorage.getItem('dev_business_id');
  const supportBusinessName = localStorage.getItem('dev_business_name');
  const isSupportMode = Boolean(user?.context_type === 'DEVELOPER' && user?.is_developer && supportBusinessId);

  const hasPermission = useCallback(
    (key: string) => {
      if (!user) return false;
      if (isSupportMode) return SUPPORT_READ_PERMS.has(key);
      return user.permissions.includes(key);
    },
    [user, isSupportMode]
  );

  const switchContext = useCallback(
    async (contextType: 'DEVELOPER' | 'BUSINESS', businessId?: number) => {
      const res = await api<{ access_token: string; refresh_token?: string; role: string }>('/api/auth/switch-context', {
        method: 'POST',
        body: JSON.stringify({ context_type: contextType, business_id: businessId ?? null }),
      });
      clearDevBusinessContext();
      saveAuthTokens(res.access_token, res.refresh_token, res.role);
      await refreshAuth();
    },
    [refreshAuth]
  );

  const exitSupportMode = useCallback(async () => {
    const sid = localStorage.getItem('dev_support_session_id');
    if (sid) {
      try {
        await api(`/api/developer/support-sessions/${sid}/revoke`, { method: 'POST' });
      } catch {
        // Session may already be expired; clear local state regardless
      }
    }
    clearDevBusinessContext();
  }, []);

  const signOut = useCallback(() => {
    if (localStorage.getItem('token')) {
      void api('/api/auth/logout', { method: 'POST' }).catch(() => {});
    }
    clearAuthStorage();
    setUser(null);
  }, []);

  return (
    <AuthContext.Provider
      value={{
        user,
        loading,
        supportBusinessId,
        supportBusinessName,
        isSupportMode,
        hasPermission,
        refreshAuth,
        switchContext,
        exitSupportMode,
        signOut,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used within AuthProvider');
  return ctx;
}

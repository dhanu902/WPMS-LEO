import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { ApiError, apiClient } from '../api/client';
import { authApi } from '../api/authApi';
import { AuthSession, AuthUser, Permission } from '../types';

type AuthStatus = 'loading' | 'authenticated' | 'anonymous';

interface AuthContextValue {
  status: AuthStatus;
  user: AuthUser | null;
  permissions: Permission[];
  /** Message to show on the login screen (e.g. "session expired"). */
  notice: string | null;
  login: (username: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  /** Change own password (also clears a temporary password). */
  changePassword: (currentPassword: string, newPassword: string, confirmNewPassword?: string) => Promise<void>;
  /** UI hint only — the backend is authoritative and re-checks every request. */
  can: (permission: Permission) => boolean;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

const SESSION_EXPIRED_NOTICE = 'Your session has expired. Please sign in again.';
const SESSION_ENDED_NOTICE = 'Your session has ended. Please sign in again.';
const MAX_TIMEOUT_MS = 2_147_483_647; // setTimeout upper bound

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [status, setStatus] = useState<AuthStatus>('loading');
  const [session, setSession] = useState<AuthSession | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const expiryTimer = useRef<number | undefined>(undefined);

  const signedOut = useCallback((message: string | null) => {
    window.clearTimeout(expiryTimer.current);
    setSession(null);
    setStatus('anonymous');
    setNotice(message);
  }, []);

  const signedIn = useCallback((data: AuthSession) => {
    setSession(data);
    setStatus('authenticated');
    setNotice(null);
  }, []);

  // Restore an existing session on page load / reload.
  useEffect(() => {
    let cancelled = false;
    authApi
      .me()
      .then((res) => !cancelled && signedIn(res.data))
      .catch((err) => {
        if (cancelled) return;
        const message =
          err instanceof ApiError && err.code === 'NETWORK_ERROR' ? err.message : null;
        signedOut(message);
      });
    return () => {
      cancelled = true;
    };
  }, [signedIn, signedOut]);

  // Any 401 from the API means the session is gone (expired, revoked, deactivated).
  useEffect(
    () =>
      apiClient.onUnauthorized((err) => {
        // Expired, revoked (password changed elsewhere / reset) or account deactivated.
        // Clearing the session unmounts the app shell, discarding all loaded data.
        signedOut(err.code === 'SESSION_EXPIRED' ? SESSION_EXPIRED_NOTICE : SESSION_ENDED_NOTICE);
      }),
    [signedOut]
  );

  // Backend says a temporary password must be changed first: refresh the
  // session so the app shows the password-change page.
  useEffect(
    () =>
      apiClient.onPasswordChangeRequired(() => {
        authApi
          .me()
          .then((res) => signedIn(res.data))
          .catch((err) => {
            // Session already gone: show sign-in, never the password page.
            if (err instanceof ApiError && err.isUnauthorized) signedOut(SESSION_ENDED_NOTICE);
          });
      }),
    [signedIn, signedOut]
  );

  // Proactively return to the login screen when the session lifetime ends.
  useEffect(() => {
    window.clearTimeout(expiryTimer.current);
    if (status !== 'authenticated' || !session?.session_expires_at) return;
    const msLeft = new Date(session.session_expires_at).getTime() - Date.now();
    expiryTimer.current = window.setTimeout(
      () => signedOut(SESSION_EXPIRED_NOTICE),
      Math.min(Math.max(msLeft, 0), MAX_TIMEOUT_MS)
    );
    return () => window.clearTimeout(expiryTimer.current);
  }, [status, session, signedOut]);

  const login = useCallback(
    async (username: string, password: string) => {
      const res = await authApi.login(username, password);
      signedIn(res.data);
    },
    [signedIn]
  );

  const changePassword = useCallback(
    async (currentPassword: string, newPassword: string, confirmNewPassword?: string) => {
      const res = await authApi.changePassword(currentPassword, newPassword, confirmNewPassword);
      signedIn(res.data);
    },
    [signedIn]
  );

  const logout = useCallback(async () => {
    await authApi.logout();
    signedOut(null);
  }, [signedOut]);

  const value = useMemo<AuthContextValue>(() => {
    const permissions = session?.permissions ?? [];
    return {
      status,
      user: session?.user ?? null,
      permissions,
      notice,
      login,
      logout,
      changePassword,
      can: (permission) => permissions.includes(permission),
    };
  }, [status, session, notice, login, logout, changePassword]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
};

export const useAuth = (): AuthContextValue => {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside <AuthProvider>');
  return ctx;
};

/** "PRODUCTION_MANAGER" -> "Production Manager" */
export const formatRole = (role: string) =>
  role
    .toLowerCase()
    .split('_')
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(' ');

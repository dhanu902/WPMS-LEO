import { apiClient } from './client';
import { AuthSession } from '../types';

export const authApi = {
  /** Current session; rejects with a 401 ApiError when signed out. */
  me: () => apiClient.get<AuthSession>('/auth/me', undefined, { notifyUnauthorized: false }),

  login: async (username: string, password: string) => {
    const res = await apiClient.post<AuthSession>(
      '/auth/login',
      { username, password },
      { notifyUnauthorized: false } // a wrong password is not an "expired session"
    );
    apiClient.setCsrfToken(res.data.csrf_token);
    return res;
  },

  changePassword: async (currentPassword: string, newPassword: string, confirmNewPassword?: string) => {
    // A 401 here means the session ended (expired / revoked), so the normal
    // unauthorized handling applies; a wrong current password is a 400.
    const res = await apiClient.post<AuthSession>('/auth/change-password', {
      current_password: currentPassword,
      new_password: newPassword,
      ...(confirmNewPassword !== undefined ? { confirm_new_password: confirmNewPassword } : {}),
    });
    apiClient.setCsrfToken(res.data.csrf_token); // the session was re-issued
    return res;
  },

  logout: async () => {
    try {
      const res = await apiClient.post<{ csrf_token: string }>('/auth/logout', {}, { notifyUnauthorized: false });
      apiClient.setCsrfToken(res.data.csrf_token);
    } catch {
      apiClient.setCsrfToken(null);
    }
  },
};

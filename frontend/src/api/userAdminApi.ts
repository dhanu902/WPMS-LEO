import { apiClient } from './client';
import { CreateUserPayload, ManagedUser, RoleName, UpdateUserPayload, UserListFilters } from '../types';

const BASE = '/admin/users';

/** Administrator-only endpoints; the backend enforces the ADMIN role on every call. */
export const userAdminApi = {
  list: (filters: UserListFilters = {}) =>
    apiClient.get<ManagedUser[]>(BASE, {
      q: filters.q ?? '',
      role: filters.role ?? '',
      status: filters.status ?? 'all',
    }),

  get: (id: number) => apiClient.get<ManagedUser>(`${BASE}/${id}`),

  create: (payload: CreateUserPayload) => apiClient.post<ManagedUser>(BASE, payload),

  update: (id: number, payload: UpdateUserPayload) => apiClient.patch<ManagedUser>(`${BASE}/${id}`, payload),

  setRoles: (id: number, roles: RoleName[]) => apiClient.put<ManagedUser>(`${BASE}/${id}/roles`, { roles }),

  setStatus: (id: number, isActive: boolean) =>
    apiClient.patch<ManagedUser>(`${BASE}/${id}/status`, { is_active: isActive }),

  /** Password goes in the JSON body only — never in the URL. */
  resetPassword: (id: number, newPassword: string) =>
    apiClient.post<ManagedUser>(`${BASE}/${id}/reset-password`, { new_password: newPassword }),
};

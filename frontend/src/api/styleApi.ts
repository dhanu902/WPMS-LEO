import { apiClient } from './client';
import { CustomerLookup, GarmentStyle, StyleListFilters, StylePayload } from '../types';

const BASE = '/garment-styles';

const params = (f: Record<string, unknown>) =>
  Object.fromEntries(Object.entries(f).filter(([, v]) => v !== undefined && v !== '').map(([k, v]) => [k, String(v)]));

/** Garment style master. The backend enforces styles:read / styles:write. */
export const styleApi = {
  list: (filters: StyleListFilters = {}) => apiClient.get<GarmentStyle[]>(BASE, params({ ...filters })),

  get: (id: number) => apiClient.get<GarmentStyle>(`${BASE}/${id}`),

  /** Creates the style, or returns the existing one (meta.reused = true). */
  create: (payload: StylePayload) => apiClient.post<GarmentStyle>(BASE, payload),

  update: (id: number, payload: StylePayload) => apiClient.put<GarmentStyle>(`${BASE}/${id}`, payload),

  setStatus: (id: number, isActive: boolean) =>
    apiClient.patch<GarmentStyle>(`${BASE}/${id}/status`, { is_active: isActive }),
};

/** Minimal customer list (id, code, name, status) for pickers. */
export const lookupApi = {
  customers: (activeOnly = false) =>
    apiClient.get<CustomerLookup[]>('/lookups/customers', activeOnly ? { active_only: 'true' } : undefined),
};

export const buildParams = params;

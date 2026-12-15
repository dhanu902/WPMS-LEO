import { apiClient } from './client';
import { buildParams } from './styleApi';
import { Grn, GrnListFilters, GrnPayload, GrnSummary } from '../types';

const BASE = '/grns';

/** Goods Received Notes. There is deliberately no delete call. */
export const grnApi = {
  list: (filters: GrnListFilters = {}) => apiClient.get<GrnSummary[]>(BASE, buildParams({ ...filters })),

  get: (id: number) => apiClient.get<Grn>(`${BASE}/${id}`),

  createDraft: (payload: GrnPayload) => apiClient.post<Grn>(BASE, payload),

  /** Full replace of a draft; `version` must match the loaded GRN. */
  updateDraft: (id: number, payload: GrnPayload & { version: number }) => apiClient.put<Grn>(`${BASE}/${id}`, payload),

  confirm: (id: number, version: number) => apiClient.post<Grn>(`${BASE}/${id}/confirm`, { version }),

  cancel: (id: number, version: number, reason?: string) =>
    apiClient.post<Grn>(`${BASE}/${id}/cancel`, { version, reason: reason || null }),
};

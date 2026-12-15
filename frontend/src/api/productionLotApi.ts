import { apiClient } from './client';
import { buildParams } from './styleApi';
import {
  AllocationFilter, AvailableGrnItem, LotCreatePayload, LotSort, LotUpdatePayload,
  ProductionLot, ProductionLotStatus, ProductionLotSummary, ProductionLotTotals,
} from '../types';

const BASE = '/production-lots';

export interface AvailableItemFilters {
  q?: string;
  customer_id?: number | '';
  allocation?: AllocationFilter;
  grn_item_id?: number;
  page?: number;
  page_size?: number;
}

export interface LotFilters {
  q?: string;
  status?: ProductionLotStatus | '';
  customer_id?: number | '';
  sort?: LotSort;
  page?: number;
  page_size?: number;
}

/** Production Lots. The backend enforces production_lots:read / :write. There is no delete. */
export const productionLotApi = {
  summary: () => apiClient.get<ProductionLotTotals>(`${BASE}/summary`),

  availableItems: (filters: AvailableItemFilters = {}) =>
    apiClient.get<AvailableGrnItem[]>(`${BASE}/available-items`, buildParams({ ...filters })),

  /** Current allocation of one confirmed GRN item (any allocation state). */
  item: async (grnItemId: number) => {
    const res = await apiClient.get<AvailableGrnItem[]>(`${BASE}/available-items`,
      buildParams({ grn_item_id: grnItemId, allocation: 'all' }));
    return res.data[0] ?? null;
  },

  list: (filters: LotFilters = {}) => apiClient.get<ProductionLotSummary[]>(BASE, buildParams({ ...filters })),

  get: (id: number) => apiClient.get<ProductionLot>(`${BASE}/${id}`),

  create: (payload: LotCreatePayload) => apiClient.post<ProductionLot>(BASE, payload),

  update: (id: number, payload: LotUpdatePayload) => apiClient.put<ProductionLot>(`${BASE}/${id}`, payload),

  cancel: (id: number, version: number, reason: string) =>
    apiClient.post<ProductionLot>(`${BASE}/${id}/cancel`, { version, reason }),
};

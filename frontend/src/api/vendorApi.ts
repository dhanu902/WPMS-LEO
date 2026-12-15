import { apiClient } from './client';
import { Vendor } from '../types';

export const vendorApi = {
  getAll: (activeOnly = false) =>
    apiClient.get<Vendor[]>('/vendors', { active_only: String(activeOnly) }),

  getById: (id: number) =>
    apiClient.get<Vendor>(`/vendors/${id}`),

  create: (data: Partial<Vendor>) =>
    apiClient.post<Vendor>('/vendors', data),

  update: (id: number, data: Partial<Vendor>) =>
    apiClient.put<Vendor>(`/vendors/${id}`, data),

  delete: (id: number) =>
    apiClient.delete(`/vendors/${id}`),
};

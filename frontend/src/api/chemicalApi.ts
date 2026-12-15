import { apiClient } from './client';
import { ChemicalItem } from '../types';

export const chemicalApi = {
  getAll: (category?: string, activeOnly = false) =>
    apiClient.get<ChemicalItem[]>('/chemicals', {
      category: category || '',
      active_only: String(activeOnly),
    }),

  getCategories: () =>
    apiClient.get<string[]>('/chemicals/categories'),

  getById: (id: number) =>
    apiClient.get<ChemicalItem>(`/chemicals/${id}`),

  create: (data: Partial<ChemicalItem>) =>
    apiClient.post<ChemicalItem>('/chemicals', data),

  update: (id: number, data: Partial<ChemicalItem>) =>
    apiClient.put<ChemicalItem>(`/chemicals/${id}`, data),

  delete: (id: number) =>
    apiClient.delete(`/chemicals/${id}`),
};

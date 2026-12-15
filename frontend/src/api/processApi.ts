import { apiClient } from './client';
import { ProcessDefinition, Machine } from '../types';

export const processApi = {
  getAll: (activeOnly = false) =>
    apiClient.get<ProcessDefinition[]>('/processes', { active_only: String(activeOnly) }),

  getCategories: () =>
    apiClient.get<string[]>('/processes/categories'),

  getById: (id: number) =>
    apiClient.get<ProcessDefinition>(`/processes/${id}`),

  create: (data: Partial<ProcessDefinition>) =>
    apiClient.post<ProcessDefinition>('/processes', data),

  update: (id: number, data: Partial<ProcessDefinition>) =>
    apiClient.put<ProcessDefinition>(`/processes/${id}`, data),

  delete: (id: number) =>
    apiClient.delete(`/processes/${id}`),

  // Machines
  getMachines: (operationalOnly = false) =>
    apiClient.get<Machine[]>('/processes/machines', {
      operational_only: String(operationalOnly),
    }),

  createMachine: (data: Partial<Machine>) =>
    apiClient.post<Machine>('/processes/machines', data),

  updateMachine: (id: number, data: Partial<Machine>) =>
    apiClient.put<Machine>(`/processes/machines/${id}`, data),
};

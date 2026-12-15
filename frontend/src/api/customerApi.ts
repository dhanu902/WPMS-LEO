import { apiClient } from './client';
import { Customer, CustomerCreatePayload, CustomerUpdatePayload, GarmentStyle, CustomerProcessRate } from '../types';

export const customerApi = {
  getAll: (activeOnly = false) =>
    apiClient.get<Customer[]>('/customers', { active_only: String(activeOnly) }),

  getById: (id: number) =>
    apiClient.get<Customer>(`/customers/${id}`),

  create: (data: CustomerCreatePayload) =>
    apiClient.post<Customer>('/customers', data),

  /** Partial update: send only the fields that changed (code and status are not editable here). */
  update: (id: number, data: CustomerUpdatePayload) =>
    apiClient.put<Customer>(`/customers/${id}`, data),

  /** The only way to activate / deactivate a customer. History is kept either way. */
  setStatus: (id: number, isActive: boolean) =>
    apiClient.patch<Customer>(`/customers/${id}/status`, { is_active: isActive }),

  /** Legacy soft deactivation; prefer setStatus. */
  delete: (id: number) =>
    apiClient.delete(`/customers/${id}`),

  addStyle: (customerId: number, data: Partial<GarmentStyle>) =>
    apiClient.post<GarmentStyle>(`/customers/${customerId}/styles`, data),

  addRate: (customerId: number, data: Partial<CustomerProcessRate>) =>
    apiClient.post<CustomerProcessRate>(`/customers/${customerId}/rates`, data),
};

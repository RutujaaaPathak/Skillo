import { api } from './api.js';

const filled = (params) => new URLSearchParams(Object.entries(params).filter(([, v]) => v !== '' && v != null));

export const adminService = {
  // `start` and `end` are Dates around the admin's own day.
  getDashboard: (start, end) => api.get(`/admin/dashboard?start=${start.toISOString()}&end=${end.toISOString()}`),
  getActivity: (params) => api.get(`/admin/activity?${filled(params)}`),
  getAnnouncements: (params) => api.get(`/announcements/all?${filled(params)}`),
  createAnnouncement: (data) => api.post('/announcements', data),
  updateAnnouncement: (id, data) => api.patch(`/announcements/${id}`, data),
  getAnalytics: (range) => api.get(`/admin/analytics?range=${range}`),
  createDepartment: (data) => api.post('/departments', data),
  updateDepartment: (id, data) => api.put(`/departments/${id}`, data),
  getInstitutions: () => api.get('/admin/institutions'),
  getInstitution: (id) => api.get(`/admin/institutions/${id}`),
  createInstitution: (data) => api.post('/institutions', data),
  updateInstitution: (id, data) => api.put(`/institutions/${id}`, data),
  renameBatch: (institutionId, name, newName) => api.post(`/admin/institutions/${institutionId}/batches/rename`, { name, new_name: newName }),
  getSubscriptions: () => api.get('/admin/subscriptions'),
};

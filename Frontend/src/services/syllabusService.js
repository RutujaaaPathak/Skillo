import { api } from './api.js';

export const syllabusService = {
  list: (subject) => {
    const params = subject ? `?subject=${encodeURIComponent(subject)}` : '';
    return api.get(`/syllabus${params}`);
  },
  listSubjects: () => api.get('/syllabus/subjects'),
  getById: (id) => api.get(`/syllabus/${id}`),
  create: (data) => api.post('/syllabus', data),
  bulkCreate: (entries) => api.post('/syllabus/bulk', entries),
  update: (id, data) => api.put(`/syllabus/${id}`, data),
  delete: (id) => api.delete(`/syllabus/${id}`),
  // A whole syllabus at once: read it (nothing saved), then save the checked topics.
  previewImport: ({ subject, text, file }) => {
    const body = new FormData();
    body.append('subject', subject || '');
    body.append('text', text || '');
    if (file) body.append('file', file);
    return api.post('/syllabus/import/preview', body);
  },
  importTopics: (subject, entries) => api.post('/syllabus/import', { subject, entries }),
  coverage: (subject) => api.get(`/syllabus/coverage${subject ? `?subject=${encodeURIComponent(subject)}` : ''}`),
};
import { api } from './api.js';

export const practiceService = {
  // Student
  topics: () => api.get('/students/practice/topics'),
  start: (subject, topic, count) => api.post('/students/practice', { subject, topic, count }),
  get: (id) => api.get(`/students/practice/${id}`),
  answer: (id, questionId, answer) => api.post(`/students/practice/${id}/answer`, { question_id: questionId, answer }),
  selfMark: (id, questionId, correct) => api.post(`/students/practice/${id}/self-mark`, { question_id: questionId, correct }),
  // Teacher
  sharing: () => api.get('/teacher/practice'),
  share: (questionIds, shared) => api.put('/teacher/practice', { question_ids: questionIds, shared }),
};

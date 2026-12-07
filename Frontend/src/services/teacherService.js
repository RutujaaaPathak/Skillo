import { api } from './api.js';

const toQuery = (params) => {
  const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== '' && v != null)).toString();
  return q ? `?${q}` : '';
};

export const teacherService = {
  getDashboard: () => api.get('/teacher/dashboard'),
  getPendingEvaluations: () => api.get('/teacher/evaluations/pending'),
  getPerformance: () => api.get('/teacher/performance'),
  getActivities: () => api.get('/teacher/activities'),
  getRecentAlerts: () => api.get('/teacher/alerts/recent'),
  getAnnouncements: () => api.get('/announcements'),
  getTrends: () => api.get('/teacher/trends'),
  getAnalytics: (params) => api.get(`/teacher/analytics${params ? `?${params}` : ''}`),
  getSubjects: () => api.get('/teacher/subjects'),
  // Marking written answers
  getMarkingExams: () => api.get('/teacher/marking/exams'),
  getMarkingExam: (examId) => api.get(`/teacher/marking/exams/${examId}`),
  getMarkingAnswers: (examId, questionId) => api.get(`/teacher/marking/exams/${examId}/questions/${questionId}/answers`),
  markAnswer: (answerId, marks, comment) => api.put(`/teacher/marking/answers/${answerId}`, { marks, comment }),
  // Class results
  getResultsExams: () => api.get('/teacher/results/exams'),
  getExamResults: (examId) => api.get(`/teacher/results/exams/${examId}`),
  setResultsRelease: (examId, mode) => api.put(`/teacher/results/exams/${examId}/release`, { mode }),
  setAnswerReview: (examId, mode) => api.put(`/teacher/results/exams/${examId}/answer-review`, { mode }),
  downloadResults: (examId) => api.download(`/teacher/results/exams/${examId}/export`, 'results.xlsx'),
  // Teaching reports
  getReportOverview: (params = {}) => api.get(`/teacher/reports/overview${toQuery(params)}`),
  getStudentReport: (studentId, params = {}) => api.get(`/teacher/reports/students/${studentId}${toQuery(params)}`),
  downloadReport: (params = {}) => api.download(`/teacher/reports/export${toQuery(params)}`, 'report.xlsx'),
  // Blueprints: a paper pattern filled from the question bank.
  getBlueprintBank: (subject) => api.get(`/teacher/blueprints/bank${toQuery({ subject })}`),
  pickBlueprint: (body) => api.post('/teacher/blueprints/pick', body),
  getBlueprints: () => api.get('/teacher/blueprints'),
  saveBlueprint: (body) => api.post('/teacher/blueprints', body),
  deleteBlueprint: (id) => api.delete(`/teacher/blueprints/${id}`),
};

import { api } from './api.js';

export const teacherProctorService = {
  getExamRiskReports: (examId) => api.get(`/teacher/exams/${examId}/risk-reports`),
  getStudentRiskReport: (examId, studentId) => api.get(`/teacher/exams/${examId}/students/${studentId}/risk-report`),
  getExamProctorEvents: (examId) => api.get(`/teacher/exams/${examId}/proctor-events`),
  getStudentProctorEvents: (examId, studentId) => api.get(`/teacher/exams/${examId}/students/${studentId}/proctor-events`),
  getExamSecuritySummary: (examId) => api.get(`/teacher/exams/${examId}/security-summary`),
  // Live room controls
  getLiveExams: () => api.get('/teacher/live/exams'),
  getLiveRoom: (examId) => api.get(`/teacher/live/exams/${examId}`),
  extendTime: (examId, minutes, studentId = null) => api.post(`/teacher/live/exams/${examId}/extend`, { minutes, student_id: studentId }),
  sendMessage: (examId, text, studentId = null, replyToId = null) => api.post(`/teacher/live/exams/${examId}/messages`, { text, student_id: studentId, reply_to_id: replyToId }),
  markQuestionSeen: (examId, id) => api.post(`/teacher/live/exams/${examId}/questions/${id}/seen`, {}),
  endExam: (examId) => api.post(`/teacher/live/exams/${examId}/end`, {}),
  setFalseAlarm: (eventId, dismissed = true) => api.post(`/teacher/live/events/${eventId}/dismiss`, { dismissed }),
  saveSnapshot: (examId, studentId, image, note = null) => api.post(`/teacher/live/exams/${examId}/students/${studentId}/snapshot`, { image, note }),
};

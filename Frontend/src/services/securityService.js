import { api } from './api.js';

export const securityService = {
  verifyFingerprint(fingerprintHash) {
    return api.post('/security/verify-fingerprint', { fingerprint_hash: fingerprintHash });
  },

  // Which pre-exam checks this exam needs, from the teacher's settings.
  getRequirements(examId) {
    return api.get(`/security/requirements/${examId}`);
  },

  submitReport(report) {
    return api.post('/security/report', report);
  },

  healthCheck() {
    return api.get('/health');
  },
};

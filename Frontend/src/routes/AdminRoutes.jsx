import { Suspense, lazy } from 'react';
import { Routes, Route, Navigate } from 'react-router-dom';

const Activity = lazy(() => import('../pages/admin/Activity/Activity.jsx'));
const Announcements = lazy(() => import('../pages/admin/Announcements/Announcements.jsx'));
const AdminDashboard = lazy(() => import('../pages/admin/Dashboard/AdminDashboard.jsx'));
const AnalyticsDashboard = lazy(() => import('../pages/admin/Analytics/AnalyticsDashboard.jsx'));
const BulkInvite = lazy(() => import('../pages/admin/BulkInvite/BulkInvite.jsx'));
const Institutions = lazy(() => import('../pages/admin/Institution/Institutions.jsx'));
const InstitutionDetail = lazy(() => import('../pages/admin/Institution/InstitutionDetail.jsx'));
const ExamPolicySettings = lazy(() => import('../pages/admin/Policies/ExamPolicySettings.jsx'));
const People = lazy(() => import('../pages/admin/People/People.jsx'));
const SubscriptionBilling = lazy(() => import('../pages/admin/Subscription/SubscriptionBilling.jsx'));

function RouteFallback() {
  return (
    <div className="flex items-center justify-center min-h-screen bg-surface-container">
      <div className="animate-pulse text-on-surface-variant text-body-md">Loading...</div>
    </div>
  );
}

export default function AdminRoutes() {
  return (
    <Suspense fallback={<RouteFallback />}>
      <Routes>
        <Route path="dashboard" element={<AdminDashboard />} />
        <Route path="activity" element={<Activity />} />
        <Route path="announcements" element={<Announcements />} />
        <Route path="analytics" element={<AnalyticsDashboard />} />
        <Route path="batch" element={<Navigate to="/admin/institution" replace />} />
        <Route path="bulk-invite" element={<BulkInvite />} />
        <Route path="department" element={<Navigate to="/admin/institution" replace />} />
        <Route path="institution" element={<Institutions />} />
        <Route path="institution/:id" element={<InstitutionDetail />} />
        <Route path="policies" element={<ExamPolicySettings />} />
        <Route path="people" element={<People />} />
        <Route path="student" element={<Navigate to="/admin/people?role=student" replace />} />
        <Route path="subscription" element={<SubscriptionBilling />} />
        <Route path="teacher" element={<Navigate to="/admin/people?role=teacher" replace />} />
        <Route path="*" element={<Navigate to="/admin/dashboard" replace />} />
      </Routes>
    </Suspense>
  );
}

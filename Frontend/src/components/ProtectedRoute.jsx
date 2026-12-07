import { Navigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext.jsx';
import { homeRoute } from '../utils/homeRoute.js';
import WaitingForApproval from '../pages/auth/WaitingForApproval.jsx';

export default function ProtectedRoute({ children, requiredRole }) {
  const { user, loading } = useAuth();

  if (loading) {
    return (
      <div className="min-h-screen bg-background flex items-center justify-center">
        <div className="flex items-center gap-sm text-on-surface-variant">
          <div className="w-5 h-5 border-2 border-secondary border-t-transparent rounded-full animate-spin" />
          Loading...
        </div>
      </div>
    );
  }

  if (!user) {
    return <Navigate to="/" replace />;
  }

  // The server refuses these accounts too; these screens say what to do.
  if (!user.is_verified) {
    return <Navigate to="/auth/verify-email-pending" replace />;
  }

  if (requiredRole && user.role !== requiredRole) {
    return <Navigate to={homeRoute(user.role)} replace />;
  }

  if (user.role === 'teacher' && !user.is_approved) {
    return <WaitingForApproval />;
  }

  return children;
}

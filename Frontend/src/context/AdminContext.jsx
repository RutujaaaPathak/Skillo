import { createContext, useContext, useState, useCallback } from 'react';
import { adminService } from '../services/adminService.js';

const AdminContext = createContext(null);

export function AdminProvider({ children }) {
  const [analytics, setAnalytics] = useState(null);
  const [subscriptions, setSubscriptions] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  const fetchAnalytics = useCallback(async (range) => {
    setLoading(true); setError(null);
    try { const d = await adminService.getAnalytics(range); setAnalytics(d); return d; }
    catch (err) { setError(err.message); throw err; }
    finally { setLoading(false); }
  }, []);

  const fetchSubscriptions = useCallback(async () => {
    setLoading(true); setError(null);
    try { const d = await adminService.getSubscriptions(); setSubscriptions(d); return d; }
    catch (err) { setError(err.message); throw err; }
    finally { setLoading(false); }
  }, []);

  return (
    <AdminContext.Provider value={{
      analytics,
      subscriptions,
      loading, error,
      fetchAnalytics,
      fetchSubscriptions,
    }}>
      {children}
    </AdminContext.Provider>
  );
}

export function useAdmin() {
  const ctx = useContext(AdminContext);
  if (!ctx) throw new Error('useAdmin must be used within AdminProvider');
  return ctx;
}

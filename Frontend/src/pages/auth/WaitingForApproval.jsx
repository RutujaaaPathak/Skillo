import { useState } from 'react';
import { useAuth } from '../../context/AuthContext.jsx';
import { authService } from '../../services/authService.js';

// Shown in place of the teacher pages until an admin approves the account.
export default function WaitingForApproval() {
  const { user, updateUser, logout } = useAuth();
  const [checking, setChecking] = useState(false);
  const [message, setMessage] = useState('');

  async function check() {
    setChecking(true);
    setMessage('');
    try {
      const fresh = await authService.getProfile();
      if (!fresh.is_approved) setMessage('Not approved yet.');
      updateUser(fresh);
    } catch (err) {
      setMessage(err.message || 'Could not check. Try again.');
    } finally {
      setChecking(false);
    }
  }

  return (
    <main className="min-h-screen bg-background flex items-center justify-center p-gutter">
      <div className="w-full max-w-lg bg-surface-container-lowest border border-outline-variant rounded-xl p-lg">
        <h1 className="text-headline-md font-bold text-primary mb-sm">Your account is waiting for approval</h1>
        <p className="text-on-surface-variant mb-sm">
          Teachers can see student details, so an administrator checks each new teacher account{user.college ? ` at ${user.college}` : ''}.
        </p>
        <p className="text-on-surface-variant mb-lg">
          We will email <span className="font-bold text-on-surface break-words">{user.email}</span> once you are approved. If it is urgent, ask your school office.
        </p>
        <div className="flex flex-wrap items-center gap-sm">
          <button type="button" onClick={check} disabled={checking} className="h-10 px-md rounded-lg bg-primary text-on-primary text-sm font-bold hover:opacity-90 disabled:opacity-50">
            {checking ? 'Checking...' : 'Check again'}
          </button>
          <button type="button" onClick={logout} className="h-10 px-md rounded-lg border border-outline text-primary text-sm font-bold hover:bg-surface-container-low">Log out</button>
          <p role="status" className="text-sm text-on-surface-variant">{message}</p>
        </div>
      </div>
    </main>
  );
}

export const field = 'h-10 px-sm rounded-lg border border-outline bg-surface-container-lowest text-sm disabled:opacity-60';
export const primary = 'h-10 px-md rounded-lg bg-primary text-on-primary text-sm font-bold hover:opacity-90 disabled:opacity-50';
export const secondary = 'h-10 px-md rounded-lg border border-outline text-primary text-sm font-bold hover:bg-surface-container-low disabled:opacity-50';

export const when = (iso) => (iso ? new Date(iso).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : 'Never');

// The same four groups as the server's `status` filter.
export function personStatus(u) {
  if (!u.is_active) return ['Deactivated', 'bg-error-container text-on-error-container'];
  if (!u.is_verified) return ['Email not confirmed', 'bg-secondary-fixed text-on-secondary-fixed-variant'];
  if (u.role === 'teacher' && !u.is_approved) return ['Waiting for approval', 'bg-secondary-fixed text-on-secondary-fixed-variant'];
  return ['Active', 'bg-tertiary-fixed text-on-tertiary-fixed'];
}

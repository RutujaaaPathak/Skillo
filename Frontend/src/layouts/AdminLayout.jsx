import { useEffect, useRef, useState } from 'react';
import { NavLink } from 'react-router-dom';
import { useAuth } from '../context/AuthContext.jsx';

// Only pages that work are listed.
const navItems = [
  { label: 'Today', icon: 'dashboard', path: '/admin/dashboard' },
  { label: 'People', icon: 'group', path: '/admin/people' },
  { label: 'Invite people', icon: 'upload_file', path: '/admin/bulk-invite' },
  { label: 'Institutions', icon: 'account_balance', path: '/admin/institution' },
  { label: 'Exam rules', icon: 'rule', path: '/admin/policies' },
  { label: 'Announcements', icon: 'campaign', path: '/admin/announcements' },
  { label: 'Activity', icon: 'history', path: '/admin/activity' },
];

function Icon({ name, className = '' }) {
  return <span className={`skillo-icon ${className}`} aria-hidden="true">{name}</span>;
}

export function AdminLayout({ title, subtitle, children }) {
  const { user, logout } = useAuth();
  const initials = (user?.name || 'Admin').split(/\s+/).filter(Boolean).map((w) => w[0]).join('').slice(0, 2).toUpperCase();
  // Below lg the side menu is hidden until opened from the header.
  const [menuOpen, setMenuOpen] = useState(false);
  const menuButton = useRef(null);
  const closeButton = useRef(null);

  useEffect(() => {
    if (!menuOpen) return undefined;
    const opener = menuButton.current;
    closeButton.current?.focus();
    const onKey = (e) => { if (e.key === 'Escape') setMenuOpen(false); };
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('keydown', onKey);
      opener?.focus();
    };
  }, [menuOpen]);

  return (
    <div className="min-h-screen bg-background text-on-surface">
      {menuOpen && <div className="fixed inset-0 z-40 bg-black/50 lg:hidden" onClick={() => setMenuOpen(false)} aria-hidden="true" />}
      <aside id="admin-menu" className={`${menuOpen ? 'flex' : 'hidden'} fixed left-0 top-0 z-50 h-dvh w-64 flex-col overflow-y-auto border-r border-outline-variant bg-surface lg:flex`}>
        <div className="flex items-start justify-between p-md">
          <div>
            <p className="text-2xl font-extrabold tracking-tight text-primary">Skillo</p>
            <p className="text-sm font-medium text-on-surface-variant">Administration</p>
          </div>
          <button ref={closeButton} type="button" onClick={() => setMenuOpen(false)} aria-label="Close menu" className="-mr-sm flex h-11 w-11 items-center justify-center rounded-lg text-on-surface-variant hover:bg-surface-variant lg:hidden">
            <Icon name="close" />
          </button>
        </div>
        <nav aria-label="Admin" className="mt-md flex-1 space-y-1 px-sm">
          {navItems.map((item) => (
            <NavLink
              key={item.path}
              to={item.path}
              onClick={() => setMenuOpen(false)}
              className={({ isActive }) => `flex items-center gap-sm rounded px-md py-sm ${isActive ? 'border-r-4 border-secondary bg-primary-container text-white' : 'text-on-surface-variant hover:bg-surface-variant'}`}
            >
              <Icon name={item.icon} />
              <span className="text-sm font-semibold">{item.label}</span>
            </NavLink>
          ))}
        </nav>
        <div className="border-t border-outline-variant p-md">
          <button type="button" onClick={logout} className="flex w-full items-center gap-sm rounded px-md py-sm text-sm font-semibold text-on-surface-variant hover:bg-surface-variant">
            <Icon name="logout" /> Log out
          </button>
        </div>
      </aside>

      <div className="min-h-screen lg:ml-64" inert={menuOpen}>
        <header className="sticky top-0 z-30 flex h-16 items-center justify-between border-b border-outline-variant bg-surface-bright px-md">
          <button ref={menuButton} type="button" onClick={() => setMenuOpen(true)} aria-label="Open menu" aria-expanded={menuOpen} aria-controls="admin-menu" className="-ml-sm flex h-11 w-11 items-center justify-center rounded-lg text-primary hover:bg-surface-variant lg:hidden">
            <Icon name="menu" />
          </button>
          <div className="ml-auto flex min-w-0 items-center gap-sm">
            <span className="truncate text-sm font-semibold">{user?.name}</span>
            <span aria-hidden="true" className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-primary-container text-sm font-bold text-white">{initials}</span>
          </div>
        </header>

        <main className="mx-auto max-w-[1440px] px-md py-lg lg:px-lg">
          {(title || subtitle) && (
            <div className="mb-lg">
              <h1 className="text-3xl font-extrabold leading-tight text-primary">{title}</h1>
              {subtitle && <p className="mt-xs text-on-surface-variant">{subtitle}</p>}
            </div>
          )}
          {children}
        </main>
      </div>
    </div>
  );
}

export function StatCard({ label, value, icon, tone = 'primary', sub }) {
  return (
    <div className="bento-card flex min-h-36 flex-col justify-between p-md">
      <div>
        <div className="mb-sm flex items-center justify-between">
          <span className="text-sm font-semibold text-on-surface-variant">{label}</span>
          <Icon name={icon} className={tone === 'secondary' ? 'text-secondary' : tone === 'error' ? 'text-error' : 'text-primary'} />
        </div>
        <div className="text-3xl font-extrabold text-primary">{value}</div>
      </div>
      {sub && <div className={`mt-md flex items-center text-xs font-bold ${tone === 'error' ? 'text-error' : tone === 'secondary' ? 'text-secondary' : 'text-emerald-600'}`}>{sub}</div>}
    </div>
  );
}

export function DataTable({ columns, rows, renderRow }) {
  return (
    <div className="overflow-hidden rounded-xl border border-outline-variant bg-white shadow-sm">
      <div className="overflow-x-auto custom-scrollbar">
        <table className="w-full text-left">
          <thead>
            <tr className="border-b border-outline-variant bg-surface-container-low">
              {columns.map((c) => <th key={c} className="px-md py-md text-sm font-bold text-on-surface-variant">{c}</th>)}
            </tr>
          </thead>
          <tbody className="divide-y divide-outline-variant">{rows.map(renderRow)}</tbody>
        </table>
      </div>
      <p className="border-t border-outline-variant bg-surface-container-low px-md py-sm text-xs text-on-surface-variant">{rows.length} {rows.length === 1 ? 'record' : 'records'}</p>
    </div>
  );
}

export { Icon };

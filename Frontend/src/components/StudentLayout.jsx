import { useState, useEffect, useRef } from 'react';
import { NavLink, Link } from 'react-router-dom';
import Icon from './Icon.jsx';
import NotificationPanel from './NotificationPanel.jsx';
import { useAuth } from '../context/AuthContext.jsx';
import { authService } from '../services/authService.js';

const links = [
  { to: '/student/dashboard', label: 'Dashboard', icon: 'dashboard' },
  { to: '/student/profile', label: 'My Profile', icon: 'person' },
  { to: '/student/exams', label: 'Exams', icon: 'assignment' },
  { to: '/student/classes', label: 'Classes', icon: 'groups' },
  { to: '/student/practice', label: 'Practice', icon: 'school' },
  { to: '/student/analytics/performance', label: 'Performance', icon: 'leaderboard' },
  { to: '/student/settings', label: 'Settings', icon: 'settings' },
  { to: '/student/help', label: 'Help', icon: 'help_outline' }
];

export default function StudentLayout({ title = 'Candidate Overview', children }) {
  const { user, logout } = useAuth();
  const [completion, setCompletion] = useState(null);
  const displayName = user?.name || 'Student';
  // Below lg the side menu is hidden until opened from the header.
  const [menuOpen, setMenuOpen] = useState(false);
  const menuButton = useRef(null);
  const closeButton = useRef(null);

  useEffect(() => {
    authService.getProfileCompletion()
      .then(setCompletion)
      .catch(() => setCompletion(null));
  }, []);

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
    <div className="min-h-screen bg-surface text-on-surface">
      {menuOpen && <div className="lg:hidden fixed inset-0 z-30 bg-black/50" onClick={() => setMenuOpen(false)} aria-hidden="true" />}
      <aside id="student-menu" className={`${menuOpen ? 'flex' : 'hidden'} lg:flex h-dvh w-64 fixed left-0 top-0 z-40 lg:z-auto bg-surface-container-low flex-col py-base border-r border-outline-variant overflow-y-auto`}>
        <div className="px-gutter py-md flex items-start justify-between">
          <div>
            <h1 className="text-headline-md font-bold text-primary">Skillo</h1>
            <p className="text-label-md text-on-surface-variant">Academic Portal</p>
          </div>
          <button ref={closeButton} type="button" onClick={() => setMenuOpen(false)} aria-label="Close menu" className="lg:hidden -mr-sm w-11 h-11 flex items-center justify-center rounded-lg text-on-surface-variant hover:bg-surface-container-highest">
            <Icon name="close" />
          </button>
        </div>
        {completion && (
          <Link to="/student/profile" className="mx-gutter mb-md p-sm rounded-lg bg-surface-container hover:bg-surface-container-high transition-colors block">
            <div className="flex items-center justify-between mb-xs">
              <span className="text-label-xs text-on-surface-variant font-bold">Profile</span>
              <span className={`text-label-xs font-bold ${completion.is_complete ? 'text-tertiary' : 'text-secondary'}`}>
                {completion.percentage}%
              </span>
            </div>
            <div className="h-1.5 w-full bg-surface-container-highest rounded-full overflow-hidden">
              <div
                className={`h-full rounded-full ${completion.is_complete ? 'bg-tertiary' : 'bg-secondary'}`}
                style={{ width: `${completion.percentage}%` }}
              />
            </div>
          </Link>
        )}
        <nav className="flex-1 mt-md">
          <ul className="space-y-xs">
            {links.map((link) => (
              <li key={link.to}>
                <NavLink
                  to={link.to}
                  aria-label={link.label}
                  onClick={() => setMenuOpen(false)}
                  className={({ isActive }) =>
                    `flex items-center px-gutter py-sm transition-colors focus-visible:outline-2 focus-visible:outline-secondary focus-visible:outline-offset-[-2px] ${
                      isActive
                        ? 'text-primary font-bold border-r-4 border-secondary bg-surface-container'
                        : 'text-on-surface-variant hover:bg-surface-container-highest'
                    }`
                  }
                >
                  <Icon name={link.icon} className="mr-sm" />
                  <span className="text-label-md">{link.label}</span>
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>
        <div className="px-gutter py-md mt-auto space-y-xs">
          <button
            onClick={() => { logout(); window.location.href = '/'; }}
            aria-label="Logout"
            className="w-full py-sm px-md bg-error-container text-error rounded-lg text-label-md hover:opacity-90 focus-visible:outline-2 focus-visible:outline-error flex items-center justify-center gap-xs"
          >
            <Icon name="logout" /> Logout
          </button>
        </div>
      </aside>

      <main className="lg:ml-64 min-h-screen" inert={menuOpen}>
        <header className="flex justify-between items-center w-full px-gutter h-16 bg-surface border-b border-outline-variant sticky top-0 z-10">
          <div className="flex items-center gap-xs min-w-0">
            <button ref={menuButton} type="button" onClick={() => setMenuOpen(true)} aria-label="Open menu" aria-expanded={menuOpen} aria-controls="student-menu" className="lg:hidden -ml-sm w-11 h-11 shrink-0 flex items-center justify-center rounded-lg text-primary hover:bg-surface-container-highest">
              <Icon name="menu" />
            </button>
            <h2 className="text-headline-sm font-bold text-primary truncate">{title}</h2>
          </div>
          <div className="flex items-center gap-sm sm:gap-md shrink-0">
            <div className="relative">
              <NotificationPanel />
            </div>
            <Link to="/student/help" aria-label="Help" className="rounded-full p-1 flex text-on-surface-variant hover:bg-surface-container-highest transition-colors">
              <Icon name="help_outline" />
            </Link>
            <div className="flex items-center gap-sm bg-surface-container px-sm py-xs rounded-full">
              <Icon name="account_circle" />
              <span className="hidden sm:inline text-label-md">{displayName}</span>
            </div>
          </div>
        </header>
        {children}
      </main>
    </div>
  );
}

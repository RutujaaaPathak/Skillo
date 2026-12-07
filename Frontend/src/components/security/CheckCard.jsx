import Icon from '../Icon.jsx';

const STATE_STYLE = {
  idle: { label: 'Not tested', icon: 'radio_button_unchecked', cls: 'bg-surface-container-high text-on-surface-variant' },
  done: { label: 'Done', icon: 'check_circle', cls: 'bg-tertiary-fixed text-on-tertiary-container' },
  waiting: { label: 'In progress', icon: 'pending', cls: 'bg-surface-container-high text-on-surface-variant' },
  problem: { label: 'Needs attention', icon: 'error', cls: 'bg-error-container text-on-error-container' },
};

// One check with its state, used by the security check and the device test.
export function CheckCard({ icon, title, state, label, children, className = '' }) {
  const st = STATE_STYLE[state];
  return (
    <section className={`bg-surface-container-lowest p-md rounded-xl border border-outline-variant flex flex-col gap-sm ${className}`}>
      <div className="flex items-center justify-between gap-sm">
        <h2 className="flex items-center gap-sm text-headline-sm font-bold text-on-surface">
          <Icon name={icon} className="text-primary" /> {title}
        </h2>
        <span className={`inline-flex items-center gap-xs px-sm py-xs rounded-full text-label-sm font-bold shrink-0 ${st.cls}`}>
          <Icon name={st.icon} className="text-[16px]" fill={state === 'done'} /> {label || st.label}
        </span>
      </div>
      {children}
    </section>
  );
}

export function Problem({ children }) {
  if (!children) return null;
  return <p className="text-label-md text-error flex items-start gap-xs" role="alert"><Icon name="info" className="text-[18px] shrink-0" />{children}</p>;
}

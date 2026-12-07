import { memo } from 'react';

// Material Symbols glyph, given as `name` (or as children, like the
// TeacherShell helper).
//
// The class is our own (`skillo-icon`, styled in index.css) rather than
// `material-symbols-outlined`: the Google Fonts stylesheet styles that class
// with a fixed 24px outside Tailwind's layers, which overrode every size
// utility (text-[64px], text-sm) passed in className.
function Icon({ name, children, className = '', fill = false, ariaHidden = true }) {
  return (
    <span
      className={`skillo-icon ${className}`}
      style={{ fontVariationSettings: `'FILL' ${fill ? 1 : 0}, 'wght' 300, 'GRAD' 0, 'opsz' 24` }}
      aria-hidden={ariaHidden}
    >
      {name ?? children}
    </span>
  );
}

export default memo(Icon);

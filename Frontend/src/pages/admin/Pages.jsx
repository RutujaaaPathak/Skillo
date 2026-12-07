import { secondary } from './People/people.js';

// Previous and next under a long list.
export default function Pages({ page, total, size, onPage }) {
  const pages = Math.max(1, Math.ceil(total / size));
  if (pages === 1 && page === 1) return null;
  return (
    <nav aria-label="Pages" className="mt-md flex items-center justify-center gap-md">
      <button type="button" className={secondary} disabled={page <= 1} onClick={() => onPage(Math.min(page - 1, pages))}>Previous</button>
      <span className="text-sm">Page {page} of {pages}</span>
      <button type="button" className={secondary} disabled={page >= pages} onClick={() => onPage(page + 1)}>Next</button>
    </nav>
  );
}

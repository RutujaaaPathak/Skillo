import { field } from './people.js';

// A deactivated institution is only offered to whoever already has it.
export function InstitutionSelect({ institutions, value, ...props }) {
  return (
    <select {...props} value={value ?? ''} className={`${field} w-full`}>
      <option value="">No institution</option>
      {institutions.filter((i) => i.is_active || i.id === Number(value)).map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}
    </select>
  );
}

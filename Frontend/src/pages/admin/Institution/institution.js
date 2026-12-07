export const INSTITUTION_FIELDS = [
  { name: 'name', label: 'Name', required: true, max: 255 },
  { name: 'code', label: 'Short code', required: true, max: 50, hint: 'Such as SAKEC. Invite files can use it in place of the name.' },
  { name: 'address', label: 'Address', max: 500 },
  { name: 'city', label: 'City', max: 100 },
  { name: 'state', label: 'State', max: 100 },
  { name: 'country', label: 'Country', max: 100 },
];

export const DEPARTMENT_FIELDS = [
  { name: 'name', label: 'Name', required: true, max: 255 },
  { name: 'code', label: 'Short code', required: true, max: 50, hint: 'Such as CO.' },
];

export const count = (n, one) => `${n} ${one}${n === 1 ? '' : 's'}`;

// Every word must be in the name, the code or the city.
export function matches(place, search) {
  const text = [place.name, place.code, place.city].join(' ').toLowerCase();
  return search.toLowerCase().split(/\s+/).every((w) => text.includes(w));
}

const HOME = {
  student: '/student/dashboard',
  teacher: '/teacher/',
  admin: '/admin/dashboard',
};

// Where a signed-in person starts.
export const homeRoute = (role) => HOME[role] || '/';

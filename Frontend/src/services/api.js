const BASE_URL = import.meta.env.VITE_API_URL || '/api';

let accessToken = null;
let isRefreshing = false;
let refreshPromise = null;

export function setAccessToken(token) {
  accessToken = token;
}

export function clearAccessToken() {
  accessToken = null;
}

export function getAccessToken() {
  return accessToken;
}

// A current access token, refreshing it if there is none yet (for the live
// video socket, which cannot use the request helper below).
export async function ensureAccessToken() {
  if (accessToken) return accessToken;
  try { return await attemptRefresh(); } catch { return null; }
}

export const API_BASE_URL = BASE_URL;

// Photos are saved as /uploads/..., on whichever server answers the API.
export function photoUrl(path) {
  return path?.startsWith('/uploads/') ? new URL(path, new URL(BASE_URL, window.location.href)).href : path;
}

async function attemptRefresh() {
  if (isRefreshing) {
    return refreshPromise;
  }

  isRefreshing = true;
  refreshPromise = (async () => {
    // A busy or unreachable server does not mean the person is signed out: a
    // whole class can need this in the same minute. Wait a little and try again.
    for (const wait of [1000, 3000, 8000, null]) {
      const res = await fetch(`${BASE_URL}/auth/refresh`, {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
      }).catch(() => null);
      if (res?.ok) {
        const data = await res.json();
        if (data.token) {
          accessToken = data.token;
          return data.token;
        }
        return null;
      }
      if (res && res.status !== 429 && res.status < 500) break;
      if (wait === null) {
        const err = new Error('The server is busy or cannot be reached. Try again in a minute.');
        err.status = res?.status || 503;
        throw err;
      }
      await new Promise(done => setTimeout(done, wait * (0.5 + Math.random())));
    }
    clearAccessToken();
    window.dispatchEvent(new CustomEvent('auth:logout'));
    throw new Error('Session expired. Please login again.');
  })();

  try {
    const result = await refreshPromise;
    return result;
  } finally {
    isRefreshing = false;
    refreshPromise = null;
  }
}

async function request(endpoint, options = {}) {
  const headers = {
    ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
    ...options.headers,
  };

  if (!(options.body instanceof FormData)) {
    headers['Content-Type'] = 'application/json';
  }

  let res = await fetch(`${BASE_URL}${endpoint}`, {
    ...options,
    headers,
    credentials: 'include',
  });

  if (res.status === 401 && !endpoint.startsWith('/auth/')) {
    try {
      const newToken = await attemptRefresh();
      headers.Authorization = `Bearer ${newToken}`;
      res = await fetch(`${BASE_URL}${endpoint}`, {
        ...options,
        headers,
        credentials: 'include',
      });
    } catch (e) {
      if (e.status) throw e; // busy, still signed in
      const err = new Error('Session expired. Please login again.');
      err.status = 401;
      throw err;
    }
  }

  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    let message = body.message || `Request failed (${res.status})`;
    if (Array.isArray(body.detail)) {
      message = body.detail.map((d) => d.msg).join('; ');
    } else if (typeof body.detail === 'string') {
      message = body.detail;
    }
    if (res.status >= 500) {
      console.error(`[API Error] ${res.status} ${endpoint}:`, body);
      message = 'A server error occurred. Please try again later.';
    }
    const err = new Error(message);
    err.status = res.status;
    throw err;
  }

  const text = await res.text();
  if (!text) return null;
  return JSON.parse(text, markUtc);
}

// The server keeps every time in UTC but sends most of them without a zone
// ("2026-12-06T14:30:00"), which browsers read as local time. Mark those as
// UTC so every page shows the user's own clock time.
const NAIVE_DATETIME = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?$/;
function markUtc(_key, value) {
  return typeof value === 'string' && NAIVE_DATETIME.test(value) ? `${value}Z` : value;
}

export { attemptRefresh };

// Saves a file the server sends (an Excel sheet, say) under the name the
// server gives it, falling back to `filename`.
async function download(endpoint, filename) {
  const get = () => fetch(`${BASE_URL}${endpoint}`, {
    headers: accessToken ? { Authorization: `Bearer ${accessToken}` } : {},
    credentials: 'include',
  });
  let res = await get();
  if (res.status === 401) {
    await attemptRefresh();
    res = await get();
  }
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    const err = new Error(typeof body.detail === 'string' ? body.detail : `Download failed (${res.status})`);
    err.status = res.status;
    throw err;
  }
  const named = /filename="?([^";]+)"?/.exec(res.headers.get('content-disposition') || '');
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement('a');
  a.href = url;
  a.download = named ? named[1] : filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export const api = {
  get: (url, opts) => request(url, { method: 'GET', ...opts }),
  post: (url, body, opts) => request(url, { method: 'POST', body: body instanceof FormData ? body : JSON.stringify(body), ...opts }),
  put: (url, body, opts) => request(url, { method: 'PUT', body: body instanceof FormData ? body : JSON.stringify(body), ...opts }),
  patch: (url, body, opts) => request(url, { method: 'PATCH', body: body instanceof FormData ? body : JSON.stringify(body), ...opts }),
  delete: (url, opts) => request(url, { method: 'DELETE', ...opts }),
  download,
};
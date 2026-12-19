export const API = import.meta.env.VITE_API_URL ?? (import.meta.env.PROD ? '' : 'http://localhost:8000');

export const authHeaders = (): Record<string, string> => {
  const headers: Record<string, string> = {
    Authorization: `Bearer ${localStorage.getItem('token') || ''}`,
  };
  const devBizId = localStorage.getItem('dev_business_id');
  if (devBizId) headers['X-Business-Id'] = devBizId;
  return headers;
};

export function clearDevBusinessContext() {
  localStorage.removeItem('dev_business_id');
  localStorage.removeItem('dev_business_name');
  localStorage.removeItem('dev_support_session_id');
}

export function saveAuthTokens(accessToken: string, refreshToken?: string | null, role?: string | null) {
  localStorage.setItem('token', accessToken);
  if (refreshToken) {
    localStorage.setItem('refresh_token', refreshToken);
  }
  if (role) {
    localStorage.setItem('user_role', role);
  }
}

export function clearAuthStorage() {
  localStorage.removeItem('token');
  localStorage.removeItem('refresh_token');
  localStorage.removeItem('user_role');
  clearDevBusinessContext();
}

const SKIP_REFRESH_PATHS = [
  '/api/auth/login',
  '/api/auth/google',
  '/api/auth/refresh',
  '/api/auth/register',
  '/api/auth/forgot-password',
  '/api/auth/reset-password',
  '/api/auth/logout',
];

let refreshInFlight: Promise<boolean> | null = null;

async function tryRefreshSession(): Promise<boolean> {
  const rt = localStorage.getItem('refresh_token');
  if (!rt) return false;
  if (refreshInFlight) return refreshInFlight;
  refreshInFlight = (async () => {
    try {
      const res = await fetch(API + '/api/auth/refresh', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: rt }),
      });
      if (!res.ok) return false;
      const data = await res.json();
      if (!data?.access_token) return false;
      saveAuthTokens(data.access_token, data.refresh_token, data.role);
      return true;
    } catch {
      return false;
    } finally {
      refreshInFlight = null;
    }
  })();
  return refreshInFlight;
}

function handleUnauthorizedIfProtected() {
  const publicPaths = ['/login', '/register', '/reset-password', '/accept-invitation'];
  const p = window.location.pathname;
  if (publicPaths.some((prefix) => p.startsWith(prefix))) return;
  clearAuthStorage();
  window.location.assign('/login?reason=expired');
}

export async function api<T = any>(path: string, opts: RequestInit = {}, _retried = false): Promise<T> {
  const res = await fetch(API + path, {
    ...opts,
    headers: {
      ...authHeaders(),
      'Content-Type': 'application/json',
      ...(opts.headers || {}),
    },
  });
  if (res.status === 401) {
    const canRefresh = !_retried && !SKIP_REFRESH_PATHS.some((prefix) => path.startsWith(prefix));
    if (canRefresh && (await tryRefreshSession())) {
      return api<T>(path, opts, true);
    }
    if (path === '/api/auth/me') clearAuthStorage();
    handleUnauthorizedIfProtected();
    const err = await res.json().catch(() => ({ detail: 'Your session expired. Please sign in again.' }));
    throw new Error(typeof err.detail === 'string' ? err.detail : 'Your session expired. Please sign in again.');
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'Request failed' }));
    throw new Error(typeof err.detail === 'string' ? err.detail : JSON.stringify(err.detail));
  }
  return res.json();
}

export async function openAuthBlob(path: string, filename?: string, _retried = false): Promise<void> {
  const res = await fetch(API + path, { headers: authHeaders() });
  if (res.status === 401) {
    if (!_retried && (await tryRefreshSession())) {
      return openAuthBlob(path, filename, true);
    }
    handleUnauthorizedIfProtected();
    return;
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'Download failed' }));
    throw new Error(err.detail || 'Download failed');
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  if (filename) {
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
  } else {
    window.open(url, '_blank');
  }
}

export async function downloadPostBlob(path: string, body: unknown, fallbackFilename: string, _retried = false): Promise<void> {
  const res = await fetch(API + path, {
    method: 'POST',
    headers: { ...authHeaders(), 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (res.status === 401) {
    if (!_retried && (await tryRefreshSession())) {
      return downloadPostBlob(path, body, fallbackFilename, true);
    }
    handleUnauthorizedIfProtected();
    return;
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'Backup download failed' }));
    throw new Error(typeof err.detail === 'string' ? err.detail : JSON.stringify(err.detail));
  }
  const cd = res.headers.get('Content-Disposition') || '';
  const m = cd.match(/filename="?([^"]+)"?/i);
  const filename = m?.[1] || fallbackFilename;
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

export async function fetchProtectedImageUrl(path: string): Promise<string | null> {
  const res = await fetch(API + path, { headers: authHeaders() });
  if (!res.ok) return null;
  const blob = await res.blob();
  return URL.createObjectURL(blob);
}

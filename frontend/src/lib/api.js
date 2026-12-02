let csrfToken = '';

export function setCsrfToken(token) {
  csrfToken = token || '';
}

export function apiFetch(url, options = {}) {
  const headers = new Headers(options.headers || {});
  const method = (options.method || 'GET').toUpperCase();
  if (csrfToken && ['POST', 'PUT', 'PATCH', 'DELETE'].includes(method)) {
    headers.set('X-CSRF-Token', csrfToken);
  }
  return fetch(url, {
    ...options,
    headers,
    credentials: 'include',
  });
}

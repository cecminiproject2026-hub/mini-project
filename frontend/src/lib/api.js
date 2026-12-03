export function apiFetch(url, options = {}) {
  const headers = new Headers(options.headers || {});
  return fetch(url, {
    ...options,
    headers,
    credentials: 'include',
  });
}

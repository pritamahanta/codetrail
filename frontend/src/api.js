import { RECENT_VERSION_LIMIT } from './workspace.js';

let ownerToken = '';
export function setOwnerToken(value) { ownerToken = value; }

export async function api(path, { signal, timeoutMs = 15000, ...options } = {}) {
  const timeout = AbortSignal.timeout(timeoutMs);
  const headers = new Headers(options.headers);
  if (options.body) headers.set('Content-Type', 'application/json');
  if (ownerToken && !['GET', 'HEAD', 'OPTIONS'].includes((options.method || 'GET').toUpperCase())) {
    headers.set('Authorization', `Bearer ${ownerToken}`);
  }
  let response;
  try {
    response = await fetch(`/api${path}`, {
      ...options,
      signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
      headers,
    });
  } catch (error) {
    if (signal?.aborted) throw error;
    if (timeout.aborted) throw new Error('The request timed out while waiting for the API.');
    throw new Error('Cannot reach the API. Check the service connection; local development uses port 8000.');
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = typeof data?.detail === 'string' ? data.detail : `Request failed (HTTP ${response.status}).`;
    throw new Error(detail);
  }
  if (!data) throw new Error('The API returned an unexpected response.');
  return data;
}

export const post = (path, body, options = {}) => api(path, {
  ...options, method: 'POST', ...(body === undefined ? {} : { body: JSON.stringify(body) }),
});

const storageKey = 'codetrail.snapshot';
const recentKey = 'codetrail.recentVersions';
const uuidPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
export function rememberedSnapshot() {
  try {
    const shared = new URLSearchParams(window.location.search).get('snapshot');
    if (uuidPattern.test(shared || '')) return shared;
  } catch { /* URL access is optional. */ }
  try { return localStorage.getItem(storageKey) || ''; } catch { return ''; }
}

export function rememberedVersions() {
  try {
    const value = JSON.parse(localStorage.getItem(recentKey) || '[]');
    return Array.isArray(value) ? value.filter((item) => item && uuidPattern.test(item.id)
      && typeof item.label === 'string' && typeof item.sha === 'string').slice(0, RECENT_VERSION_LIMIT) : [];
  } catch { return []; }
}

export function storeVersions(versions) {
  try { localStorage.setItem(recentKey, JSON.stringify(versions)); } catch { /* optional storage */ }
}
export function rememberSnapshot(id) {
  try { localStorage.setItem(storageKey, id); } catch { /* Storage is optional. */ }
  try {
    const url = new URL(window.location.href);
    url.searchParams.set('snapshot', id);
    window.history.replaceState(null, '', url);
  } catch { /* History updates are optional. */ }
}

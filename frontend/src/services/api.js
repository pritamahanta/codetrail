import { RECENT_VERSION_LIMIT } from '../utils/workspace.js';
import { readInvestigationStream, validateReport } from './investigationStream.js';
import { CHAT_KEY_HEADER, validChatId } from '../utils/chatSessions.js';

export const ACCOUNT_CHANGED_EVENT = 'codetrail:account-changed';
const ACCOUNT_CHANGED = 'Account session changed; refresh workspace';

let ownerToken = '';
export function setOwnerToken(value) { ownerToken = value; }

async function request(path, { signal, timeout, accountScope, ...options }) {
  const headers = new Headers(options.headers);
  if (accountScope) headers.set('X-CodeTrail-Account', accountScope);
  if (options.body) headers.set('Content-Type', 'application/json');
  if (ownerToken && !['GET', 'HEAD', 'OPTIONS'].includes((options.method || 'GET').toUpperCase())) {
    headers.set('Authorization', `Bearer ${ownerToken}`);
  }
  let response;
  try {
    response = await fetch(`/api${path}`, {
      ...options,
      credentials: 'same-origin',
      signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
      headers,
    });
  } catch (error) {
    if (signal?.aborted) throw error;
    if (timeout.aborted) throw new Error('The request timed out while waiting for the API.');
    throw new Error('Cannot reach the API. Check the service connection; local development uses port 8000.');
  }
  return response;
}

async function readJson(response) {
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = typeof data?.detail === 'string' ? data.detail : `Request failed (HTTP ${response.status}).`;
    if (response.status === 409 && detail === ACCOUNT_CHANGED && typeof window !== 'undefined') {
      window.dispatchEvent(new Event(ACCOUNT_CHANGED_EVENT));
    }
    throw new Error(detail);
  }
  if (!data) throw new Error('The API returned an unexpected response.');
  return data;
}

export async function api(path, { signal, timeoutMs = 15000, ...options } = {}) {
  return readJson(await request(path, { ...options, signal, timeout: AbortSignal.timeout(timeoutMs) }));
}

export function chatApi(path, chatKey, options = {}) {
  if (!chatKey && !validChatId(options.accountScope)) throw new Error('Sign in or use a valid browser chat key.');
  const headers = new Headers(options.headers);
  if (chatKey && !validChatId(options.accountScope)) headers.set(CHAT_KEY_HEADER, chatKey);
  return api(path, { ...options, headers });
}

export async function streamInvestigation(snapshotId, body, { signal, onProgress, chatKey, accountScope, timeoutMs = 120000 } = {}) {
  const timeout = AbortSignal.timeout(timeoutMs);
  const headers = { Accept: 'text/event-stream' };
  if (chatKey && !validChatId(accountScope)) headers[CHAT_KEY_HEADER] = chatKey;
  const response = await request(`/snapshots/${snapshotId}/investigations`, {
    method: 'POST', body: JSON.stringify(body), headers, signal, timeout, accountScope,
  });
  if (!response.ok) return readJson(response);
  // During a rolling deploy an older API may return JSON to the same POST.
  const contentType = response.headers.get('content-type') || '';
  if (contentType.includes('application/json')) {
    return validateReport(await readJson(response), snapshotId);
  }
  if (!contentType.includes('text/event-stream')) throw new Error('The API returned an unexpected investigation response.');
  try {
    return await readInvestigationStream(response.body, { snapshotId, onProgress });
  } catch (error) {
    if (signal?.aborted) throw error;
    if (timeout.aborted) throw new Error('The investigation timed out while waiting for the final report.');
    throw error;
  }
}

export const post = (path, body, options = {}) => api(path, {
  ...options, method: 'POST', ...(body === undefined ? {} : { body: JSON.stringify(body) }),
});

const storageKey = 'codetrail.snapshot';
const recentKey = 'codetrail.recentVersions';
const uuidPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
export function sharedSnapshot() {
  try {
    const shared = new URLSearchParams(window.location.search).get('snapshot');
    if (uuidPattern.test(shared || '')) return shared;
  } catch { /* URL access is optional. */ }
  return '';
}
export function rememberedSnapshot() {
  const shared = sharedSnapshot();
  if (shared) return shared;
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

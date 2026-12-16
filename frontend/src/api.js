export async function api(path, { signal, ...options } = {}) {
  const timeout = AbortSignal.timeout(15000);
  let response;
  try {
    response = await fetch(`/api${path}`, {
      ...options,
      signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
      headers: options.body ? { 'Content-Type': 'application/json' } : undefined,
    });
  } catch (error) {
    if (signal?.aborted) throw error;
    throw new Error('Cannot reach the API. Check that FastAPI is running on port 8000.');
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = typeof data?.detail === 'string' ? data.detail : `Request failed (HTTP ${response.status}).`;
    throw new Error(detail);
  }
  if (!data) throw new Error('The API returned an unexpected response.');
  return data;
}

export const post = (path, body) => api(path, {
  method: 'POST', ...(body === undefined ? {} : { body: JSON.stringify(body) }),
});

const storageKey = 'codetrail.snapshot';
export function rememberedSnapshot() {
  try { return localStorage.getItem(storageKey) || ''; } catch { return ''; }
}
export function rememberSnapshot(id) {
  try { localStorage.setItem(storageKey, id); } catch { /* Storage is optional. */ }
}

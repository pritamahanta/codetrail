import { api, post } from './api.js';
import { validChatId } from '../utils/chatSessions.js';

export function parseAccount(data) {
  if (typeof data?.enabled !== 'boolean' || (data.user !== null &&
      (!data.enabled || !validChatId(data.user?.id) || typeof data.user.email !== 'string' ||
       (data.user.name !== null && typeof data.user.name !== 'string')))) {
    throw new Error('The API returned an unexpected account response.');
  }
  return data;
}

export const accountScope = (auth) => auth.enabled ? auth.user?.id || 'guest' : '';
export const workspaceKey = (auth) => accountScope(auth) || 'browser';
export const accountAllowsWrite = (auth) => !auth.enabled || !!auth.user;

export async function loadAccount(signal) {
  return parseAccount(await api('/auth/me', { signal, cache: 'no-store', timeoutMs: 65000 }));
}

export async function signOut(scope) {
  return post('/auth/logout', undefined, { accountScope: scope });
}

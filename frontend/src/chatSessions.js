export const CHAT_KEY_STORAGE = 'codetrail.chatKey';
const VIEW_STORAGE = 'codetrail.chatView';
export const CHAT_PAGE_SIZE = 20;
export const CHAT_KEY_HEADER = 'X-CodeTrail-Chat-Key';
const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const validKey = (key) => typeof key === 'string' && /^[0-9a-f]{64}$/.test(key);
export const validChatId = (id) => typeof id === 'string' && uuid.test(id);

export function getOrCreateChatKey(storage, random) {
  const existing = storage.getItem(CHAT_KEY_STORAGE);
  if (validKey(existing)) return existing;
  if (existing !== null) throw new Error('The saved browser chat key is invalid.');
  const bytes = random.getRandomValues(new Uint8Array(32));
  const key = Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
  storage.setItem(CHAT_KEY_STORAGE, key);
  if (storage.getItem(CHAT_KEY_STORAGE) !== key) throw new Error('The browser chat key could not be saved.');
  return key;
}

export function browserChatIdentity() {
  try { return { key: getOrCreateChatKey(window.localStorage, window.crypto), error: '' }; }
  catch { return { key: '', error: 'Saved chats require working browser storage. Shared history is still available.' }; }
}

export function rememberedChatView(snapshotId, storage) {
  try {
    const item = JSON.parse((storage || window.localStorage).getItem(VIEW_STORAGE) || 'null');
    if (item?.snapshotId === snapshotId) {
      if (item.mode === 'saved' && validChatId(item.id)) return { mode: 'saved', id: item.id, title: typeof item.title === 'string' && item.title ? item.title : 'Saved chat', key: 0 };
      if (item.mode === 'draft') return { mode: 'draft', id: '', title: '', key: 0 };
    }
  } catch { /* Optional view preference, never a credential. */ }
  return { mode: 'shared', id: '', title: '', key: 0 };
}

export function rememberChatView(snapshotId, view) {
  try { window.localStorage.setItem(VIEW_STORAGE, JSON.stringify({ snapshotId, mode: view.mode, id: view.id, title: view.title })); }
  catch { /* The saved chats remain discoverable with the browser credential. */ }
}

export function chatPayload(view) {
  if (view.mode === 'draft') return { new_chat: true };
  if (view.mode === 'saved' && validChatId(view.id)) return { chat_session_id: view.id };
  throw new Error('Start a new chat before asking a question.');
}

export function checkChatResult(view, report) {
  if (!validChatId(report.chat_session_id) || (view.mode === 'saved' && report.chat_session_id !== view.id)) {
    throw new Error('The saved report does not belong to this chat. Refresh saved chats before retrying.');
  }
}

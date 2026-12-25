import test from 'node:test';
import assert from 'node:assert/strict';
import { CHAT_KEY_STORAGE, getOrCreateChatKey, chatPayload, checkChatResult, rememberedChatView } from '../src/utils/chatSessions.js';
import { api, chatApi, streamInvestigation, setOwnerToken } from '../src/services/api.js';

const id = '337d96b8-aff3-4898-bdf0-0c083c0b2898';
const snapshotId = '77594ebe-08e6-471e-b603-dcdc7a78fd10';
const report = { id, snapshot_id: snapshotId, chat_session_id: id, question: 'Question',
  created_at: '2026-12-18T10:00:00Z', status: 'answered', findings: [], proposed_changes: [],
  uncertainties: [], evidence: [], tool_events: [] };

test('browser credential is generated from random bytes and reused, not regenerated', () => {
  const values = new Map();
  const storage = { getItem: (key) => values.get(key) ?? null, setItem: (key, value) => values.set(key, value) };
  let calls = 0;
  const random = { getRandomValues(bytes) { calls++; return bytes.fill(171); } };
  const key = getOrCreateChatKey(storage, random);
  assert.equal(key, 'ab'.repeat(32));
  assert.equal(values.get(CHAT_KEY_STORAGE), key);
  assert.equal(getOrCreateChatKey(storage, random), key);
  assert.equal(calls, 1);
  values.set(CHAT_KEY_STORAGE, 'invalid');
  assert.throws(() => getOrCreateChatKey(storage, random), /invalid/);
  assert.throws(() => getOrCreateChatKey({ getItem: () => null, setItem() { throw Error('blocked'); } }, random), /blocked/);
});

test('view restore is snapshot scoped and new/existing chat payloads are distinct', () => {
  const storage = { getItem: () => JSON.stringify({ snapshotId, mode: 'saved', id, title: 'Test' }) };
  assert.equal(rememberedChatView(snapshotId, storage).id, id);
  assert.equal(rememberedChatView('other', storage).mode, 'shared');
  assert.deepEqual(chatPayload({ mode: 'draft' }), { new_chat: true });
  assert.deepEqual(chatPayload({ mode: 'saved', id }), { chat_session_id: id });
  assert.throws(() => chatPayload({ mode: 'shared' }), /Start a new chat/);
  assert.doesNotThrow(() => checkChatResult({ mode: 'saved', id }, report));
  assert.throws(() => checkChatResult({ mode: 'saved', id }, { ...report, chat_session_id: snapshotId }), /does not belong/);
  assert.throws(() => checkChatResult({ mode: 'draft' }, { ...report, chat_session_id: null }), /does not belong/);
});

test('chat credential is sent only for scoped API calls and never embedded in URLs', async (t) => {
  const original = globalThis.fetch;
  t.after(() => { globalThis.fetch = original; setOwnerToken(''); });
  const calls = [];
  const key = 'ab'.repeat(32);
  setOwnerToken('owner');
  globalThis.fetch = async (path, options) => {
    calls.push({ path, options });
    return Response.json(path.includes('/investigations') ? report : { items: [] });
  };
  await api('/workspace-config');
  await chatApi('/chat-sessions', key);
  await chatApi('/chat-sessions/' + id, key, { method: 'PATCH', body: JSON.stringify({ title: 'New name' }) });
  await streamInvestigation(snapshotId, { question: 'Question', new_chat: true }, { chatKey: key });
  assert.equal(calls[0].options.headers.get('X-CodeTrail-Chat-Key'), null);
  for (const call of calls.slice(1)) {
    assert.equal(call.options.headers.get('X-CodeTrail-Chat-Key'), key);
    assert(!call.path.includes(key));
  }
  assert.equal(calls[1].options.headers.get('Authorization'), null);
  assert.equal(calls[2].options.headers.get('Authorization'), 'Bearer owner');
  assert.equal(calls[3].options.headers.get('Accept'), 'text/event-stream');
  assert.equal(calls.length, 4);
});

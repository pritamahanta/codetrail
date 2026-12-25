import test from 'node:test';
import assert from 'node:assert/strict';
import { parseAccount, workspaceKey, accountScope, accountAllowsWrite, loadAccount, signOut } from '../src/services/auth.js';
import { chatApi, streamInvestigation } from '../src/services/api.js';

const alice = '337d96b8-aff3-4898-bdf0-0c083c0b2898';
const bob = '77594ebe-08e6-471e-b603-dcdc7a78fd10';
const user = { id: alice, email: 'alice@example.com', name: 'Alice' };
const report = { id: alice, snapshot_id: bob, chat_session_id: alice, question: 'Question',
  created_at: '2026-12-18T10:00:00Z', status: 'answered', findings: [], proposed_changes: [],
  uncertainties: [], evidence: [], tool_events: [] };

test('account identity is validated and workspace keys separate guest, browser and users', () => {
  const auth = parseAccount({ enabled: true, user });
  assert.equal(accountScope(auth), alice);
  assert.equal(accountAllowsWrite(auth), true);
  assert.notEqual(workspaceKey(auth), workspaceKey({ enabled: true, user: { ...user, id: bob } }));
  assert.equal(workspaceKey({ enabled: true, user: null }), 'guest');
  assert.equal(accountAllowsWrite({ enabled: true, user: null }), false);
  assert.equal(workspaceKey({ enabled: false, user: null }), 'browser');
  assert.equal(accountAllowsWrite({ enabled: false, user: null }), true);
  assert.throws(() => parseAccount({ enabled: true }), /unexpected/);
  assert.throws(() => parseAccount({ enabled: false, user }), /unexpected/);
  assert.throws(() => parseAccount({ enabled: true, user: { ...user, id: 'bad' } }), /unexpected/);
});

test('private account calls send the expected account and cookies, never the legacy browser key', async (t) => {
  const original = globalThis.fetch;
  t.after(() => { globalThis.fetch = original; });
  const calls = [];
  globalThis.fetch = async (path, options) => {
    calls.push({ path, options });
    return Response.json(path.includes('investigations') ? report :
      path.endsWith('/me') ? { enabled: true, user } : { ok: true, items: [] });
  };
  assert.equal((await loadAccount()).user.id, alice);
  await chatApi('/chat-sessions', '', { accountScope: alice });
  await chatApi('/chat-sessions', 'a'.repeat(64), { accountScope: alice });
  await streamInvestigation(bob, { question: 'Question', new_chat: true }, { accountScope: alice, chatKey: 'a'.repeat(64) });
  await signOut(alice);
  for (const { path, options } of calls.slice(1)) {
    const headers = new Headers(options.headers);
    assert.equal(headers.get('X-CodeTrail-Account'), alice);
    assert.equal(headers.get('X-CodeTrail-Chat-Key'), null);
    assert.equal(options.credentials, 'same-origin');
    assert(!path.includes(alice));
  }
  assert.equal(calls[0].options.cache, 'no-store');
  assert.equal(calls[0].options.headers.get('X-CodeTrail-Account'), null);
  await chatApi('/chat-sessions', 'a'.repeat(64), { accountScope: 'guest' });
  assert.equal(calls.at(-1).options.headers.get('X-CodeTrail-Chat-Key'), 'a'.repeat(64));
});

import test from 'node:test';
import assert from 'node:assert/strict';
import { availableToday, loadUsage, parseUsage } from '../src/services/usage.js';

const account = '337d96b8-aff3-4898-bdf0-0c083c0b2898';
const usage = { reset_at: '2026-12-25T00:00:00+00:00',
  analyses: { used: 1, limit: 2, remaining: 1, global_remaining: 3 },
  investigations: { used: 1, limit: 5, remaining: 4, global_remaining: 2 } };

test('usage distinguishes account remaining and shared availability', () => {
  assert.deepEqual(parseUsage(usage), usage);
  assert.equal(availableToday(usage.analyses), 1);
  assert.equal(availableToday(usage.investigations), 2);
  assert.throws(() => parseUsage({ ...usage, analyses: { ...usage.analyses, remaining: 2 } }), /Unexpected/);
  assert.throws(() => parseUsage({ ...usage, reset_at: 'bad' }), /Unexpected/);
});

test('usage reads are scoped to the signed-in account with no caching', async (t) => {
  const original = globalThis.fetch;
  t.after(() => { globalThis.fetch = original; });
  globalThis.fetch = async (path, options) => {
    assert.equal(path, '/api/auth/usage');
    assert.equal(options.headers.get('X-CodeTrail-Account'), account);
    assert.equal(options.cache, 'no-store');
    return Response.json(usage);
  };
  assert.deepEqual(await loadUsage(account), usage);
});

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { canWrite, preferredReport } from '../src/workspace.js';

test('public visitors cannot start protected work from the UI', () => {
  assert.equal(canWrite(null, true), false);
  assert.equal(canWrite({ write_access: 'read_only' }, true), false);
  assert.equal(canWrite({ write_access: 'owner' }, false), false);
  assert.equal(canWrite({ write_access: 'owner' }, true), true);
  assert.equal(canWrite({ write_access: 'open' }, false), true);
  assert.equal(canWrite({ write_access: 'public' }, false), true);
});

test('prefer an answered report to an incomplete one, with sensible fallbacks', () => {
  const incomplete = { id: 'first', status: 'limit_reached' };
  const answered = { id: 'second', status: 'answered' };
  assert.equal(preferredReport([incomplete, answered]), 'second');
  assert.equal(preferredReport([incomplete]), 'first');
  assert.equal(preferredReport([]), '');
});

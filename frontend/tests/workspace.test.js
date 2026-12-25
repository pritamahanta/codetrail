import { test } from 'node:test';
import assert from 'node:assert/strict';
import { canWrite, preferredReport, chronologicalReports, mergeRecentVersions, missingReports, RECENT_VERSION_LIMIT, panelPreference } from '../src/utils/workspace.js';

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

test('recent versions are deduplicated, bounded and update status', () => {
  const entries = Array.from({ length: RECENT_VERSION_LIMIT }, (_, i) => ({ id: String(i), label: 'repo', sha: 'abc', status: 'pending' }));
  const ready = { ...entries[5], status: 'ready' };
  const updated = mergeRecentVersions(entries, ready);
  assert.equal(updated[0], ready);
  assert.equal(updated.filter((item) => item.id === ready.id).length, 1);
  assert.equal(updated.length, RECENT_VERSION_LIMIT);
  assert.equal(mergeRecentVersions(updated, { ...ready }), updated);
  assert.equal(mergeRecentVersions(updated, { id: 'new' }).length, RECENT_VERSION_LIMIT);
});
test('transcript is chronological without mutating the API page', () => {
  const items = [{ id: 'newest' }, { id: 'oldest' }];
  assert.deepEqual(chronologicalReports(items).map((item) => item.id), ['oldest', 'newest']);
  assert.equal(items[0].id, 'newest');
});
test('cached details are not requested again', () => {
  const items = [{ id: 'a' }, { id: 'b' }];
  assert.deepEqual(missingReports(items, new Map([['a', {}]])), [items[1]]);
});

test('missing or malformed panel preferences default to open on desktop', () => {
  assert.equal(panelPreference(null), true);
  assert.equal(panelPreference('open'), true);
  assert.equal(panelPreference('unexpected'), true);
  assert.equal(panelPreference('closed'), false);
});

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { normalizeTheme, resolveTheme, workspaceShortcut } from '../src/utils/appearance.js';

test('theme defaults to system, follows preference, and respects explicit override', () => {
  assert.equal(normalizeTheme(null), 'system');
  assert.equal(normalizeTheme('invalid'), 'system');
  assert.equal(resolveTheme('system', true), 'dark');
  assert.equal(resolveTheme('system', false), 'light');
  assert.equal(resolveTheme('dark', false), 'dark');
  assert.equal(resolveTheme('light', true), 'light');
});

test('workspace shortcuts match the documented modifier and key combinations', () => {
  const event = { altKey: true, shiftKey: true };
  assert.equal(workspaceShortcut({ ...event, key: 'L' }), 'repositories');
  assert.equal(workspaceShortcut({ ...event, key: 'r' }), 'details');
  assert.equal(workspaceShortcut({ ...event, key: 'K' }), 'question');
  assert.equal(workspaceShortcut({ ...event, key: 'x' }), null);
  assert.equal(workspaceShortcut({ ...event, key: 'l', shiftKey: false }), null);
  assert.equal(workspaceShortcut({ ...event, key: 'l', ctrlKey: true }), null);
});

test('shortcuts never interrupt text editing, key repeats or composing text', () => {
  const event = { altKey: true, shiftKey: true, key: 'L' };
  assert.equal(workspaceShortcut({ ...event, target: { closest: () => ({}) } }), null);
  assert.equal(workspaceShortcut({ ...event, target: { isContentEditable: true } }), null);
  assert.equal(workspaceShortcut({ ...event, repeat: true }), null);
  assert.equal(workspaceShortcut({ ...event, isComposing: true }), null);
  assert.equal(workspaceShortcut({ ...event, defaultPrevented: true }), null);
});

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fitPanelWidths, normalizePanelWidths, resizePanel, DIVIDER_SIZE, MIN_CHAT_WIDTH } from '../src/utils/panelWidths.js';

test('invalid and out-of-range saved widths normalize safely', () => {
  assert.deepEqual(normalizePanelWidths(null), { left: 234, right: 420 });
  assert.deepEqual(normalizePanelWidths({ left: -1, right: Infinity }), { left: 190, right: 420 });
  assert.deepEqual(normalizePanelWidths({ left: 999, right: 999 }), { left: 400, right: 720 });
});

test('both dividers respect the minimum remaining chat width', () => {
  for (const viewport of [1101, 1280, 1440, 1920]) {
    const fitted = fitPanelWidths(viewport, { left: 400, right: 720 }, true, true);
    assert(fitted.left >= 190 && fitted.right >= 350);
    assert(viewport - fitted.left - fitted.right - 2 * DIVIDER_SIZE >= MIN_CHAT_WIDTH);
  }
});

test('resizing a panel freezes the other effective width and clamps the new value', () => {
  const preferred = { left: 400, right: 720 };
  const initial = fitPanelWidths(1101, preferred, true, true);
  const next = resizePanel(1101, preferred, true, true, 'left', 200);
  assert.equal(next.right, initial.right);
  assert.equal(next.left, 200);
  const enlarged = resizePanel(1101, next, true, true, 'right', 999);
  assert.equal(enlarged.left, 200);
  assert.equal(enlarged.right, 1101 - 200 - 2 * DIVIDER_SIZE - MIN_CHAT_WIDTH);
});

test('hidden panels consume no space or divider and keep their preferred width', () => {
  const preferred = { left: 300, right: 500 };
  const fitted = fitPanelWidths(900, preferred, true, false);
  assert.equal(fitted.right, 0);
  assert.equal(fitted.left, 300);
  assert.deepEqual(resizePanel(900, preferred, true, false, 'left', 250), { left: 250, right: 500 });
  assert.equal(fitPanelWidths(1400, preferred, false, false).left, 0);
});

test('collapsed rails remain visible without consuming the chat minimum', () => {
  const preferred = { left: 400, right: 720 };
  const fitted = fitPanelWidths(1101, preferred, false, true, 2);
  assert.equal(fitted.left, 0);
  assert.equal(DIVIDER_SIZE, 1);
  assert.equal(fitted.right, Math.min(720, 1101 - 2 * DIVIDER_SIZE - MIN_CHAT_WIDTH));
  const next = resizePanel(1101, preferred, false, true, 'right', 900, 2);
  assert.equal(next.left, 400);
  assert.equal(next.right, fitted.right);
});

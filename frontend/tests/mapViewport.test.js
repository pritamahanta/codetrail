import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fitMap, mapAnchor, mapScreenGeometry, mapViewBox, panMap, zoomMap, MAX_MAP_ZOOM } from '../src/utils/mapViewport.js';

test('fit shows all graph bounds and centered zoom preserves the anchor', () => {
  assert.deepEqual(mapViewBox(fitMap(), 400, 300), { x: 0, y: 0, width: 400, height: 300 });
  const zoomed = zoomMap(fitMap(), 400, 300, 2);
  assert.deepEqual(zoomed, { x: 100, y: 75, zoom: 2 });
  assert.deepEqual(mapViewBox(zoomed, 400, 300), { x: 100, y: 75, width: 200, height: 150 });
});

test('zoom around a requested graph point and constrain zoom levels', () => {
  assert.deepEqual(zoomMap(fitMap(), 400, 300, 2, { x: 0, y: 1 }), { x: 0, y: 150, zoom: 2 });
  assert.equal(zoomMap(fitMap(), 400, 300, 100).zoom, MAX_MAP_ZOOM);
  assert.deepEqual(zoomMap({ x: 90, y: 70, zoom: 2 }, 400, 300, 0.01), fitMap());
});

test('panning clamps the view to the existing graph bounds', () => {
  const view = { x: 100, y: 75, zoom: 2 };
  assert.deepEqual(panMap(view, 400, 300, 30, -20), { x: 130, y: 55, zoom: 2 });
  assert.deepEqual(panMap(view, 400, 300, 999, -999), { x: 200, y: 0, zoom: 2 });
  assert.deepEqual(panMap(fitMap(), 400, 300, 50, 50), fitMap());
});

test('pointer coordinates account for letterboxing and responsive viewport size', () => {
  const rect = { left: 10, top: 20, width: 600, height: 300 };
  const box = { x: 0, y: 0, width: 400, height: 300 };
  assert.deepEqual(mapScreenGeometry(rect, box), { scale: 1, width: 400, height: 300, left: 110, top: 20 });
  assert.deepEqual(mapAnchor(rect, box, 210, 95), { x: 0.25, y: 0.25 });
  assert.deepEqual(mapAnchor(rect, box, 0, 900), { x: 0, y: 1 });
  assert.equal(mapScreenGeometry({ ...rect, width: 0 }, box), null);
});

import test from 'node:test';
import assert from 'node:assert/strict';
import { buildCodeMap, evidenceFiles, MAP_LIMITS } from '../src/utils/codeMap.js';

const evidence = (id, label = 'E1') => ({ file_id: id, path: `${id}.ts`, evidence_id: label, source_url: 'https://github.com/example/demo/blob/commit/file.ts#L1' });
const relation = (source, target, line = 1) => ({
  source_file_id: source, source_path: `${source}.ts`, target_file_id: target,
  target_path: target ? `${target}.ts` : null, resolved: target !== null,
  line, specifier: target || 'external', source_url: `https://github.com/example/demo/blob/commit/${source}.ts#L${line}`,
});
const page = (id, items, total = items.length) => ({ file: { id, path: `${id}.ts` }, page: { items, total } });

test('groups evidence windows by real file ID', () => {
  const files = evidenceFiles([evidence('a'), evidence('a', 'E2'), evidence('b', 'E3')]);
  assert.equal(files.length, 2);
  assert.equal(files[0].evidence.length, 2);
});

test('preserves direction, merges file-pair arrows, deduplicates repeated import sites', () => {
  const first = relation('a', 'b');
  const graph = buildCodeMap([evidence('a'), evidence('b', 'E2')], [page('a', [first, relation('a', 'b', 3)]), page('b', [first, relation('b', 'a')])]);
  assert.equal(graph.nodes.length, 2);
  assert.equal(graph.edges.length, 2);
  assert.equal(graph.edges.find((e) => e.source === 'a').sites.length, 2);
  assert.match(graph.edges[0].sites[0].sourceUrl, /#L1$/);
});

test('does not invent target nodes for unresolved imports', () => {
  const graph = buildCodeMap([evidence('a')], [page('a', [relation('a', null)])]);
  assert.equal(graph.nodes.length, 1);
  assert.equal(graph.edges.length, 0);
  assert.equal(graph.unresolved, 1);
});

test('keeps map bounded and never leaves dangling arrows', () => {
  const graph = buildCodeMap([evidence('a')], [page('a', Array.from({ length: 30 }, (_, i) => relation('a', `b${i}`)))]);
  assert.equal(graph.nodes.length, MAP_LIMITS.nodes);
  assert(graph.edges.length <= MAP_LIMITS.edges);
  const ids = new Set(graph.nodes.map((node) => node.id));
  assert(graph.edges.every((edge) => ids.has(edge.source) && ids.has(edge.target)));
  assert(graph.warnings.some((text) => text.includes('omitted')));
});

test('caps unique arrows, preserves self imports and reports partial pages or failures', () => {
  const seeds = Array.from({ length: 8 }, (_, i) => evidence(`a${i}`, `E${i}`));
  const imports = Array.from({ length: 6 }, (_, i) => Array.from({ length: 6 }, (_, j) => relation(`a${i}`, `a${j}`))).flat();
  const graph = buildCodeMap(seeds, [page('a0', imports, 80), { file: { path: 'failed.ts' }, error: 'HTTP 503' }]);
  assert.equal(graph.edges.length, MAP_LIMITS.edges);
  assert(graph.edges.some((edge) => edge.source === edge.target));
  assert(graph.warnings.some((text) => text.includes('first 6')));
  assert(graph.warnings.some((text) => text.includes('36 of 80')));
  assert(graph.warnings.some((text) => text.includes('failed.ts')));
});

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { resolveSourceReference } from '../src/utils/sourceNavigation.js';
import { buildSourceLines } from '../src/utils/sourceHighlight.js';

const evidence = [
  { evidence_id: 'E1', path: 'src/main.ts', start_line: 20, end_line: 21, content: 'const text = "hi";\n// comment' },
  { evidence_id: 'E2', path: 'src/main.ts', start_line: 30, end_line: 32, content: '/* longer\n comment */\nconst x = 1;' },
  { evidence_id: 'E3', path: 'other/main.ts', start_line: 1, end_line: 1, content: 'export {};' },
];

test('exact paths resolve only within the claim citations and select the first matching window', () => {
  assert.deepEqual(resolveSourceReference('src/main.ts', evidence, ['E2', 'E1']), { evidenceId: 'E2', lineRange: null });
  assert.equal(resolveSourceReference('src/main.ts', evidence, ['E3']), null);
  assert.equal(resolveSourceReference('main.ts', evidence, ['E1', 'E3']), null);
  assert.equal(resolveSourceReference('src/main.ts\n', evidence, ['E1']), null);
});

test('explicit line references must be fully contained in one cited source window', () => {
  assert.deepEqual(resolveSourceReference('src/main.ts:31–32', evidence, ['E1', 'E2']), { evidenceId: 'E2', lineRange: { start: 31, end: 32 } });
  assert.deepEqual(resolveSourceReference('src/main.ts:20', evidence, ['E1']), { evidenceId: 'E1', lineRange: { start: 20, end: 20 } });
  for (const text of ['src/main.ts:19', 'src/main.ts:21-30', 'src/main.ts:32-31', 'src/main.ts:0', 'src/main.ts:99999999999999999999']) {
    assert.equal(resolveSourceReference(text, evidence, ['E1', 'E2']), null);
  }
  assert.equal(resolveSourceReference('src/main.ts:31', evidence, ['E1']), null);
});

test('TypeScript highlighting preserves content, multiline tokens and inclusive line numbering', () => {
  const result = buildSourceLines(evidence[1]);
  assert.equal(result.numbered, true);
  assert.deepEqual(result.lines.map(line => line.number), [30, 31, 32]);
  assert.equal(result.lines.map(line => line.tokens.map(token => token.text).join('')).join('\n'), evidence[1].content);
  assert(result.lines[0].tokens.some(token => token.classes.includes('hljs-comment')));
  assert(result.lines[1].tokens.some(token => token.classes.includes('hljs-comment')));
  assert(result.lines[2].tokens.some(token => token.classes.includes('hljs-keyword')));
});

test('trailing newline and CRLF do not create invented line numbers', () => {
  const source = { path: 'src/main.ts', content: 'const a = 1;\r\nconst b = 2;\r\n', start_line: 8, end_line: 9 };
  const result = buildSourceLines(source);
  assert.equal(result.numbered, true);
  assert.deepEqual(result.lines.map(line => line.number), [8, 9]);
  const mismatch = buildSourceLines({ ...source, start_line: 20, end_line: 25 });
  assert.equal(mismatch.numbered, false);
  assert(mismatch.lines.every(line => line.number === null));
});

test('unrecognized languages and large windows safely fall back to plain text', () => {
  const html = '<img src=x onerror=alert(1)>';
  const result = buildSourceLines({ path: 'other.txt', content: html, start_line: 1, end_line: 1 });
  assert.deepEqual(result.lines[0].tokens, [{ text: html, classes: '' }]);
  const content = 'x'.repeat(60001);
  assert.deepEqual(buildSourceLines({ path: 'large.ts', content, start_line: 1, end_line: 1 }).lines[0].tokens, [{ text: content, classes: '' }]);
});

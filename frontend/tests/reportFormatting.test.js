import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import Markdown from 'react-markdown';
import { MODEL_MARKDOWN_OPTIONS, formatAnswerForCopy } from '../src/utils/reportFormatting.js';

const render = (text) => renderToStaticMarkup(createElement(Markdown, MODEL_MARKDOWN_OPTIONS, text));

test('model Markdown preserves code, emphasis, lists and fenced code', () => {
  const html = render('**File**: `src/main.ts`\n\n- one\n- two\n\n```ts\nconst x = 1;\n```');
  assert.match(html, /<strong>File<\/strong>/);
  assert.match(html, /<code>src\/main.ts<\/code>/);
  assert.match(html, /<ul>/);
  assert.match(html, /<pre><code class="language-ts">const x = 1;/);
});

test('model HTML, links and remote images cannot create interactive elements', () => {
  const html = render('[external](https://example.com) ![remote](https://example.com/a.png)\n\n<img src=x onerror=alert(1)>\n\n<script>alert(1)</script>\n\n[unsafe](javascript:alert%281%29)');
  assert.match(html, /external/);
  assert.doesNotMatch(html, /<(?:a|img|script|iframe)\b/i);
  assert.doesNotMatch(html, /(?:href|src|onerror)=/i);
});

test('copy retains answer Markdown and only lists actual referenced source windows', () => {
  const report = {
    findings: [{ text: 'Read `main.ts`.\n```ts\nrun();\n```', evidence_ids: ['E1', 'E1', 'missing'] }],
    proposed_changes: [{ text: 'Use **X**.', evidence_ids: ['E1'] }],
    uncertainties: ['Not verified.'],
    evidence: [
      { evidence_id: 'E1', path: 'src/main.ts', start_line: 1, end_line: 2, source_url: 'https://github.com/example/repo/blob/sha/src/main.ts#L1-L2' },
      { evidence_id: 'E2', path: 'unused.ts', start_line: 3, end_line: 4, source_url: 'https://github.com/example/repo/blob/sha/unused.ts' },
    ],
  };
  const text = formatAnswerForCopy(report);
  assert.match(text, /## Findings/);
  assert.match(text, /\[E1\] \[missing unavailable\]/);
  assert.match(text, /## Suggested changes/);
  assert.match(text, /## Uncertainties/);
  assert.match(text, /\[E1\] src\/main.ts:1–2/);
  assert.doesNotMatch(text, /unused.ts/);
  assert.match(text, /\n  ```ts\n  run\(\);\n  ```/);
});

test('copy reflects incomplete reports without fabricating findings', () => {
  assert.equal(formatAnswerForCopy({ findings: [], proposed_changes: [], uncertainties: [], evidence: [] }), 'No supported findings were returned.');
});

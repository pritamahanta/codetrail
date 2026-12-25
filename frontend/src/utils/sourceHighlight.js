import { createLowlight } from 'lowlight';
import typescript from 'highlight.js/lib/languages/typescript';

const highlighter = createLowlight({ typescript });
const MAX_HIGHLIGHT_CHARS = 60_000;

function tokenLines(tree) {
  const lines = [[]];
  function walk(node, classes = []) {
    if (node.type === 'text') {
      const chunks = node.value.split('\n');
      chunks.forEach((text, index) => {
        if (index) lines.push([]);
        if (text) lines.at(-1).push({ text, classes: classes.join(' ') });
      });
    } else {
      const next = [...classes, ...(node.properties?.className || [])];
      for (const child of node.children || []) walk(child, next);
    }
  }
  walk(tree);
  return lines;
}

export function buildSourceLines(source) {
  // Normalize line endings for display only. The separate copy control retains
  // the original source content verbatim.
  const content = source.content.replace(/\r\n?/g, '\n');
  const plain = () => tokenLines({ type: 'text', value: content });
  let lines;
  if (/\.(?:ts|tsx|mts|cts)$/i.test(source.path) && content.length <= MAX_HIGHLIGHT_CHARS) {
    try {
      lines = tokenLines(highlighter.highlight('typescript', content));
      if (lines.map((line) => line.map((token) => token.text).join('')).join('\n') !== content) lines = plain();
    } catch { lines = plain(); }
  } else lines = plain();
  const count = source.end_line - source.start_line + 1;
  // A terminating newline is not an extra line in an inclusive cited interval.
  if (lines.length === count + 1 && lines.at(-1).length === 0) lines.pop();
  const numbered = Number.isSafeInteger(source.start_line) && Number.isSafeInteger(source.end_line)
    && source.start_line > 0 && count > 0 && lines.length === count;
  return {
    numbered,
    lines: lines.map((tokens, index) => ({ number: numbered ? source.start_line + index : null, tokens })),
  };
}

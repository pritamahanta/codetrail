import { useMemo } from 'react';
import { buildSourceLines } from '../../utils/sourceHighlight.js';

export default function SourceCode({ source, lineRange }) {
  const { numbered, lines } = useMemo(() => buildSourceLines(source), [source]);
  return <>
    {!numbered && <p className="muted small">Source line numbers are unavailable for this window.</p>}
    <pre className="source-code" tabIndex={0} aria-label={`Source code: ${source.path}`}
      style={{ '--source-gutter': `${Math.max(3, String(source.end_line).length) + 2}ch` }}>
      <code>{lines.map((line, index) => {
        const focused = line.number !== null && lineRange && line.number >= lineRange.start && line.number <= lineRange.end;
        return <span className={`source-line${focused ? ' source-line-focused' : ''}`} key={index} data-source-line={line.number ?? undefined}>
          {numbered && <span className="source-line-number" aria-hidden="true">{line.number}</span>}
          <span className="source-line-content">{line.tokens.map((token, i) => token.classes
            ? <span key={i} className={token.classes}>{token.text}</span> : <span key={i}>{token.text}</span>)}{!line.tokens.length ? '\u00a0' : null}</span>
        </span>;
      })}</code>
    </pre>
  </>;
}

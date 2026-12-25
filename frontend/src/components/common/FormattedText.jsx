import Markdown from 'react-markdown';
import { MODEL_MARKDOWN_OPTIONS } from '../../utils/reportFormatting.js';
import { resolveSourceReference } from '../../utils/sourceNavigation.js';

export default function FormattedText({ text, children, evidence = [], evidenceIds = [], onReference }) {
  function renderCode({ node, children, className, ...props }) {
    // Markdown fenced blocks include a trailing newline. Only inline code with
    // an exact, cited file path (and optional contained line range) is navigable.
    const match = onReference && !className && typeof children === 'string'
      ? resolveSourceReference(children, evidence, evidenceIds) : null;
    if (!match) return <code className={className} {...props}>{children}</code>;
    return <button type="button" className="source-reference" title="Open cited source" aria-label={`Open cited source ${children}`}
      onClick={() => onReference(match)}><code>{children}</code></button>;
  }
  return <div className="formatted-text">
    <Markdown {...MODEL_MARKDOWN_OPTIONS} components={{ code: renderCode }}>{text}</Markdown>
    {children}
  </div>;
}

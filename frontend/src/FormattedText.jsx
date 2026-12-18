import Markdown from 'react-markdown';
import { MODEL_MARKDOWN_OPTIONS } from './reportFormatting.js';

export default function FormattedText({ text, children }) {
  return <div className="formatted-text">
    <Markdown {...MODEL_MARKDOWN_OPTIONS}>{text}</Markdown>
    {children}
  </div>;
}

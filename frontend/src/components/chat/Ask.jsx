import { useEffect, useRef, useState } from 'react';
import { streamInvestigation } from '../../services/api.js';
import { chatPayload, checkChatResult } from '../../utils/chatSessions.js';

const examples = [
  'Which files contain the main application logic?',
  'How does the repository handle errors?',
  'What dependencies connect the main modules?',
];

export default function Ask({ snapshotId, view, chatKey, accountScope, ready, allowSemantic, onSaved, onRunningChange, onPendingChange, onProgress, showExamples, historyControls }) {
  const [question, setQuestion] = useState('');
  const [semantic, setSemantic] = useState(true);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState('');
  const pending = useRef(false);
  const controller = useRef(null);
  useEffect(() => () => controller.current?.abort(), []);

  async function submit(event) {
    event.preventDefault();
    if (pending.current || !ready) return;
    const text = question.trim().replace(/\s+/g, ' ');
    if (text.length < 3) { setError('Enter a question with at least three characters.'); return; }
    pending.current = true;
    controller.current = new AbortController();
    setRunning(true); onRunningChange(true); onPendingChange(text); setError('');
    try {
      const report = await streamInvestigation(snapshotId, {
        question: text, use_semantic: allowSemantic && semantic, ...chatPayload(view),
      }, { signal: controller.current.signal, onProgress, chatKey, accountScope });
      if (controller.current.signal.aborted) return;
      checkChatResult(view, report);
      onSaved(report);
      setQuestion('');
    } catch (error) {
      if (!controller.current.signal.aborted) setError(error.message);
    } finally {
      pending.current = false;
      if (!controller.current.signal.aborted) {
        setRunning(false); onPendingChange('');
      }
      onRunningChange(false);
    }
  }

  return <form className="composer ask" onSubmit={submit} aria-busy={running}>
    <label htmlFor="question" className="sr-only">Ask about this repository</label>
    <div className="composer-input">
      <textarea id="question" rows={2} maxLength={2000} required disabled={!ready || running}
        placeholder="Ask about a file, feature, or dependency…"
        value={question} onChange={(event) => setQuestion(event.target.value)} aria-describedby="question-help"
        onKeyDown={(event) => {
          if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
            event.preventDefault(); event.currentTarget.form.requestSubmit();
          }
        }} />
      <div className="composer-footer flex items-end justify-between gap-2.5 py-0.5 px-[3px]">
        {allowSemantic ? <details><summary>Search settings</summary>
          <label className="checkbox"><input type="checkbox" checked={semantic} disabled={!ready || running}
            onChange={(event) => setSemantic(event.target.checked)} />Use semantic search when embeddings are available</label>
        </details> : <span className="muted small">Keyword search</span>}
        <button type="submit" className="ask-submit" disabled={!ready || running}
          aria-label={running ? 'Investigating…' : 'Send question'} title={running ? 'Investigating…' : 'Send question'}>
          {running ? <span className="progress-spinner" aria-hidden="true" /> :
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor"
              strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
              <path d="M12 19V5M5 12l7-7 7 7" />
            </svg>}
        </button>
      </div>
    </div>
    {showExamples && <div className="suggestions flex gap-1.5 flex-wrap" aria-label="Suggested questions">{examples.map((example) =>
      <button className="secondary" type="button" key={example} disabled={!ready || running}
        onClick={() => setQuestion(example)}>{example}</button>)}</div>}
    {historyControls}
    <p className="muted small" id="question-help">{ready
      ? 'Avoid sensitive information. Enter to send · Shift+Enter for newline.'
      : 'Wait for repository analysis to finish before asking a question.'}</p>
    {error && <div role="alert" className="error">{error}<p className="small">Refresh saved chats and history before retrying if the response was lost. A repeated submission starts another investigation.</p></div>}
  </form>;
}

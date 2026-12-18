import { useEffect, useRef, useState } from 'react';
import { post } from './api.js';

const examples = [
  'Which files contain the main application logic?',
  'How does the repository handle errors?',
  'What dependencies connect the main modules?',
];

export default function Ask({ snapshotId, ready, allowSemantic, onSaved, onRunningChange }) {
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
    setRunning(true); onRunningChange(true); setError('');
    try {
      const report = await post(`/snapshots/${snapshotId}/investigations`, {
        question: text, use_semantic: allowSemantic && semantic,
      }, { timeoutMs: 120000, signal: controller.current.signal });
      onSaved(report);
    } catch (error) {
      if (!controller.current.signal.aborted) setError(error.message);
    } finally {
      pending.current = false;
      setRunning(false); onRunningChange(false);
    }
  }

  return <form className="ask" onSubmit={submit} aria-busy={running}>
    <label htmlFor="question">Ask about this repository</label>
    <textarea id="question" rows={3} maxLength={2000} required disabled={!ready || running}
      placeholder="How does a feature work, and where is it implemented?"
      value={question} onChange={(event) => setQuestion(event.target.value)} aria-describedby="question-help" />
    <div className="suggestions" aria-label="Suggested questions">{examples.map((example) =>
      <button className="secondary" type="button" key={example} disabled={!ready || running}
        onClick={() => setQuestion(example)}>{example}</button>)}</div>
    {allowSemantic && <details><summary>Search settings</summary>
      <label className="checkbox"><input type="checkbox" checked={semantic} disabled={!ready || running}
        onChange={(event) => setSemantic(event.target.checked)} />Use semantic search when embeddings are available</label>
    </details>}
    <p className="muted small" id="question-help">{ready
      ? allowSemantic ? 'Uses AI to investigate this fixed repository version. No code is modified.'
        : 'Public investigations use keyword search and are saved publicly. Daily limits apply.'
      : 'Wait for repository analysis to finish before asking a question.'}</p>
    <button className="ask-submit" disabled={!ready || running}>{running ? 'Investigating…' : 'Investigate'}</button>
    {running && <p role="status" className="notice">Investigating this commit. Keep this page open; the report will appear when the request finishes.</p>}
    {error && <div role="alert" className="error">{error}<p className="small">If the connection or response was lost, refresh history before retrying. A repeated submission starts another investigation.</p></div>}
  </form>;
}

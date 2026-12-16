import { useEffect, useRef, useState } from 'react';
import { post } from './api.js';

export default function Ask({ snapshotId, ready, onSaved, onRunningChange }) {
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
        question: text, use_semantic: semantic,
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
    <label htmlFor="question">Ask about this commit</label>
    <textarea id="question" rows={3} maxLength={2000} required disabled={!ready || running}
      placeholder="Where is input validated, and what happens if it is invalid?"
      value={question} onChange={(event) => setQuestion(event.target.value)} aria-describedby="question-help" />
    <label className="checkbox"><input type="checkbox" checked={semantic} disabled={!ready || running}
      onChange={(event) => setSemantic(event.target.checked)} />Use semantic search when embeddings are available</label>
    <p className="muted small" id="question-help">{ready
      ? 'Runs a new Gemini investigation and may use API quota. Answers use this snapshot; suggested changes are not applied.'
      : 'Finish indexing this snapshot before asking a question.'}</p>
    <button className="ask-submit" disabled={!ready || running}>{running ? 'Investigating…' : 'Investigate'}</button>
    {running && <p role="status" className="notice">Investigating this commit. Keep this page open; the report will appear when the request finishes.</p>}
    {error && <div role="alert" className="error">{error}<p className="small">If the connection or response was lost, refresh history before retrying. A repeated submission starts another investigation.</p></div>}
  </form>;
}

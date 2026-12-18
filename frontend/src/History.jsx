import { useEffect, useState } from 'react';
import { api } from './api.js';
import Ask from './Ask.jsx';
import CodeMap from './CodeMap.jsx';
import { preferredReport } from './workspace.js';

const statusText = (value) => value.replaceAll('_', ' ');
const dateText = (value) => new Date(value).toLocaleString();

function Report({ id }) {
  const [report, setReport] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    setReport(null); setError('');
    api(`/investigations/${id}`, { signal: controller.signal })
      .then(setReport).catch((error) => { if (!controller.signal.aborted) setError(error.message); });
    return () => controller.abort();
  }, [id]);
  if (error) return <p role="alert" className="error">{error}</p>;
  if (!report) return <p role="status">Loading report…</p>;
  const evidence = new Map(report.evidence.map((item) => [item.evidence_id, item]));
  return <article className="report">
    <div className="eyebrow">Saved investigation · {statusText(report.status)}</div>
    <h3>{report.question}</h3>
    <p className="muted">{dateText(report.created_at)} · {report.model} · {report.model_requests} model requests</p>
    {[['Findings', report.findings], ['Suggested changes', report.proposed_changes]].map(([title, claims]) =>
      claims.length > 0 && <section key={title}><h4>{title}</h4><ul>{claims.map((claim, index) =>
        <li key={index}>{claim.text}<span className="citations">{claim.evidence_ids.map((id) => {
          const item = evidence.get(id);
          return item ? <a key={id} href={`#evidence-${id}`} onClick={() => {
            const element = document.getElementById(`evidence-${id}`);
            if (element) element.open = true;
          }}>[{id}]</a> : <span key={id}>[{id}: unavailable]</span>;
        })}</span></li>)}</ul></section>)}
    {report.uncertainties.length > 0 && <section><h4>Uncertainties</h4><ul>{report.uncertainties.map((text, i) => <li key={i}>{text}</li>)}</ul></section>}
    <CodeMap snapshotId={report.snapshot_id} commitSha={report.commit_sha} evidence={report.evidence} />
    <h4>Source evidence</h4>
    {report.evidence.length === 0 && <p className="muted">No source evidence was collected.</p>}
    {report.evidence.map((item) => <details key={item.evidence_id} id={`evidence-${item.evidence_id}`}>
      <summary>{item.evidence_id} · {item.path}:{item.start_line}–{item.end_line}</summary>
      <a href={item.source_url} target="_blank" rel="noreferrer">Open exact commit on GitHub ↗</a>
      <pre><code>{item.content}</code></pre>
    </details>)}
    <details><summary>Tool activity · {report.tool_events.length} calls</summary>
      <ol>{report.tool_events.map((event, i) => <li key={i}><strong>{event.tool}</strong> · {event.ok ? 'completed' : 'failed'} · {event.duration_ms} ms
        <pre>{JSON.stringify(event.arguments, null, 2)}</pre></li>)}</ol>
    </details>
    <p className="muted">Embedding coverage at run time: {report.embedded_chunks}/{report.total_chunks} chunks. Citations identify source; verify that it supports each claim.</p>
  </article>;
}

export default function History({ snapshotId, ready, writeEnabled, allowSemantic, onRunningChange }) {
  const [offset, setOffset] = useState(0);
  const [revision, setRevision] = useState(0);
  const [page, setPage] = useState(null);
  const [error, setError] = useState('');
  const [selected, setSelected] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    setPage(null); setError('');
    api(`/snapshots/${snapshotId}/investigations?offset=${offset}&limit=10`, { signal: controller.signal })
      .then((result) => {
        if (controller.signal.aborted) return;
        setPage(result);
        setSelected((current) => current || preferredReport(result.items));
      }).catch((error) => { if (!controller.signal.aborted) setError(error.message); });
    return () => controller.abort();
  }, [snapshotId, offset, revision]);
  function showSaved(report) {
    setSelected(report.id);
    setOffset(0);
    setRevision((n) => n + 1);
  }
  return <section className="panel">
    <div className="section-heading"><h2>Investigations</h2>
      <button className="secondary" onClick={() => setRevision((n) => n + 1)}>Refresh history</button></div>
    {writeEnabled ? <Ask snapshotId={snapshotId} ready={ready} allowSemantic={allowSemantic} onSaved={showSaved} onRunningChange={onRunningChange} />
      : <p className="muted">Explore the saved questions and their source-backed answers. Starting new investigations requires owner access.</p>}
    {error && <p role="alert" className="error">{error}</p>}
    {!page && !error && <p role="status">Loading history…</p>}
    {page?.items.length === 0 && <p className="empty">No saved investigations yet.</p>}
    {page && <><div className="history-list">{page.items.map((item) =>
      <button key={item.id} className={`history-item ${selected === item.id ? 'selected' : ''}`} onClick={() => setSelected(item.id)}>
        <strong>{item.question}</strong><span>{statusText(item.status)} · {dateText(item.created_at)}</span>
      </button>)}</div>
      <nav className="pagination" aria-label="History pages">
        <button className="secondary" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 10))}>Previous</button>
        <span className="muted">Page {offset / 10 + 1}</span>
        <button className="secondary" disabled={!page.has_more} onClick={() => setOffset(offset + 10)}>Next</button>
      </nav></>}
    {selected && <Report key={selected} id={selected} />}
  </section>;
}

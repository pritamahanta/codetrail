import { useEffect, useState } from 'react';
import CodeMap from './CodeMap.jsx';

export default function Inspector({ report, item, tab, evidenceId, detailError, onTab }) {
  const [mapVisited, setMapVisited] = useState(tab === 'map');
  useEffect(() => { if (tab === 'map') setMapVisited(true); }, [tab]);
  useEffect(() => {
    if (tab !== 'sources' || !evidenceId || !report) return;
    const element = document.getElementById(`evidence-${evidenceId}`);
    if (element) {
      element.open = true;
      element.scrollIntoView({ block: 'nearest' });
    }
  }, [tab, evidenceId, report]);

  return <>
    <header className="inspector-header">
      <h2>Investigation details</h2>
      {item && <p className="selected-question" title={item.question}>{item.question}</p>}
      <nav className="inspector-tabs" aria-label="Investigation details">
        {[['map', 'Map'], ['sources', 'Sources'], ['activity', 'Activity']].map(([id, label]) =>
          <button key={id} type="button" className={tab === id ? 'tab active' : 'tab'} aria-pressed={tab === id}
            onClick={() => onTab(id)}>{label}{id === 'sources' && report ? ` (${report.evidence.length})` : ''}</button>)}
      </nav>
    </header>
    <div className="inspector-body">
      {!item && <p className="muted">Select an investigation to explore its code map and source evidence.</p>}
      {item && !report && <p className={detailError ? 'error' : 'muted'} role={detailError ? 'alert' : 'status'}>{detailError || 'Loading investigation details…'}</p>}
      {report && <>
        {(mapVisited || tab === 'map') && <div hidden={tab !== 'map'}><CodeMap snapshotId={report.snapshot_id}
          commitSha={report.commit_sha} evidence={report.evidence} onEvidenceSelect={(id) => onTab('sources', id)} /></div>}
        <section hidden={tab !== 'sources'} aria-label="Source evidence">
          {!report.evidence.length && <p className="muted">No source evidence was collected.</p>}
          {report.evidence.map((source) => <details className="source-card" key={source.evidence_id} id={`evidence-${source.evidence_id}`}>
            <summary><strong>{source.evidence_id}</strong><span>{source.path}:{source.start_line}–{source.end_line}</span></summary>
            <a className="small" href={source.source_url} target="_blank" rel="noreferrer">Open exact commit on GitHub ↗</a>
            <pre><code>{source.content}</code></pre>
          </details>)}
          <p className="muted small">Citations identify source. Verify that each source supports the associated claim.</p>
        </section>
        <section hidden={tab !== 'activity'} aria-label="Tool activity">
          <dl className="run-metadata">
            <dt>Model</dt><dd>{report.model}</dd>
            <dt>Model requests</dt><dd>{report.model_requests}</dd>
            <dt>Embedding coverage at run time</dt><dd>{report.embedded_chunks}/{report.total_chunks} chunks</dd>
            <dt>Input / output tokens</dt><dd>{report.input_tokens} / {report.output_tokens}</dd>
          </dl>
          <h3>Tool activity · {report.tool_events.length} calls</h3>
          {report.tool_events.map((event, index) => <details className="activity-card" key={index}>
            <summary><strong>{event.tool}</strong><span className="muted small">{event.ok ? 'Completed' : 'Failed'} · {event.duration_ms} ms</span></summary>
            <pre>{JSON.stringify(event.arguments, null, 2)}</pre>
          </details>)}
        </section>
      </>}
    </div>
  </>;
}

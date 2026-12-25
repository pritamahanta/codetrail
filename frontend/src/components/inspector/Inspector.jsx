import { useEffect, useState } from 'react';
import CodeMap from '../graph/CodeMap.jsx';
import CopyButton from '../common/CopyButton.jsx';
import SourceCode from './SourceCode.jsx';

export default function Inspector({ report, item, selection, detailError, onTab, visible, onClose }) {
  const { tab, evidenceId, lineRange } = selection;
  const [mapVisited, setMapVisited] = useState(Boolean(report && visible && tab === 'map'));
  useEffect(() => { if (report && visible && tab === 'map') setMapVisited(true); }, [report, visible, tab]);
  useEffect(() => {
    if (!visible || tab !== 'sources' || !evidenceId || !report) return;
    const element = document.getElementById(`evidence-${evidenceId}`);
    if (element) {
      element.open = true;
      element.scrollIntoView({ block: 'nearest' });
      if (lineRange) element.querySelector(`[data-source-line="${lineRange.start}"]`)?.scrollIntoView({ block: 'nearest' });
    }
  }, [visible, selection, report]);

  return <>
    <header className="inspector-header">
      <div className="inspector-heading flex items-center justify-between gap-2"><h2>Investigation details</h2>
        <button className="secondary panel-toggle inspector-close" type="button" aria-label="Close details"
          title="Close details" onClick={onClose}><span aria-hidden="true">×</span></button></div>
      {item && <p className="selected-question" title={item.question}>{item.question}</p>}
      <nav className="flex gap-[3px] mt-2" aria-label="Investigation details">
        {[['map', 'Map'], ['sources', 'Sources'], ['activity', 'Activity']].map(([id, label]) =>
          <button key={id} type="button" className={tab === id ? 'tab active' : 'tab'} aria-pressed={tab === id}
            onClick={() => onTab(id)}>{label}{id === 'sources' && report ? ` (${report.evidence.length})` : ''}</button>)}
      </nav>
    </header>
    <div className="inspector-body">
      {!item && <p className="muted">Select an investigation to explore its code map and source evidence.</p>}
      {item && !report && <p className={detailError ? 'error' : 'muted'} role={detailError ? 'alert' : 'status'}>{detailError || 'Loading investigation details…'}</p>}
      {report && <>
        {(mapVisited || (visible && tab === 'map')) && <div hidden={tab !== 'map'}><CodeMap snapshotId={report.snapshot_id}
          commitSha={report.commit_sha} evidence={report.evidence} onEvidenceSelect={(id) => onTab('sources', id)} /></div>}
        <section hidden={tab !== 'sources'} aria-label="Source evidence">
          {!report.evidence.length && <p className="muted">No source evidence was collected.</p>}
          {report.evidence.map((source) => <details className={`source-card${evidenceId === source.evidence_id ? ' selected-source' : ''}`} key={source.evidence_id} id={`evidence-${source.evidence_id}`}>
            <summary><strong>{source.evidence_id}</strong><span>{source.path}:{source.start_line}–{source.end_line}</span></summary>
            <div className="source-actions flex flex-wrap items-center gap-y-1.5 gap-x-2.5 mt-2">
              <a className="small" href={source.source_url} target="_blank" rel="noreferrer">Open exact commit on GitHub ↗</a>
              <CopyButton label="Copy source" text={source.content} />
            </div>
            {visible && tab === 'sources' && <SourceCode source={source} lineRange={evidenceId === source.evidence_id ? lineRange : null} />}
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

import { useEffect, useRef, useState } from 'react';
import { api, chatApi } from '../../services/api.js';
import Ask from './Ask.jsx';
import LiveProgress from './LiveProgress.jsx';
import { initialProgress, reduceProgress } from '../../services/investigationStream.js';
import Inspector from '../inspector/Inspector.jsx';
import FormattedText from '../common/FormattedText.jsx';
import CopyButton from '../common/CopyButton.jsx';
import { formatAnswerForCopy } from '../../utils/reportFormatting.js';
import { PanelRail } from '../layout/ResizeHandle.jsx';
import { chronologicalReports, HISTORY_PAGE_SIZE, missingReports, preferredReport } from '../../utils/workspace.js';

const statusText = (value) => value.replaceAll('_', ' ');
const dateText = (value) => new Date(value).toLocaleString();
const CACHE_LIMIT = 30;

function QuestionAnswer({ item, report, selected, detailError, onSelect }) {
  return <article className="max-w-[780px] mx-auto mt-0 mb-6 flex flex-col gap-4">
    <div className="flex flex-col items-end gap-[5px]">
      <div className="text-[11px] text-ui-muted flex gap-2 flex-wrap justify-end">Question <time dateTime={item.created_at}>{dateText(item.created_at)}</time></div>
      <div className="question-bubble max-w-[90%] bg-ui-accent-subtle py-[11px] px-3.5 rounded-[12px_12px_3px_12px] wrap-anywhere">{item.question}</div>
    </div>
    <div className={`flex items-start gap-2.5 ${selected ? 'active-answer' : ''}`}>
      <span className="assistant-avatar" aria-hidden="true">{'{ }'}</span>
      <div className="answer-content">
        <div className="flex items-center gap-2 mb-2 flex-wrap"><strong>CodeTrail</strong><span className={`badge ${item.status}`}>{statusText(item.status)}</span></div>
        {!report && !detailError && <p className="muted" role="status">Loading answer…</p>}
        {detailError && <p className="error small" role="alert">{detailError} Use Refresh to retry.</p>}
        {report && <>
          {!report.findings.length && !report.proposed_changes.length && <p className="muted">No supported findings were returned.</p>}
          {[['Findings', report.findings], ['Suggested changes', report.proposed_changes]].map(([title, claims]) =>
            claims.length > 0 && <section className="answer-section" key={title}>
              {title !== 'Findings' && <h4>{title}</h4>}
              <ul>{claims.map((claim, index) => <li key={index}><FormattedText text={claim.text} evidence={report.evidence} evidenceIds={claim.evidence_ids}
                onReference={({ evidenceId, lineRange }) => onSelect(item.id, 'sources', evidenceId, lineRange)}>
                <span className="citations">{claim.evidence_ids.map((id) => report.evidence.some((entry) => entry.evidence_id === id)
                  ? <button key={id} type="button" className="citation-link" onClick={() => onSelect(item.id, 'sources', id)} aria-label={`View source evidence ${id}`}>{id}</button>
                  : <span key={id} className="muted">{id} unavailable</span>)}</span>
              </FormattedText></li>)}</ul>
            </section>)}
          {report.uncertainties.length > 0 && <details className="answer-uncertainties"><summary>Uncertainties ({report.uncertainties.length})</summary>
            <ul>{report.uncertainties.map((value, index) => <li key={index}><FormattedText text={value} /></li>)}</ul></details>}
          <div className="answer-actions flex gap-1.5 flex-wrap mt-3.5">
            <CopyButton label="Copy answer" text={formatAnswerForCopy(report)} />
            <button type="button" className="secondary" onClick={() => onSelect(item.id, 'map')}>{selected ? 'Selected map' : 'Show code map'}</button>
            <button type="button" className="secondary" onClick={() => onSelect(item.id, 'sources')}>{report.evidence.length} sources</button>
          </div>
        </>}
      </div>
    </div>
  </article>;
}

export default function History({ snapshotId, view, chatKey, accountScope, signInRequired, onSignIn, onSavedReport, onNewChat, canStartChat, ready, writeEnabled, allowSemantic, onRunningChange, inspectorOpen, setInspectorOpen, compactInspector, inspectorToggle, panelWidths, onResizeInspector }) {
  const [offset, setOffset] = useState(0);
  const [revision, setRevision] = useState(0);
  const [page, setPage] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [detailErrors, setDetailErrors] = useState({});
  const [reports, setReports] = useState(() => new Map());
  const [selection, setSelection] = useState({ id: '', tab: 'map', evidenceId: '' });
  const [pendingQuestion, setPendingQuestion] = useState('');
  const [progress, setProgress] = useState(initialProgress);
  const cache = useRef(new Map());
  const transcript = useRef(null);
  const inspector = useRef(null);
  const followBottom = useRef(true);

  function cacheReport(report) {
    cache.current.delete(report.id);
    cache.current.set(report.id, report);
    while (cache.current.size > CACHE_LIMIT) cache.current.delete(cache.current.keys().next().value);
  }

  useEffect(() => {
    if (view.mode === 'draft') {
      setPage({ items: [], has_more: false }); setLoading(false); setError(''); setDetailErrors({});
      return;
    }
    const controller = new AbortController();
    setLoading(true); setError(''); setDetailErrors({});
    async function load() {
      try {
        const scoped = view.mode === 'saved';
        const base = `/snapshots/${snapshotId}/investigations?offset=${offset}&limit=${HISTORY_PAGE_SIZE}`;
        const fetchHistory = (path) => scoped ? chatApi(path, chatKey, { signal: controller.signal, accountScope })
          : api(path, { signal: controller.signal, accountScope });
        const result = await fetchHistory(base + (scoped ? `&chat_session_id=${encodeURIComponent(view.id)}` : ''));
        if (controller.signal.aborted) return;
        // Touch visible cached reports so newly loaded details cannot evict them.
        for (const item of result.items) {
          const cached = cache.current.get(item.id);
          if (cached) cacheReport(cached);
        }
        setPage(result);
        setSelection((current) => result.items.some((item) => item.id === current.id)
          ? current : { id: preferredReport(result.items), tab: 'map', evidenceId: '' });
        const results = await Promise.all(missingReports(result.items, cache.current).map(async (item) => {
          try {
            const detail = await fetchHistory(`/investigations/${item.id}`);
            if (detail.id !== item.id || detail.snapshot_id !== snapshotId
              || (scoped ? detail.chat_session_id !== view.id : detail.chat_session_id != null)) {
              throw new Error('Report does not match this conversation.');
            }
            return { detail };
          } catch (error) { return { id: item.id, error: error.message }; }
        }));
        if (controller.signal.aborted) return;
        const failures = {};
        for (const result of results) {
          if (result.detail) cacheReport(result.detail);
          else failures[result.id] = result.error;
        }
        setReports(new Map(cache.current));
        setDetailErrors(failures);
      } catch (error) { if (!controller.signal.aborted) setError(error.message); }
      finally { if (!controller.signal.aborted) setLoading(false); }
    }
    load();
    return () => controller.abort();
  }, [snapshotId, view.mode, view.id, chatKey, accountScope, offset, revision]);

  useEffect(() => {
    if (transcript.current && followBottom.current && (offset === 0 || pendingQuestion)) {
      transcript.current.scrollTop = transcript.current.scrollHeight;
    }
  }, [page, reports, pendingQuestion, offset, progress]);

  function changePage(next) {
    followBottom.current = next === 0;
    setOffset(next);
    if (transcript.current && next !== 0) transcript.current.scrollTop = 0;
  }

  function selectReport(id, tab = 'map', evidenceId = '', lineRange = null) {
    setSelection({ id, tab, evidenceId, lineRange });
    setInspectorOpen(true);
    if (compactInspector) {
      requestAnimationFrame(() => inspector.current?.scrollIntoView({ block: 'start', behavior: 'smooth' }));
    }
  }

  function showSaved(report) {
    cacheReport(report);
    setReports(new Map(cache.current));
    // Show the POST response immediately, without a duplicate detail request.
    const summary = { id: report.id, question: report.question, status: report.status, created_at: report.created_at };
    setPage((current) => ({
      items: [summary, ...(offset === 0 ? (current?.items || []).filter((item) => item.id !== report.id) : [])].slice(0, HISTORY_PAGE_SIZE),
      has_more: offset !== 0 || !!current?.has_more || (current?.items.length || 0) >= HISTORY_PAGE_SIZE,
    }));
    setSelection({ id: report.id, tab: 'map', evidenceId: '' });
    // Respect the user's collapsed layout when a new answer arrives.
    followBottom.current = true;
    setOffset(0); setRevision((n) => n + 1);
    onSavedReport(report);
  }

  const selectedReport = reports.get(selection.id);
  const selectedItem = page?.items.find((item) => item.id === selection.id);
  const controlsDisabled = loading || !!pendingQuestion;
  const emptyDraft = view.mode === 'draft' && page?.items.length === 0 && !pendingQuestion && !error;
  const historyControls = <div className="history-controls flex flex-wrap items-center justify-between gap-y-1 gap-x-2.5">
    <span className="muted small">{view.mode === 'shared' ? 'Shared history' : view.mode === 'draft' ? 'New chat' : view.title} · Independent questions</span>
    <nav className="flex flex-wrap items-center gap-1 ml-auto" aria-label="Investigation history" aria-busy={loading}>
      {page && (page.has_more || offset > 0) && <>
        <button className="history-action" type="button" disabled={!page.has_more || controlsDisabled}
          onClick={() => changePage(offset + HISTORY_PAGE_SIZE)}>Older</button>
        <span className="muted small">{offset === 0 ? 'Latest' : `Page ${offset / HISTORY_PAGE_SIZE + 1}`}</span>
        <button className="history-action" type="button" disabled={offset === 0 || controlsDisabled}
          onClick={() => changePage(Math.max(0, offset - HISTORY_PAGE_SIZE))}>Newer</button>
      </>}
      <button className="history-action history-refresh" type="button" aria-label="Refresh history" title="Refresh history"
        disabled={controlsDisabled || view.mode === 'draft'} onClick={() => setRevision((n) => n + 1)}>↻</button>
    </nav>
  </div>;
  return <div className={`investigation-layout ${inspectorOpen ? '' : 'inspector-closed'}`}>
    <section className={`chat-panel flex flex-col min-h-0 min-w-0 bg-ui-surface ${emptyDraft ? 'empty-draft' : ''}`} aria-label="Investigation conversation">
      <h1 className="sr-only">Investigations</h1>
      <div className="chat-thread" ref={transcript} onScroll={(event) => {
        const element = event.currentTarget;
        followBottom.current = element.scrollHeight - element.scrollTop - element.clientHeight < 80;
      }}>
        {error && <p role="alert" className="error">{error}</p>}
        {loading && !page && <p role="status" className="muted">Loading investigations…</p>}
        {page?.items.length === 0 && !pendingQuestion && <div className="thread-empty min-h-[200px] flex flex-col justify-center items-center text-center gap-2.5">
          <span className="assistant-avatar" aria-hidden="true">{'{ }'}</span>
          <h2>{view.mode === 'shared' ? 'No shared investigations yet' : ready ? 'What would you like to understand?' : 'Preparing the repository'}</h2>
          <p className="muted">{view.mode === 'shared' ? 'Start a new chat to investigate this repository.' : ready ? 'Choose a suggested question or ask about a feature, module, or import relationship.' : 'Questions become available after source analysis finishes.'}</p>
        </div>}
        {chronologicalReports(page?.items || []).map((item) => <QuestionAnswer key={item.id} item={item} report={reports.get(item.id)}
          selected={selection.id === item.id && inspectorOpen} detailError={detailErrors[item.id]} onSelect={selectReport} />)}
        {pendingQuestion && <article className="max-w-[780px] mx-auto mt-0 mb-6 flex flex-col gap-4">
          <div className="flex flex-col items-end gap-[5px]"><div className="question-bubble max-w-[90%] bg-ui-accent-subtle py-[11px] px-3.5 rounded-[12px_12px_3px_12px] wrap-anywhere">{pendingQuestion}</div></div>
          <div className="flex items-start gap-2.5"><span className="assistant-avatar" aria-hidden="true">{'{ }'}</span>
            <div className="answer-content"><strong>CodeTrail</strong><LiveProgress progress={progress} /></div></div>
        </article>}
      </div>
      {writeEnabled && view.mode !== 'shared' ? <Ask snapshotId={snapshotId} view={view} chatKey={chatKey} accountScope={accountScope} ready={ready} allowSemantic={allowSemantic} onSaved={showSaved}
        showExamples={!page?.items.length && !pendingQuestion} onRunningChange={onRunningChange} historyControls={historyControls}
        onProgress={(name, payload) => setProgress((current) => reduceProgress(current, name, payload))}
        onPendingChange={(value) => { if (value) { followBottom.current = true; } setProgress(initialProgress()); setPendingQuestion(value); }} />
        : <div className="read-only-composer muted small">{historyControls}
          <p>{signInRequired ? 'Sign in to start a private investigation.' : view.mode === 'shared' ? 'Shared repository history is read-only here.' : 'Chat submission is unavailable.'}</p>
          {signInRequired && <button className="secondary" type="button" onClick={onSignIn}>Sign in with Google</button>}
          {view.mode === 'shared' && canStartChat && <button className="secondary" type="button" onClick={onNewChat}>Start a new chat</button>}</div>}
    </section>
    {!compactInspector && <PanelRail side="right" open={inspectorOpen} toggleRef={inspectorToggle}
      onToggle={() => setInspectorOpen((value) => !value)}
      value={panelWidths.right} max={panelWidths.rightMax} controls="investigation-inspector" onResize={onResizeInspector} />}
    <aside className="inspector-panel bg-ui-inspector-surface min-w-0 overflow-y-auto" id="investigation-inspector" ref={inspector} aria-label="Investigation details" hidden={!inspectorOpen}>
      <Inspector key={selection.id || 'empty'} report={selectedReport} item={selectedItem} selection={selection}
        detailError={detailErrors[selection.id]} visible={inspectorOpen}
        onClose={() => { setInspectorOpen(false); inspectorToggle.current?.focus(); }}
        onTab={(tab, evidenceId = '') => setSelection((current) => ({ ...current, tab, evidenceId, lineRange: null }))} />
    </aside>
  </div>;
}

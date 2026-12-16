import { useEffect, useState } from 'react';
import { api, post, rememberedSnapshot, rememberSnapshot, setOwnerToken } from './api.js';
import History from './History.jsx';

export default function App() {
  const [url, setUrl] = useState('');
  const [snapshotInput, setSnapshotInput] = useState(rememberedSnapshot);
  const [activeId, setActiveId] = useState(rememberedSnapshot);
  const [snapshot, setSnapshot] = useState(null);
  const [repository, setRepository] = useState(null);
  const [revision, setRevision] = useState(0);
  const [busy, setBusy] = useState('');
  const [investigating, setInvestigating] = useState(false);
  const locked = !!busy || investigating;
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [tokenInput, setTokenInput] = useState('');
  const [ownerSet, setOwnerSet] = useState(false);

  useEffect(() => {
    setSnapshot(null); setRepository(null); setError('');
    if (!activeId) return;
    const controller = new AbortController();
    let timer;
    async function refresh() {
      try {
        const current = await api(`/snapshots/${encodeURIComponent(activeId)}`, { signal: controller.signal });
        const repo = await api(`/repositories/${current.repository_id}`, { signal: controller.signal });
        if (controller.signal.aborted) return;
        setSnapshot(current); setRepository(repo); rememberSnapshot(current.id);
        if (current.status === 'pending' || current.status === 'indexing') timer = setTimeout(refresh, 3000);
      } catch (error) { if (!controller.signal.aborted) setError(error.message); }
    }
    refresh();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [activeId, revision]);

  async function connect(event) {
    event.preventDefault(); setBusy('connect'); setError(''); setNotice('');
    try {
      const repo = await post('/repositories', { url: url.trim() });
      const current = await post(`/repositories/${repo.id}/snapshots`);
      setSnapshotInput(current.id); setActiveId(current.id); setRevision((n) => n + 1);
      setNotice('Snapshot opened. Start indexing if it is not ready yet.');
    } catch (error) { setError(error.message); }
    finally { setBusy(''); }
  }

  function reopen(event) {
    event.preventDefault(); setNotice('');
    setActiveId(snapshotInput.trim()); setRevision((n) => n + 1);
  }

  async function index() {
    setBusy('index'); setError(''); setNotice('');
    try {
      const job = await post(`/snapshots/${snapshot.id}/index`);
      setNotice(job.status === 'ready' ? 'This snapshot is already indexed.' : 'Indexing queued. Keep the Celery worker running.');
      setRevision((n) => n + 1);
    } catch (error) { setError(error.message); }
    finally { setBusy(''); }
  }

  return <>
    <header className="topbar"><a className="brand" href="/">CodeTrail<span> / repository workspace</span></a>
      <a href={import.meta.env.DEV ? 'http://127.0.0.1:8000/docs' : '/docs'} target="_blank" rel="noreferrer">API docs ↗</a></header>
    <main>
      <div className="intro"><div className="eyebrow">Follow the source</div><h1>A workspace for understanding code.</h1>
        <p>Open a commit snapshot, follow its indexing status, and revisit investigations with source evidence.</p></div>
      <div className="workspace">
        <aside className="panel connection">
          <h2>Open a repository</h2><p className="muted">Connect a public GitHub repository at its default-branch commit.</p>
          <form onSubmit={connect}><label htmlFor="repository">GitHub URL</label>
            <input id="repository" type="url" required placeholder="https://github.com/owner/repository" value={url} onChange={(e) => setUrl(e.target.value)} disabled={locked} />
            <button disabled={locked}>{busy === 'connect' ? 'Connecting…' : 'Connect repository'}</button></form>
          <div className="divider" />
          <form onSubmit={reopen}><label htmlFor="snapshot">Or reopen a snapshot</label>
            <input id="snapshot" required placeholder="Snapshot UUID" value={snapshotInput} onChange={(e) => setSnapshotInput(e.target.value)} disabled={locked} />
            <button className="secondary" disabled={locked}>Open snapshot</button></form>
          <p className="muted small">TypeScript .ts files are supported. Connecting does not run Gemini or generate embeddings.</p>
          <details><summary>Owner access</summary><form onSubmit={(event) => {
            event.preventDefault(); setOwnerToken(tokenInput.trim()); setOwnerSet(true); setTokenInput('');
          }}>
            <label htmlFor="owner-token">Owner token</label>
            <input id="owner-token" type="password" autoComplete="off" required value={tokenInput}
              disabled={locked} onChange={(event) => setTokenInput(event.target.value)} />
            <button className="secondary" disabled={locked}>Use token</button>
          </form>
          <p className="muted small">{ownerSet ? 'Token set for this tab; the server checks it on write requests.' : 'Hosted writes require the owner token. Reads stay public. Local development may not need a token.'}</p>
          {ownerSet && <button className="secondary" disabled={locked} onClick={() => {
            setOwnerToken(''); setOwnerSet(false);
          }}>Clear token</button>}</details>
        </aside>
        <div className="content">
          {error && <p role="alert" className="error">{error}</p>}
          {notice && <p role="status" className="notice">{notice}</p>}
          {!activeId && <section className="panel empty"><h2>Your code, at a known commit.</h2><p>Connect a repository or reopen an existing snapshot to begin.</p></section>}
          {activeId && !snapshot && !error && <p role="status">Opening snapshot…</p>}
          {activeId && <button className="secondary refresh" disabled={locked} onClick={() => setRevision((n) => n + 1)}>Refresh snapshot</button>}
          {snapshot && <><section className="panel">
            <div className="section-heading"><h2>{repository.owner}/{repository.name}</h2><span className={`badge ${snapshot.status}`}>{snapshot.status}</span></div>
            <dl><dt>Commit</dt><dd><a href={`https://github.com/${repository.owner}/${repository.name}/tree/${snapshot.commit_sha}`} target="_blank" rel="noreferrer"><code>{snapshot.commit_sha}</code></a></dd>
              <dt>Snapshot ID</dt><dd><code>{snapshot.id}</code></dd></dl>
            {snapshot.error && <p className="error">{snapshot.error}</p>}
            {snapshot.status !== 'ready' && <button disabled={locked || snapshot.status === 'indexing'} onClick={index}>{busy === 'index' ? 'Queuing…' : snapshot.status === 'indexing' ? 'Indexing…' : snapshot.status === 'failed' ? 'Retry indexing' : 'Start indexing'}</button>}
            <p className="muted small">{snapshot.status === 'ready' ? 'Source indexing is ready. This does not mean all embeddings are complete.' : 'Indexing requires PostgreSQL, Redis, and the Celery worker. Status refreshes every three seconds.'}</p>
          </section><History key={snapshot.id} snapshotId={snapshot.id} ready={snapshot.status === 'ready' && !busy} onRunningChange={setInvestigating} /></>}
        </div>
      </div>
    </main>
  </>;
}

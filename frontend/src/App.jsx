import { useEffect, useState } from 'react';
import { api, post, rememberedSnapshot, rememberSnapshot, setOwnerToken } from './api.js';
import History from './History.jsx';
import { canWrite } from './workspace.js';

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
  const [config, setConfig] = useState(null);
  const [configError, setConfigError] = useState('');
  const writeEnabled = canWrite(config, ownerSet);
  const anonymousPublic = config?.write_access === 'public' && !ownerSet;

  useEffect(() => {
    const controller = new AbortController();
    api('/workspace-config', { signal: controller.signal }).then(setConfig)
      .catch((error) => { if (!controller.signal.aborted) setConfigError(error.message); });
    return () => controller.abort();
  }, []);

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
    event.preventDefault();
    if (locked || !writeEnabled) return;
    setBusy('connect'); setError(''); setNotice('');
    try {
      const repo = await post('/repositories', { url: url.trim() });
      const current = await post(`/repositories/${repo.id}/snapshots`);
      setSnapshotInput(current.id); setActiveId(current.id); setRevision((n) => n + 1);
      if (current.status === 'ready') {
        setNotice('Repository ready. You can ask questions or explore saved reports.');
      } else if (current.status === 'indexing') {
        setNotice('Repository analysis is already running.');
      } else {
        await post(`/snapshots/${current.id}/index`);
        setNotice('Repository analysis has been queued. Progress updates automatically.');
        setRevision((n) => n + 1);
      }
    } catch (error) { setError(error.message); }
    finally { setBusy(''); }
  }

  function reopen(event) {
    event.preventDefault(); setNotice('');
    setActiveId(snapshotInput.trim()); setRevision((n) => n + 1);
  }

  function openDemo() {
    if (!config?.demo_snapshot_id || locked) return;
    setNotice('');
    setSnapshotInput(config.demo_snapshot_id);
    setActiveId(config.demo_snapshot_id);
    setRevision((n) => n + 1);
  }

  async function index() {
    if (!writeEnabled || locked || !snapshot || snapshot.status === 'indexing') return;
    setBusy('index'); setError(''); setNotice('');
    try {
      const job = await post(`/snapshots/${snapshot.id}/index`);
      setNotice(job.status === 'ready' ? 'This repository version is already analyzed.' : 'Repository analysis queued. Progress updates automatically.');
      setRevision((n) => n + 1);
    } catch (error) { setError(error.message); }
    finally { setBusy(''); }
  }

  return <>
    <header className="topbar"><a className="brand" href="/">CodeTrail</a>
      <a href={import.meta.env.DEV ? 'http://127.0.0.1:8000/docs' : '/docs'} target="_blank" rel="noreferrer">API docs ↗</a></header>
    <main>
      <div className="intro"><h1>Understand a GitHub repository.</h1>
        <p>Investigate code, trace imports, and explore answers backed by source evidence.</p></div>
      <div className="workspace">
        <aside className="panel connection">
          {config?.demo_snapshot_id && <div className="demo-entry">
            <h2>Explore the demo</h2>
            <p>Browse a real analyzed repository, saved answers and interactive code maps. No token needed.</p>
            <button disabled={locked} onClick={openDemo}>Open demo repository</button>
          </div>}
          {!config && !configError && <p role="status" className="muted">Loading workspace settings…</p>}
          {configError && <p className="error" role="alert">Could not load workspace settings. Refresh this page to try again.</p>}
          {writeEnabled && <><h2>Analyze a repository</h2><p className="muted">Connect a public GitHub repository. CodeTrail supports TypeScript (.ts) source.</p>
          {anonymousPublic && <p className="muted small">Free public access has daily limits. Repositories, questions and saved answers are public; do not submit private information.</p>}
          <form onSubmit={connect}><label htmlFor="repository">GitHub URL</label>
            <input id="repository" type="url" required placeholder="https://github.com/owner/repository" value={url} onChange={(e) => setUrl(e.target.value)} disabled={locked} />
            <button disabled={locked}>{busy === 'connect' ? 'Preparing repository…' : 'Analyze repository'}</button></form></>}
          <details><summary>Reopen an analyzed version</summary>
          <form onSubmit={reopen}><label htmlFor="snapshot">Snapshot ID</label>
            <input id="snapshot" required placeholder="Snapshot UUID" value={snapshotInput} onChange={(e) => setSnapshotInput(e.target.value)} disabled={locked} />
            <button className="secondary" disabled={locked}>Open repository version</button></form></details>
          {['owner', 'public'].includes(config?.write_access) && <details><summary>Owner settings</summary>
            <p className="muted small">{config.write_access === 'public' ? 'Owner access bypasses public-use quotas and enables semantic retrieval.' : 'New analyses and AI investigations require owner access to protect API quota. Saved results are public.'}</p>
            <form onSubmit={(event) => {
            event.preventDefault(); setOwnerToken(tokenInput.trim()); setOwnerSet(true); setTokenInput('');
          }}>
            <label htmlFor="owner-token">Owner token</label>
            <input id="owner-token" type="password" autoComplete="off" required value={tokenInput}
              disabled={locked} onChange={(event) => setTokenInput(event.target.value)} />
            <button className="secondary" disabled={locked}>Enable owner controls</button>
          </form>
          {ownerSet && <p className="muted small">Token entered for this page. The server validates it when you start an analysis or investigation.</p>}
          {ownerSet && <button className="secondary" disabled={locked} onClick={() => {
            setOwnerToken(''); setOwnerSet(false);
          }}>Clear token</button>}</details>}
          {config?.write_access === 'read_only' && <p className="muted small">This deployment is read-only. You can explore existing reports.</p>}
        </aside>
        <div className="content">
          {error && <p role="alert" className="error">{error}</p>}
          {notice && <p role="status" className="notice">{notice}</p>}
          {!activeId && <section className="panel empty"><h2>Explore source-backed answers</h2><p>{config?.demo_snapshot_id ? 'Open the demo to see how CodeTrail investigates code and links findings to exact source lines.' : writeEnabled ? 'Analyze a public TypeScript repository or reopen a saved version to begin.' : 'Reopen a saved repository version to explore its investigations.'}</p></section>}
          {activeId && !snapshot && !error && <p role="status">Opening repository version…</p>}
          {activeId && <button className="secondary refresh" disabled={locked} onClick={() => setRevision((n) => n + 1)}>Refresh status</button>}
          {snapshot && <><section className="panel">
            <div className="section-heading"><h2>{repository.owner}/{repository.name}</h2><span className={`badge ${snapshot.status}`}>{snapshot.status}</span></div>
            <details><summary>Repository version details</summary>
              <p className="muted small">A snapshot is a fixed version of the repository at the Git commit below.</p>
              <dl><dt>Commit</dt><dd><a href={`https://github.com/${repository.owner}/${repository.name}/tree/${snapshot.commit_sha}`} target="_blank" rel="noreferrer"><code>{snapshot.commit_sha}</code></a></dd>
                <dt>Snapshot ID</dt><dd><code>{snapshot.id}</code></dd></dl>
            </details>
            {snapshot.error && <p className="error">{snapshot.error}</p>}
            {writeEnabled && snapshot.status !== 'ready' && <button disabled={locked || snapshot.status === 'indexing'} onClick={index}>{busy === 'index' ? 'Queuing…' : snapshot.status === 'indexing' ? 'Analyzing…' : snapshot.status === 'failed' ? 'Retry analysis' : 'Start analysis'}</button>}
            <p className="muted small">{snapshot.status === 'ready' ? 'Source code is ready to explore.' : 'Repository analysis status refreshes automatically while pending or running.'}</p>
          </section><History key={snapshot.id} snapshotId={snapshot.id} ready={snapshot.status === 'ready' && !busy} writeEnabled={writeEnabled} allowSemantic={!anonymousPublic} onRunningChange={setInvestigating} /></>}
        </div>
      </div>
    </main>
  </>;
}

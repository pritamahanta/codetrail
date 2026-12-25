import { useCallback, useEffect, useRef, useState } from 'react';
import { api, chatApi, post, rememberedSnapshot, sharedSnapshot, rememberSnapshot, rememberedVersions, storeVersions, setOwnerToken } from './services/api.js';
import History from './components/chat/History.jsx';
import ChatSidebar from './components/chat/ChatSidebar.jsx';
import { browserChatIdentity, rememberedChatView, rememberChatView } from './utils/chatSessions.js';
import { useChatSessions } from './hooks/useChatSessions.js';
import AppearanceMenu from './components/layout/AppearanceMenu.jsx';
import AccountGate from './components/auth/AccountGate.jsx';
import AccountMenu from './components/auth/AccountMenu.jsx';
import { accountScope, accountAllowsWrite } from './services/auth.js';
import { workspaceShortcut } from './utils/appearance.js';
import { usePanelVisibility } from './hooks/usePanelVisibility.js';
import { usePanelWidths } from './hooks/usePanelWidths.js';
import { PanelRail } from './components/layout/ResizeHandle.jsx';
import { DIVIDER_SIZE } from './utils/panelWidths.js';
import { canWrite, mergeRecentVersions } from './utils/workspace.js';

const statusLabel = { pending: 'Queued', indexing: 'Analyzing', ready: 'Ready', failed: 'Failed' };

export default function App() {
  return <AccountGate Workspace={Workspace} />;
}

function Workspace({ auth, theme, setTheme, onLogin, onLogout, loginError }) {
  const scope = accountScope(auth);
  const account = !!auth.user;
  const signInRequired = auth.enabled && !account;
  const [url, setUrl] = useState('');
  const [snapshotInput, setSnapshotInput] = useState(account ? sharedSnapshot : rememberedSnapshot);
  const [activeId, setActiveId] = useState(account ? sharedSnapshot : rememberedSnapshot);
  const [identity] = useState(() => account ? { key: '', error: '' } : browserChatIdentity());
  const [view, setView] = useState(() => account ? { mode: 'shared', id: '', title: '', key: 0 } : rememberedChatView(rememberedSnapshot()));
  const chats = useChatSessions(identity.key, scope);
  const [recent, setRecent] = useState(() => account ? [] : rememberedVersions());
  const [loaded, setLoaded] = useState(null);
  const snapshot = loaded?.snapshot.id === activeId ? loaded.snapshot : null;
  const repository = snapshot ? loaded.repository : null;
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
  const [sidebarOpen, setSidebarOpen, compactSidebar, setCompactSidebarOpen] = usePanelVisibility('repositories', '(max-width: 760px)', !activeId);
  const [inspectorOpen, setInspectorOpen, compactInspector] = usePanelVisibility('details', '(max-width: 1100px)');
  const sidebarToggle = useRef(null);
  const inspectorToggle = useRef(null);
  const [panelWidths, resizePanel] = usePanelWidths(
    sidebarOpen && !compactSidebar, !!snapshot && inspectorOpen && !compactInspector,
    Number(!compactSidebar) + Number(!!snapshot && !compactInspector));
  const writeEnabled = canWrite(config, ownerSet) && accountAllowsWrite(auth);
  const anonymousPublic = !ownerSet && (config?.write_access === 'public' || (auth.enabled && config?.write_access === 'open'));
  const canStartChat = !!snapshot && writeEnabled && chats.ready;
  const currentChat = chats.items.find((item) => item.id === view.id);
  const displayView = currentChat ? { ...view, title: currentChat.title } : view;
  useEffect(() => { if (activeId && !account) rememberChatView(activeId, view); }, [activeId, view, account]);

  const toggleRepositories = useCallback(() => {
    if (sidebarOpen && document.getElementById('repository-sidebar')?.contains(document.activeElement)) sidebarToggle.current?.focus();
    setSidebarOpen(!sidebarOpen);
    if (!sidebarOpen && compactSidebar) requestAnimationFrame(() =>
      document.getElementById('repository-sidebar')?.scrollIntoView({ block: 'start' }));
  }, [sidebarOpen, setSidebarOpen, compactSidebar]);

  const toggleDetails = useCallback(() => {
    if (inspectorOpen && document.getElementById('investigation-inspector')?.contains(document.activeElement)) inspectorToggle.current?.focus();
    setInspectorOpen(!inspectorOpen);
    if (!inspectorOpen && compactInspector) requestAnimationFrame(() =>
      document.getElementById('investigation-inspector')?.scrollIntoView({ block: 'start' }));
  }, [inspectorOpen, compactInspector, setInspectorOpen]);

  useEffect(() => {
    function keydown(event) {
      const action = workspaceShortcut(event);
      if (action === 'repositories') {
        event.preventDefault(); toggleRepositories();
      } else if (action === 'details' && snapshot) {
        event.preventDefault(); toggleDetails();
      } else if (action === 'question') {
        const input = document.getElementById('question');
        if (input && !input.disabled) { event.preventDefault(); input.focus(); }
      }
    }
    window.addEventListener('keydown', keydown);
    return () => window.removeEventListener('keydown', keydown);
  }, [toggleRepositories, toggleDetails, snapshot]);


  useEffect(() => {
    const controller = new AbortController();
    api('/workspace-config', { signal: controller.signal }).then(setConfig)
      .catch((error) => { if (!controller.signal.aborted) setConfigError(error.message); });
    return () => controller.abort();
  }, []);

  useEffect(() => { if (!account) storeVersions(recent); }, [recent, account]);

  useEffect(() => {
    setError('');
    if (!activeId) return;
    const controller = new AbortController();
    let timer;
    async function refresh() {
      try {
        const current = await api(`/snapshots/${encodeURIComponent(activeId)}`, { signal: controller.signal });
        const repo = await api(`/repositories/${current.repository_id}`, { signal: controller.signal });
        if (controller.signal.aborted) return;
        setLoaded({ snapshot: current, repository: repo });
        setRecent((items) => mergeRecentVersions(items, {
          id: current.id, label: `${repo.owner}/${repo.name}`, sha: current.commit_sha, status: current.status,
        }));
        if (!account) rememberSnapshot(current.id);
        if (current.status === 'pending' || current.status === 'indexing') timer = setTimeout(refresh, 3000);
      } catch (error) { if (!controller.signal.aborted) setError(error.message); }
    }
    refresh();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [activeId, revision, account]);

  function switchView(mode, chat = null) {
    setView((previous) => ({ mode, id: chat?.id || '', title: chat?.title || '', key: previous.key + 1 }));
    setCompactSidebarOpen(false);
  }

  function openVersion(id, mode = writeEnabled ? 'draft' : 'shared', chat = null) {
    if (!id) return;
    switchView(mode, chat);
    setSnapshotInput(id);
    if (id !== activeId || !snapshot) {
      setActiveId(id);
      setRevision((n) => n + 1);
    }
    setCompactSidebarOpen(false);
    if (window.matchMedia('(max-width: 760px)').matches) {
      sidebarToggle.current?.focus();
    }
    setNotice('');
  }

  async function connect(event) {
    event.preventDefault();
    if (locked || !writeEnabled) return;
    setBusy('connect'); setError(''); setNotice('');
    try {
      const repo = await post('/repositories', { url: url.trim() }, { accountScope: scope });
      const current = await post(`/repositories/${repo.id}/snapshots`, undefined, { accountScope: scope });
      openVersion(current.id);
      if (current.status === 'ready' || current.status === 'indexing') {
        setNotice(current.status === 'ready' ? 'Repository ready.' : 'Repository analysis is already running.');
      } else {
        await post(`/snapshots/${current.id}/index`, undefined, { accountScope: scope });
        setNotice('Repository analysis queued.');
        setRevision((n) => n + 1);
      }
      setUrl('');
    } catch (error) { setError(error.message); }
    finally { setBusy(''); }
  }

  async function index() {
    if (!writeEnabled || locked || !snapshot || snapshot.status === 'indexing') return;
    setBusy('index'); setError(''); setNotice('');
    try {
      const job = await post(`/snapshots/${snapshot.id}/index`, undefined, { accountScope: scope });
      setNotice(job.status === 'ready' ? 'Repository ready.' : 'Repository analysis queued.');
      setRevision((n) => n + 1);
    } catch (error) { setError(error.message); }
    finally { setBusy(''); }
  }

  function openDemo() {
    if (locked || !config?.demo_snapshot_id) return;
    openVersion(config.demo_snapshot_id, 'shared');
  }

  function startChat() {
    if (!canStartChat || locked) return;
    switchView('draft');
    requestAnimationFrame(() => document.getElementById('question')?.focus());
  }

  function openChat(chat) {
    if (locked) return;
    openVersion(chat.snapshot_id, 'saved', chat);
  }

  function reportSaved(report) {
    setView((previous) => previous.mode === 'draft' ? {
      ...previous, mode: 'saved', id: report.chat_session_id,
      title: report.question.length <= 120 ? report.question : report.question.slice(0, 119) + '…',
    } : previous);
    chats.refresh(true);
  }

  async function renameChat(chat, title) {
    if (locked || !writeEnabled) return;
    setBusy('rename');
    try {
      const renamed = await chatApi(`/chat-sessions/${chat.id}`, identity.key, {
        method: 'PATCH', body: JSON.stringify({ title }), accountScope: scope,
      });
      setView((previous) => previous.id === renamed.id ? { ...previous, title: renamed.title } : previous);
      chats.refresh();
    } finally { setBusy(''); }
  }

  return <div className="app-shell h-dvh flex flex-col overflow-hidden">
    {compactSidebar && <button type="button" className="secondary compact-panel-toggle side-left" ref={sidebarToggle}
      aria-expanded={sidebarOpen} aria-controls="repository-sidebar"
      title={sidebarOpen ? 'Hide repositories' : 'Show repositories'}
      aria-label={sidebarOpen ? 'Hide repositories' : 'Show repositories'}
      onClick={toggleRepositories}><span className={`rail-chevron ${sidebarOpen ? 'points-left' : 'points-right'}`} aria-hidden="true" /></button>}
    {snapshot && compactInspector && <button type="button" className="secondary compact-panel-toggle side-right" ref={inspectorToggle}
      aria-expanded={inspectorOpen} aria-controls="investigation-inspector"
      title={inspectorOpen ? 'Hide details' : 'Show details'} aria-label={inspectorOpen ? 'Hide details' : 'Show details'}
      onClick={toggleDetails}><span className={`rail-chevron ${inspectorOpen ? 'points-right' : 'points-left'}`} aria-hidden="true" /></button>}

    <div className={`workspace ${sidebarOpen ? 'sidebar-open' : 'sidebar-closed'}`}
      style={{ '--left-width': `${panelWidths.left}px`, '--right-width': `${panelWidths.right}px`, '--rail-size': `${DIVIDER_SIZE}px` }}>
      <aside id="repository-sidebar" className="connection" aria-label="Repositories" hidden={!sidebarOpen}>
        <div className="sidebar-brand flex items-center min-w-0">
          <a className="brand" href="/" aria-label="CodeTrail home"><span className="brand-mark" aria-hidden="true">{'{ }'}</span>CodeTrail</a>
        </div>
        <button type="button" className={`secondary new-chat-button ${view.mode === 'draft' ? 'current' : ''}`}
          disabled={!canStartChat || locked} onClick={startChat}>
          <span className="new-chat-icon" aria-hidden="true">＋</span> New chat
        </button>
        <div className="sidebar-scroll flex flex-col gap-4 flex-1 min-h-0 overflow-y-auto [scrollbar-width:thin]">
          <details className="repository-group" open={!snapshot}>
            <summary className="sidebar-group-summary">
              <span className="repository-icon" aria-hidden="true">{'{ }'}</span>
              <span className="repository-summary-text grid flex-1 min-w-0 gap-px">
                <strong>{snapshot ? repository.name : 'Repositories'}</strong>
                {snapshot && <small>{snapshot.commit_sha.slice(0, 7)} · {statusLabel[snapshot.status] || snapshot.status}</small>}
              </span>
              <span className="disclosure-chevron" aria-hidden="true">›</span>
            </summary>
            {snapshot && <div className="current-version">
              <a className="current-repository-link" href={`https://github.com/${repository.owner}/${repository.name}/tree/${snapshot.commit_sha}`}
                target="_blank" rel="noreferrer" title="Open this commit on GitHub">{repository.owner}/{repository.name} <span aria-hidden="true">↗</span></a>
              <div className="flex gap-1.5 items-center flex-wrap">
                <span className="commit-label" title={snapshot.commit_sha}>{snapshot.commit_sha.slice(0, 7)}</span>
                <span className={`badge ${snapshot.status}`}>{statusLabel[snapshot.status] || snapshot.status}</span>
              </div>
            </div>}
            <div className="sidebar-main flex flex-col gap-2.5 p-2">
              {signInRequired && <p className="muted small sidebar-note">Sign in to analyze a repository.</p>}
              {!config && !configError && <p className="muted small" role="status">Loading settings…</p>}
              {configError && <p className="error small" role="alert">Could not load settings. Refresh the page.</p>}
              {writeEnabled && <form onSubmit={connect} className="repo-form">
                <label htmlFor="repository">Public GitHub URL (.ts)</label>
                <input id="repository" type="url" required placeholder="https://github.com/owner/repo"
                  value={url} onChange={(e) => setUrl(e.target.value)} disabled={locked} />
                <button disabled={locked}>{busy === 'connect' ? 'Preparing…' : '+ Analyze repository'}</button>
              </form>}
              {config?.demo_snapshot_id && <button type="button" className="secondary demo-button" disabled={locked} onClick={openDemo}>
                Explore demo <span aria-hidden="true">↗</span>
              </button>}
              {anonymousPublic && <p className="muted small sidebar-note">Public access depends on service availability. Source and shared history are public. TypeScript (.ts) only.</p>}
              <div className="flex justify-between items-center mt-3.5"><h2 className="sidebar-heading">Recent versions</h2>
                <span className="muted small" title="Saved in this browser">{recent.length}</span></div>
              <nav aria-label="Recently opened repository versions" className="flex flex-col gap-1">
                {!recent.length && <p className="muted small">Analyzed repositories will appear here.</p>}
                {recent.map((version) => <button key={version.id} type="button" disabled={locked}
                  className={`recent-version ${version.id === activeId ? 'current' : ''}`}
                  aria-current={version.id === activeId ? 'true' : undefined} onClick={() => openVersion(version.id)}>
                  <strong>{version.label}</strong>
                  <span><code>{version.sha.slice(0, 7)}</code> · {statusLabel[version.status] || version.status}</span>
                </button>)}
              </nav>
              <details><summary>Open by snapshot ID</summary>
                <form onSubmit={(event) => { event.preventDefault(); if (!locked) openVersion(snapshotInput.trim()); }}>
                  <label htmlFor="snapshot">Repository version ID</label>
                  <input id="snapshot" required placeholder="Snapshot UUID" value={snapshotInput}
                    onChange={(e) => setSnapshotInput(e.target.value)} disabled={locked} />
                  <button className="secondary" disabled={locked}>Open version</button>
                </form>
              </details>
              {snapshot && <details><summary>Version details</summary>
                <dl><dt>Commit</dt><dd><a href={`https://github.com/${repository.owner}/${repository.name}/tree/${snapshot.commit_sha}`} target="_blank" rel="noreferrer"><code>{snapshot.commit_sha}</code></a></dd>
                  <dt>Snapshot ID</dt><dd><code>{snapshot.id}</code></dd></dl>
              </details>}
            </div>
          </details>
          <ChatSidebar chats={chats} activeId={activeId} view={displayView} recent={recent}
            canRename={writeEnabled} locked={locked} identityError={identity.error}
            onOpen={openChat} onShared={() => { if (!locked) switchView('shared'); }} onRename={renameChat} />
        </div>
        <details className="settings-group">
          <summary className="sidebar-group-summary"><span className="settings-icon" aria-hidden="true">⚙</span>
            <strong>Settings</strong><span className="disclosure-chevron" aria-hidden="true">›</span></summary>
          <div className="sidebar-settings px-2 pb-1.5 pt-0">
            {!signInRequired && ['owner', 'public'].includes(config?.write_access) && <details>
              <summary>Owner settings {ownerSet && <span className="owner-label">Token entered</span>}</summary>
              <p className="muted small">{config.write_access === 'public' ? 'Bypass public quotas and enable semantic retrieval.' : 'Owner access enables analyses and investigations; chat ownership is still enforced.'}</p>
              <form onSubmit={(event) => {
                event.preventDefault();
                const value = tokenInput.trim();
                if (!value || locked) return;
                setOwnerToken(value); setOwnerSet(true); setTokenInput('');
              }}>
                <label htmlFor="owner-token">Owner token</label>
                <input id="owner-token" type="password" autoComplete="off" required value={tokenInput}
                  disabled={locked} onChange={(event) => setTokenInput(event.target.value)} />
                <button className="secondary" disabled={locked}>Enable owner controls</button>
              </form>
              {ownerSet && <p className="muted small">Token is validated by the server on protected requests and is kept only for this page.</p>}
              {ownerSet && <button className="secondary" disabled={locked} onClick={() => {
                setOwnerToken(''); setOwnerSet(false);
              }}>Clear token</button>}
            </details>}
            {config?.write_access === 'read_only' && <p className="muted small">Read-only deployment.</p>}
            <AppearanceMenu theme={theme} onThemeChange={setTheme} />
            <p className="muted small chat-storage-note">{account ? 'Your chats are saved to your account.' : auth.enabled
              ? 'Old browser chats remain accessible here. Sign in to create account chats.' : 'Clearing browser site data removes access to your saved chats.'}</p>
            <a className="sidebar-docs-link" href={import.meta.env.DEV ? 'http://127.0.0.1:8000/docs' : '/docs'}
              target="_blank" rel="noreferrer"><span aria-hidden="true" className="sidebar-docs-icon">{'{ }'}</span>API documentation <span className="external-arrow" aria-hidden="true">↗</span></a>
          </div>
        </details>
        <AccountMenu auth={auth} onLogin={onLogin} onLogout={onLogout} error={loginError}
          showUsage={['open', 'public'].includes(config?.write_access)} ownerSet={ownerSet} locked={locked} />
      </aside>
      {!compactSidebar && <PanelRail side="left" open={sidebarOpen} toggleRef={sidebarToggle}
        onToggle={toggleRepositories}
        value={panelWidths.left} max={panelWidths.leftMax} controls="repository-sidebar"
        onResize={(value) => resizePanel('left', value)} />}

      <main className="workspace-main flex flex-col min-h-0 min-w-0 overflow-hidden">
        {(error || notice || (snapshot && snapshot.status !== 'ready')) && <div className="workspace-notices">
          {error && <p role="alert" className="error">{error}</p>}
          {notice && <p role="status" className="notice">{notice}</p>}
          {snapshot && snapshot.status !== 'ready' && <div className="flex gap-2.5 items-center flex-wrap text-[12px]">
            <span>{snapshot.error || 'Waiting for repository analysis. Status updates automatically.'}</span>
            {writeEnabled && snapshot.status !== 'indexing' && <button className="secondary" disabled={locked} onClick={index}>
              {busy === 'index' ? 'Queuing…' : snapshot.status === 'failed' ? 'Retry analysis' : 'Start analysis'}
            </button>}
            <button className="secondary" disabled={locked} onClick={() => setRevision((n) => n + 1)}>Refresh</button>
          </div>}
        </div>}
        {!activeId && <div className="welcome m-auto p-[30px] max-w-[480px] text-center flex flex-col items-center gap-4">
          <div className="welcome-mark">{'{ }'}</div>
          <h1>Explore a codebase.</h1>
          <p>Ask questions about a public TypeScript repository. Follow the evidence from each answer into its source and imports.</p>
          {signInRequired && <button onClick={onLogin}>Sign in with Google</button>}
          {config?.demo_snapshot_id && <button className={signInRequired ? 'secondary' : undefined} onClick={openDemo} disabled={locked}>Explore a demo investigation</button>}
          {!sidebarOpen && <button className="secondary" onClick={toggleRepositories}>Open repositories</button>}
        </div>}
        {activeId && !snapshot && !error && <div className="welcome m-auto p-[30px] max-w-[480px] text-center flex flex-col items-center gap-4" role="status">Opening repository version…</div>}
        {activeId && !snapshot && error && <div className="welcome m-auto p-[30px] max-w-[480px] text-center flex flex-col items-center gap-4"><button className="secondary" onClick={() => setRevision((n) => n + 1)}>Retry opening version</button></div>}
        {snapshot && <History key={`${snapshot.id}:${view.key}`} snapshotId={snapshot.id} view={displayView} chatKey={identity.key} accountScope={scope} signInRequired={signInRequired} onSignIn={onLogin}
          onSavedReport={reportSaved} onNewChat={startChat} canStartChat={canStartChat && !locked}
          ready={snapshot.status === 'ready' && !busy && chats.ready}
          writeEnabled={writeEnabled} allowSemantic={!anonymousPublic} onRunningChange={setInvestigating}
          inspectorOpen={inspectorOpen} setInspectorOpen={setInspectorOpen} compactInspector={compactInspector}
          inspectorToggle={inspectorToggle} panelWidths={panelWidths} onResizeInspector={(value) => resizePanel('right', value)} />}
      </main>
    </div>
  </div>;
}

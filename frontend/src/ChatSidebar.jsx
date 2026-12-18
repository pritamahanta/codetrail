import { useState } from 'react';
import { CHAT_PAGE_SIZE } from './chatSessions.js';

export default function ChatSidebar({ chats, activeId, view, recent, canStart, canRename, locked, identityError,
  onNew, onOpen, onShared, onRename }) {
  const [editing, setEditing] = useState('');
  const [title, setTitle] = useState('');
  const [renameError, setRenameError] = useState('');

  async function saveTitle(event, chat) {
    event.preventDefault();
    if (locked || !title.trim()) return;
    setRenameError('');
    try { await onRename(chat, title.trim()); setEditing(''); }
    catch (error) { setRenameError(error.message); }
  }

  return <section className="saved-chats" aria-label="Saved chats">
    <button type="button" className="secondary new-chat-button" disabled={!canStart || locked} onClick={onNew}>
      <span aria-hidden="true">＋</span> New chat
    </button>
    <div className="saved-chats-heading">
      <h2 className="sidebar-heading">Chats</h2>
      <button type="button" className="history-action history-refresh" title="Refresh saved chats" aria-label="Refresh saved chats"
        disabled={locked || chats.loading || !!identityError} onClick={() => chats.refresh(true)}>↻</button>
    </div>
    {identityError && <p className="muted small">{identityError}</p>}
    {chats.error && <p className="error small" role="alert">{chats.error}</p>}
    {chats.loading && !chats.items.length && <p className="muted small" role="status">Loading chats…</p>}
    {view.mode === 'draft' && activeId && <div className="draft-chat">New chat <span className="muted small">Draft</span></div>}
    <nav className="chat-list" aria-label="Saved conversations">
      {!chats.items.length && !chats.loading && !chats.error && !identityError && <p className="muted small">Your saved chats will appear here.</p>}
      {chats.items.map((chat) => {
        const selected = view.mode === 'saved' && view.id === chat.id;
        const repo = recent.find((item) => item.id === chat.snapshot_id);
        return <div className={`chat-list-item ${selected ? 'current' : ''}`} key={chat.id}>
          {editing === chat.id ? <form className="rename-chat" onSubmit={(event) => saveTitle(event, chat)}>
            <label className="sr-only" htmlFor={`rename-${chat.id}`}>Chat title</label>
            <input id={`rename-${chat.id}`} value={title} required maxLength={120} autoFocus disabled={locked}
              onChange={(event) => setTitle(event.target.value)} onKeyDown={(event) => { if (event.key === 'Escape' && !locked) setEditing(''); }} />
            <div className="rename-actions"><button type="submit" disabled={locked || !title.trim()}>Save</button>
              <button type="button" className="secondary" disabled={locked} onClick={() => setEditing('')}>Cancel</button></div>
            {renameError && <p className="error small" role="alert">{renameError}</p>}
          </form> : <>
            <button className="chat-open" type="button" aria-current={selected ? 'true' : undefined} disabled={locked}
              title={chat.title} onClick={() => { setEditing(''); onOpen(chat); }}>
              <span className="chat-row-icon" aria-hidden="true" />
              <span className="chat-row-text"><strong>{chat.title}</strong>{repo && <small>{repo.label} · {repo.sha.slice(0, 7)}</small>}</span>
            </button>
            {canRename && <button type="button" className="chat-rename" disabled={locked} aria-label={`Rename chat: ${chat.title}`}
              title="Rename chat" onClick={() => { setEditing(chat.id); setTitle(chat.title); setRenameError(''); }}>✎</button>}
          </>}
        </div>;
      })}
    </nav>
    {(chats.hasMore || chats.offset > 0) && <div className="saved-chat-pages">
      <button className="history-action" disabled={locked || chats.loading || chats.offset === 0} onClick={chats.newer}>Newer</button>
      <span className="muted small">Page {chats.offset / CHAT_PAGE_SIZE + 1}</span>
      <button className="history-action" disabled={locked || chats.loading || !chats.hasMore} onClick={chats.older}>Older</button>
    </div>}
    {!identityError && <p className="muted small chat-storage-note">Chats are linked to this browser. Clearing site data removes access.</p>}
    {activeId && <button type="button" className={`shared-history-link ${view.mode === 'shared' ? 'current' : ''}`}
      disabled={locked} onClick={onShared}>Shared repository history</button>}
  </section>;
}

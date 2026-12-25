import { useState } from 'react';
import AccountUsage from './AccountUsage.jsx';

export default function AccountMenu({ auth, onLogin, onLogout, error, showUsage, ownerSet, locked }) {
  const [open, setOpen] = useState(false);
  if (!auth.enabled) return null;
  const user = auth.user;
  return <div className="account-menu">
    {error && <p className="error small" role="alert">{error}</p>}
    {user ? <details onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary className="account-summary">
        <span className="grid place-items-center size-[29px] flex-[0_0_29px] rounded-full bg-ui-accent-tint text-ui-primary font-semibold" aria-hidden="true">{(user.name || user.email).trim().slice(0, 1).toUpperCase() || 'U'}</span>
        <span className="account-label min-w-0 flex-1 flex flex-col leading-[1.4]"><strong>{user.name || user.email}</strong><small>{user.email}</small></span>
        <span className="disclosure-chevron" aria-hidden="true">›</span>
      </summary>
      {open && showUsage && <AccountUsage scope={user.id} paused={locked} ownerSet={ownerSet} />}
      <div className="grid gap-1.5 p-1">
        <button type="button" className="secondary" onClick={onLogin}>Switch Google account</button>
        <button type="button" className="secondary" onClick={onLogout}>Sign out</button>
      </div>
    </details> : <button type="button" className="secondary account-sign-in" onClick={onLogin}>
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
        <circle cx="12" cy="8" r="3.5" /><path d="M5 21v-2a7 7 0 0 1 14 0v2M3 4h4M5 2v4" />
      </svg>
      Sign in with Google
    </button>}
  </div>;
}

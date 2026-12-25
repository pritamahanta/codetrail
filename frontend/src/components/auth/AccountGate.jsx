import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { ACCOUNT_CHANGED_EVENT, setOwnerToken } from '../../services/api.js';
import { accountScope, loadAccount, signOut, workspaceKey } from '../../services/auth.js';
import { useTheme } from '../../hooks/useTheme.js';

// Wait for the server's identity before rendering a workspace. A changed identity
// remounts every chat, composer and inspector, not just the chat list.
export default function AccountGate({ Workspace }) {
  const [theme, setTheme] = useTheme();
  const [auth, setAuth] = useState(null);
  const [checking, setChecking] = useState(true);
  const [error, setError] = useState('');
  const [logoutBusy, setLogoutBusy] = useState(false);
  const [loginError, setLoginError] = useState(() =>
    new URLSearchParams(window.location.search).get('auth_error') === 'login_failed'
      ? 'Google sign-in failed. Please try again.' : '');
  const active = useRef(null);
  const scope = useRef(null);
  const controller = useRef(null);
  const loggingOut = useRef(false);
  const channel = useRef(null);

  const refresh = useCallback(async () => {
    if (loggingOut.current) return;
    controller.current?.abort();
    const request = new AbortController();
    controller.current = request;
    setChecking(true); setError('');
    if (active.current) active.current.hidden = true;
    try {
      const result = await loadAccount(request.signal);
      if (request.signal.aborted) return;
      const next = workspaceKey(result);
      if (scope.current !== next) {
        setOwnerToken('');
        scope.current = next;
        channel.current?.postMessage('session-changed');
      }
      setAuth(result);
    } catch (error) {
      if (!request.signal.aborted) {
        setAuth(null); setOwnerToken(''); scope.current = null;
        setError(error.message);
      }
    } finally {
      if (!request.signal.aborted) setChecking(false);
    }
  }, []);

  useLayoutEffect(() => {
    if (active.current) active.current.hidden = checking || logoutBusy;
  });

  useEffect(() => {
    const url = new URL(window.location.href);
    if (url.searchParams.has('auth_error')) {
      url.searchParams.delete('auth_error');
      window.history.replaceState(null, '', url);
    }
    if (typeof BroadcastChannel === 'function') channel.current = new BroadcastChannel('codetrail.account');
    refresh();
    const hide = () => {
      if (active.current) active.current.hidden = true;
      setChecking(true);
      controller.current?.abort();
    };
    const visible = () => document.visibilityState === 'hidden' ? hide() : refresh();
    if (channel.current) channel.current.onmessage = visible;
    window.addEventListener('focus', refresh);
    window.addEventListener('pageshow', refresh);
    window.addEventListener('pagehide', hide);
    window.addEventListener(ACCOUNT_CHANGED_EVENT, refresh);
    document.addEventListener('visibilitychange', visible);
    return () => {
      controller.current?.abort();
      channel.current?.close(); channel.current = null;
      window.removeEventListener('focus', refresh);
      window.removeEventListener('pageshow', refresh);
      window.removeEventListener('pagehide', hide);
      window.removeEventListener(ACCOUNT_CHANGED_EVENT, refresh);
      document.removeEventListener('visibilitychange', visible);
    };
  }, [refresh]);

  async function logout() {
    if (!auth?.user || loggingOut.current) return;
    loggingOut.current = true;
    controller.current?.abort();
    setLogoutBusy(true); setChecking(true); setLoginError('');
    if (active.current) active.current.hidden = true;
    try {
      await signOut(accountScope(auth));
      setOwnerToken('');
      channel.current?.postMessage('session-changed');
      // Remove the previous workspace and any explicit repository URL before
      // exposing the signed-out workspace. The legacy browser key stays intact.
      window.location.replace('/');
    } catch (error) {
      setLoginError(error.message);
      loggingOut.current = false;
      setLogoutBusy(false);
      refresh();
    }
  }

  const login = () => window.location.assign('/api/auth/google/login');

  return <>
    {(checking || !auth || logoutBusy) && <div className="min-h-dvh flex flex-col items-center justify-center gap-3 p-6 text-center" role={error ? 'alert' : 'status'}>
      <span className="brand-mark" aria-hidden="true">{'{ }'}</span>
      <strong>{error ? 'Could not verify your session' : logoutBusy ? 'Signing out…' : 'Opening CodeTrail…'}</strong>
      {error && <><p className="muted small">{error}</p><button type="button" onClick={refresh}>Retry</button></>}
    </div>}
    {auth && <div ref={active} className="account-workspace min-h-dvh" hidden={checking || logoutBusy}>
      <Workspace key={workspaceKey(auth)} auth={auth} theme={theme} setTheme={setTheme} onLogin={login} onLogout={logout} loginError={loginError} />
    </div>}
  </>;
}

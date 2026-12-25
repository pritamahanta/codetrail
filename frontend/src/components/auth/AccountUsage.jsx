import { useEffect, useState } from 'react';
import { availableToday, loadUsage } from '../../services/usage.js';

function Meter({ label, meter }) {
  return <div className="usage-meter grid gap-1">
    <div className="usage-meter-label flex items-center justify-between gap-2 text-[.8rem]"><span>{label}</span><strong>{meter.used} / {meter.limit}</strong></div>
    <progress aria-label={label} max={meter.limit} value={Math.min(meter.used, meter.limit)} />
    {meter.global_remaining < meter.remaining && <small className="muted">
      {meter.global_remaining === 0 ? 'Shared daily limit reached.' : availableToday(meter) + ' available within the shared limit.'}
    </small>}
  </div>;
}

export default function AccountUsage({ scope, paused, ownerSet }) {
  const [usage, setUsage] = useState(null);
  const [error, setError] = useState('');
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    if (paused) return;
    const controller = new AbortController();
    setError('');
    loadUsage(scope, controller.signal).then((value) => {
      if (!controller.signal.aborted) setUsage(value);
    }).catch((error) => {
      if (!controller.signal.aborted) { setUsage(null); setError(error.message); }
    });
    return () => controller.abort();
  }, [scope, paused, revision]);

  // Refresh across midnight while the menu is open. Never use client time to
  // enforce a limit; the server supplies its own UTC-day counters.
  useEffect(() => {
    if (!usage || paused) return;
    const delay = Math.max(1000, Date.parse(usage.reset_at) - Date.now() + 1000);
    const timer = setTimeout(() => setRevision((n) => n + 1), Math.min(delay, 60000));
    return () => clearTimeout(timer);
  }, [usage, paused, revision]);

  return <section className="account-usage" aria-label="Daily usage">
    <div className="flex items-center justify-between gap-2 text-[.8rem]"><strong>Daily usage</strong><button type="button" className="history-action"
      title="Refresh usage" aria-label="Refresh usage" disabled={paused} onClick={() => setRevision((n) => n + 1)}>↻</button></div>
    {error ? <p className="muted small" role="status">Usage unavailable. Refresh to retry.</p>
      : <>{usage ? <>
        <Meter label="Investigations" meter={usage.investigations} />
        <Meter label="Repository analyses" meter={usage.analyses} />
        <p className="muted small">{paused ? 'Updating after current request…' : 'Resets at midnight UTC.'}</p>
      </> : <p className="muted small" role="status">{paused ? 'Updating after current request…' : 'Loading usage…'}</p>}</>}
    {ownerSet && <p className="muted small">Accepted owner-token requests bypass these limits.</p>}
  </section>;
}

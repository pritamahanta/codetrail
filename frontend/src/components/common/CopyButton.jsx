import { useEffect, useRef, useState } from 'react';

export default function CopyButton({ text, label = 'Copy' }) {
  const [status, setStatus] = useState('idle');
  const pending = useRef(false);
  const timer = useRef(null);
  const mounted = useRef(false);

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; clearTimeout(timer.current); };
  }, []);

  async function copy() {
    if (pending.current) return;
    pending.current = true;
    clearTimeout(timer.current);
    setStatus('copying');
    let result;
    try {
      if (!navigator.clipboard?.writeText) throw new Error('Clipboard unavailable');
      await navigator.clipboard.writeText(text);
      result = 'copied';
    } catch {
      result = 'failed';
    } finally {
      pending.current = false;
    }
    if (!mounted.current) return;
    setStatus(result);
    timer.current = setTimeout(() => setStatus('idle'), 2500);
  }

  return <button type="button" className="secondary copy-button" onClick={copy}
    aria-label={label} title={status === 'failed' ? 'Clipboard unavailable or permission denied. Try again or select the text manually.' : label}
    disabled={status === 'copying'}>
    <span aria-live="polite">{status === 'copying' ? 'Copying…' : status === 'copied' ? 'Copied' : status === 'failed' ? 'Copy failed' : label}</span>
  </button>;
}

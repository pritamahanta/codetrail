import { useEffect, useState } from 'react';
import { panelPreference } from '../utils/workspace.js';

// Only desktop layout preferences are persisted. Compact layouts have independent
// defaults so collapsing a panel on a phone does not change the desktop workspace.
export function usePanelVisibility(name, compactQuery, compactDefault = false) {
  const key = `codetrail.panel.${name}`;
  const [compact, setCompact] = useState(() => window.matchMedia(compactQuery).matches);
  const [compactOpen, setCompactOpen] = useState(compactDefault);
  const [wideOpen, setWideOpen] = useState(() => {
    try { return panelPreference(localStorage.getItem(key)); }
    catch { return true; }
  });

  useEffect(() => {
    const media = window.matchMedia(compactQuery);
    const changed = () => setCompact(media.matches);
    changed();
    media.addEventListener('change', changed);
    return () => media.removeEventListener('change', changed);
  }, [compactQuery]);

  useEffect(() => {
    try { localStorage.setItem(key, wideOpen ? 'open' : 'closed'); }
    catch { /* Preferences are optional. */ }
  }, [key, wideOpen]);

  return [compact ? compactOpen : wideOpen, compact ? setCompactOpen : setWideOpen, compact, setCompactOpen];
}

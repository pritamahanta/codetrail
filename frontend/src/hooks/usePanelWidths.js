import { useEffect, useState } from 'react';
import { fitPanelWidths, normalizePanelWidths, resizePanel } from '../utils/panelWidths.js';

const storageKey = 'codetrail.panelWidths';
const viewportWidth = () => document.documentElement.clientWidth || window.innerWidth;

export function usePanelWidths(showLeft, showRight, railCount) {
  const [viewport, setViewport] = useState(viewportWidth);
  const [preferred, setPreferred] = useState(() => {
    try { return normalizePanelWidths(JSON.parse(localStorage.getItem(storageKey))); }
    catch { return normalizePanelWidths(null); }
  });

  useEffect(() => {
    const update = () => setViewport(viewportWidth());
    window.addEventListener('resize', update);
    update();
    return () => window.removeEventListener('resize', update);
  }, []);

  useEffect(() => {
    // Avoid synchronous storage writes for every pointer movement.
    const timer = setTimeout(() => {
      try { localStorage.setItem(storageKey, JSON.stringify(preferred)); }
      catch { /* Preferences are optional. */ }
    }, 200);
    return () => clearTimeout(timer);
  }, [preferred]);

  return [fitPanelWidths(viewport, preferred, showLeft, showRight, railCount), (side, value) => {
    setPreferred((current) => resizePanel(viewport, current, showLeft, showRight, side, value, railCount));
  }];
}

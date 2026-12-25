import { useEffect, useLayoutEffect, useState } from 'react';
import { normalizeTheme, resolveTheme, THEME_STORAGE_KEY } from '../utils/appearance.js';

export function useTheme() {
  const [theme, setTheme] = useState(() => {
    try { return normalizeTheme(localStorage.getItem(THEME_STORAGE_KEY)); }
    catch { return 'system'; }
  });

  useLayoutEffect(() => {
    const media = window.matchMedia('(prefers-color-scheme: dark)');
    const apply = () => { document.documentElement.dataset.theme = resolveTheme(theme, media.matches); };
    apply();
    media.addEventListener('change', apply);
    return () => media.removeEventListener('change', apply);
  }, [theme]);

  useEffect(() => {
    try { localStorage.setItem(THEME_STORAGE_KEY, theme); }
    catch { /* Preferences are optional. */ }
  }, [theme]);

  return [theme, setTheme];
}

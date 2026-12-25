import { useEffect, useRef } from 'react';
import { WORKSPACE_SHORTCUTS } from '../../utils/appearance.js';

export default function AppearanceMenu({ theme, onThemeChange }) {
  const menu = useRef(null);
  useEffect(() => {
    function outside(event) {
      if (menu.current?.open && !menu.current.contains(event.target)) menu.current.open = false;
    }
    document.addEventListener('pointerdown', outside);
    return () => document.removeEventListener('pointerdown', outside);
  }, []);

  return <details className="appearance-menu" ref={menu} onKeyDown={(event) => {
    if (event.key === 'Escape' && menu.current?.open) {
      event.stopPropagation(); menu.current.open = false;
      menu.current.querySelector('summary')?.focus();
    }
  }}>
    <summary aria-label="Appearance and keyboard shortcuts" title="Appearance and keyboard shortcuts">
      <span className="appearance-icon" aria-hidden="true">⚙</span><span>Appearance & shortcuts</span>
    </summary>
    <div className="appearance-options">
      <label htmlFor="appearance-theme">Color theme</label>
      <select id="appearance-theme" value={theme} onChange={(event) => onThemeChange(event.target.value)}>
        <option value="system">System</option><option value="light">Light</option><option value="dark">Dark</option>
      </select>
      <div className="shortcut-guide grid gap-2 mt-1 pt-2.5">
        <h3>Keyboard shortcuts</h3>
        {WORKSPACE_SHORTCUTS.map(({ key, label }) => <div className="shortcut-row flex flex-wrap justify-between gap-1.5 items-center text-[11px]" key={key}>
          <span>{label}</span><kbd>Alt+Shift+{key.toUpperCase()}</kbd>
        </div>)}
        <p className="muted small">Shortcuts are inactive while editing text or selecting theme options.</p>
      </div>
    </div>
  </details>;
}

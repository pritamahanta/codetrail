export const THEME_STORAGE_KEY = 'codetrail.theme';
export const THEMES = ['system', 'light', 'dark'];

export function normalizeTheme(value) {
  return THEMES.includes(value) ? value : 'system';
}

export function resolveTheme(value, prefersDark) {
  const theme = normalizeTheme(value);
  return theme === 'system' ? (prefersDark ? 'dark' : 'light') : theme;
}

export const WORKSPACE_SHORTCUTS = [
  { key: 'l', action: 'repositories', label: 'Toggle repositories' },
  { key: 'r', action: 'details', label: 'Toggle details' },
  { key: 'k', action: 'question', label: 'Focus question input' },
];

export function workspaceShortcut(event) {
  if (event.defaultPrevented || event.repeat || event.isComposing || !event.altKey || !event.shiftKey
      || event.ctrlKey || event.metaKey) return null;
  if (event.target?.isContentEditable || event.target?.closest?.('input,textarea,select,[contenteditable]:not([contenteditable="false"])')) return null;
  return WORKSPACE_SHORTCUTS.find((item) => item.key === event.key?.toLowerCase())?.action || null;
}

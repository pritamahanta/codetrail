// The server remains the authorization boundary; these helpers only guide the UI.
export function canWrite(config, ownerSet) {
  return ['open', 'public'].includes(config?.write_access) || (config?.write_access === 'owner' && ownerSet);
}

export function preferredReport(items) {
  return (items.find((item) => item.status === 'answered') || items[0])?.id || '';
}

export const HISTORY_PAGE_SIZE = 6;
export const RECENT_VERSION_LIMIT = 12;

export function mergeRecentVersions(items, version) {
  const first = items[0];
  if (first && first.id === version.id && first.label === version.label
      && first.sha === version.sha && first.status === version.status) return items;
  return [version, ...items.filter((item) => item.id !== version.id)].slice(0, RECENT_VERSION_LIMIT);
}

// The API returns newest first. Render each page oldest first like a transcript.
export function chronologicalReports(items) {
  return [...items].reverse();
}

export function missingReports(items, cache) {
  return items.filter((item) => !cache.has(item.id));
}

// Invalid or missing stored layout preferences fall back to an open desktop panel.
export function panelPreference(value) {
  return value !== 'closed';
}

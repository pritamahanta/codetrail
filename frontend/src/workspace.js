// The server remains the authorization boundary; these helpers only guide the UI.
export function canWrite(config, ownerSet) {
  return ['open', 'public'].includes(config?.write_access) || (config?.write_access === 'owner' && ownerSet);
}

export function preferredReport(items) {
  return (items.find((item) => item.status === 'answered') || items[0])?.id || '';
}

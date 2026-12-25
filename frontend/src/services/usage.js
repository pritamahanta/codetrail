import { api } from './api.js';

export function parseUsage(data) {
  if (typeof data?.reset_at !== 'string' || !Number.isFinite(Date.parse(data.reset_at))) {
    throw new Error('Unexpected usage response.');
  }
  for (const key of ['investigations', 'analyses']) {
    const meter = data[key];
    if (!meter || !['used', 'limit', 'remaining', 'global_remaining'].every(
      (field) => Number.isSafeInteger(meter[field]) && meter[field] >= 0)
      || meter.limit < 1 || meter.remaining !== Math.max(0, meter.limit - meter.used)) {
      throw new Error('Unexpected usage response.');
    }
  }
  return data;
}

export const availableToday = (meter) => Math.min(meter.remaining, meter.global_remaining);

export async function loadUsage(accountScope, signal) {
  return parseUsage(await api('/auth/usage', { accountScope, signal, cache: 'no-store' }));
}

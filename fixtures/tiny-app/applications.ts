import { isJobOpen } from './jobs';

export function applyForJob(deadline: number, now: number): string {
  if (!isJobOpen(deadline, now)) return 'Applications closed';
  return 'Application accepted';
}

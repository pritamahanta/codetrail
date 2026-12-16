export function isJobOpen(deadline: number, now: number): boolean {
  return now < deadline;
}

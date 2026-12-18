// Only navigate to source windows actually cited by this claim. Never guess a
// repository path, infer a basename, or accept a line outside collected evidence.
export function resolveSourceReference(text, evidence, evidenceIds) {
  if (typeof text !== 'string' || text.includes('\n') || text.includes('\r')) return null;
  const byId = new Map(evidence.map((source) => [source.evidence_id, source]));
  const sources = evidenceIds.map((id) => byId.get(id)).filter(Boolean);
  const exact = sources.find((source) => source.path === text);
  if (exact) return { evidenceId: exact.evidence_id, lineRange: null };
  const match = /^(.*):(\d+)(?:[-–](\d+))?$/.exec(text);
  if (!match) return null;
  const start = Number(match[2]), end = Number(match[3] ?? match[2]);
  if (!Number.isSafeInteger(start) || !Number.isSafeInteger(end) || start < 1 || end < start) return null;
  const source = sources.find((entry) => entry.path === match[1]
    && entry.start_line <= start && entry.end_line >= end);
  return source ? { evidenceId: source.evidence_id, lineRange: { start, end } } : null;
}

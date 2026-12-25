// Model text can format content, but cannot create executable HTML, remote images,
// arbitrary links, or interactive controls. Real citations come from report.evidence.
export const MODEL_MARKDOWN_OPTIONS = {
  skipHtml: true,
  unwrapDisallowed: true,
  allowedElements: [
    'p', 'em', 'strong', 'code', 'pre', 'blockquote', 'ul', 'ol', 'li',
    'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'hr', 'br',
  ],
};

export function formatAnswerForCopy(report) {
  const evidence = new Map(report.evidence.map((item) => [item.evidence_id, item]));
  const used = new Set();
  const parts = [];
  for (const [heading, claims] of [['Findings', report.findings], ['Suggested changes', report.proposed_changes]]) {
    if (!claims.length) continue;
    const text = claims.map((claim) => {
      const ids = [...new Set(claim.evidence_ids)];
      const citations = ids.map((id) => {
        if (!evidence.has(id)) return `[${id} unavailable]`;
        used.add(id);
        return `[${id}]`;
      });
      // Indent continued Markdown lines so fenced code and lists remain inside the bullet.
      const content = claim.text.trim().replace(/\n/g, '\n  ');
      return `- ${content}${citations.length ? '\n  ' + citations.join(' ') : ''}`;
    });
    parts.push(`## ${heading}\n\n${text.join('\n\n')}`);
  }
  if (!parts.length) parts.push('No supported findings were returned.');
  if (report.uncertainties.length) {
    parts.push(`## Uncertainties\n\n${report.uncertainties.map((text) => '- ' + text.trim().replace(/\n/g, '\n  ')).join('\n\n')}`);
  }
  if (used.size) {
    parts.push(`## Source references\n\n${[...used].map((id) => {
      const source = evidence.get(id);
      return `- [${id}] ${source.path}:${source.start_line}–${source.end_line}\n  ${source.source_url}`;
    }).join('\n')}`);
  }
  return parts.join('\n\n');
}

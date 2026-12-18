// SSE frames may be split anywhere, including inside a UTF-8 character.
const MAX_FRAME = 2 * 1024 * 1024;
const tools = {
  search_code: 'Search repository',
  read_source: 'Read source code',
  inspect_file: 'Inspect functions and imports',
};

function parseFrame(frame) {
  let name = 'message';
  const data = [];
  for (const line of frame.split(/\r\n|\n|\r/)) {
    if (!line || line.startsWith(':')) continue;
    const colon = line.indexOf(':');
    const field = colon < 0 ? line : line.slice(0, colon);
    const value = colon < 0 ? '' : line.slice(colon + 1).replace(/^ /, '');
    if (field === 'event') name = value;
    if (field === 'data') data.push(value);
  }
  if (!data.length) return null;
  // Ignore unknown event types for forward compatibility.
  if (!['started', 'tool_started', 'tool_finished', 'saving', 'result', 'error'].includes(name)) return null;
  let payload;
  try { payload = JSON.parse(data.join('\n')); }
  catch { throw new Error('Invalid investigation event.'); }
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
    throw new Error('Invalid investigation event.');
  }
  return { name, payload };
}

export function validateReport(report, snapshotId) {
  if (!report || typeof report.id !== 'string' || report.snapshot_id !== snapshotId
    || typeof report.question !== 'string' || typeof report.created_at !== 'string'
    || typeof report.status !== 'string'
    || !['findings', 'proposed_changes', 'uncertainties', 'evidence', 'tool_events'].every((key) => Array.isArray(report[key]))) {
    throw new Error('The API returned an invalid or mismatched investigation report.');
  }
  return report;
}

export async function readInvestigationStream(body, { snapshotId, onProgress = () => {} }) {
  if (!body?.getReader) throw new Error('The API returned no investigation stream.');
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  try {
    while (true) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      // Accept LF, CRLF and CR frame separators without splitting a CRLF in half.
      let match;
      while ((match = /\r\n\r\n|\n\n|\r\r/.exec(buffer))) {
        if (match.index > MAX_FRAME) throw new Error('An investigation event exceeded the size limit.');
        const event = parseFrame(buffer.slice(0, match.index));
        buffer = buffer.slice(match.index + match[0].length);
        if (!event) continue;
        const { name, payload } = event;
        if (name === 'result') return validateReport(payload, snapshotId);
        if (name === 'error') {
          throw new Error(typeof payload.detail === 'string' ? payload.detail : 'Investigation failed.');
        }
        onProgress(name, payload);
      }
      if (buffer.length > MAX_FRAME) throw new Error('An investigation event exceeded the size limit.');
      if (done) throw new Error('The investigation connection ended before the final report arrived.');
    }
  } finally {
    // Never make a second request. A report may already have been saved.
    try { await reader.cancel(); } catch { /* Already closed or aborted. */ }
    reader.releaseLock();
  }
}

export const initialProgress = () => ({ phase: 'connecting', calls: [] });

export function reduceProgress(state, name, payload) {
  if (name === 'started') return { ...state, phase: 'waiting' };
  if (name === 'saving') return { ...state, phase: 'saving' };
  const { number, tool } = payload;
  if (!Number.isInteger(number) || number < 1 || number > 10 || !Object.hasOwn(tools, tool)) return state;
  if (name === 'tool_started') {
    if (state.calls.some((call) => call.number === number)) return state;
    return { phase: 'tool', calls: [...state.calls, { number, tool, label: tools[tool], status: 'running' }] };
  }
  if (name === 'tool_finished' && typeof payload.ok === 'boolean'
    && state.calls.some((call) => call.number === number && call.tool === tool && call.status === 'running')) {
    return { phase: 'waiting', calls: state.calls.map((call) => call.number === number
      ? { ...call, status: payload.ok ? 'completed' : 'failed',
        duration: Number.isFinite(payload.duration_ms) && payload.duration_ms >= 0 ? payload.duration_ms : null }
      : call) };
  }
  return state;
}

export function progressLabel(state) {
  if (state.phase === 'connecting') return 'Connecting to investigation…';
  if (state.phase === 'saving') return 'Saving investigation report…';
  if (state.phase === 'tool') return state.calls.at(-1)?.label + '…';
  return 'Waiting for the agent’s next step…';
}

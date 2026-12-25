import test from 'node:test';
import assert from 'node:assert/strict';
import { initialProgress, progressLabel, readInvestigationStream, reduceProgress } from '../src/services/investigationStream.js';
import { setOwnerToken, streamInvestigation } from '../src/services/api.js';

const snapshotId = 'snapshot';
const report = {
  id: 'saved-report', snapshot_id: snapshotId, status: 'answered', question: 'Café code?',
  created_at: '2026-12-18T10:00:00Z', findings: [], proposed_changes: [], uncertainties: [], evidence: [], tool_events: [],
};
const event = (name, payload) => `event: ${name}\ndata: ${JSON.stringify(payload)}\n\n`;
const encoder = new TextEncoder();
function body(chunks) {
  return new ReadableStream({ start(controller) {
    for (const chunk of chunks) controller.enqueue(typeof chunk === 'string' ? encoder.encode(chunk) : chunk);
    controller.close();
  } });
}

test('arbitrary byte boundaries, CRLF, keep-alives and unknown event types', async () => {
  const payload = ': heartbeat\r\n\r\n' + event('started', {}).replaceAll('\n', '\r\n')
    + event('future_event', { value: true }) + event('tool_started', { number: 1, tool: 'search_code' })
    + event('tool_finished', { number: 1, tool: 'search_code', ok: true, duration_ms: 10 })
    + event('saving', {}) + event('result', report);
  const chunks = Array.from(encoder.encode(payload), (byte) => Uint8Array.of(byte));
  const progress = [];
  assert.deepEqual(await readInvestigationStream(body(chunks), { snapshotId, onProgress: (name, payload) => progress.push([name, payload]) }), report);
  assert.deepEqual(progress.map(([name]) => name), ['started', 'tool_started', 'tool_finished', 'saving']);
});

test('progress is delivered before the saved result', async () => {
  let controller; let started;
  const observed = new Promise((resolve) => { started = resolve; });
  const stream = new ReadableStream({ start(value) { controller = value; } });
  const pending = readInvestigationStream(stream, { snapshotId, onProgress: (name) => started(name) });
  controller.enqueue(encoder.encode(event('started', {})));
  assert.equal(await observed, 'started');
  controller.enqueue(encoder.encode(event('result', report)));
  assert.deepEqual(await pending, report);
});

test('terminal provider error and incomplete or invalid stream reject', async () => {
  await assert.rejects(readInvestigationStream(body([event('error', { status: 503, detail: 'Provider unavailable' })]), { snapshotId }), /Provider unavailable/);
  await assert.rejects(readInvestigationStream(body([event('started', {})]), { snapshotId }), /before the final report/);
  await assert.rejects(readInvestigationStream(body(['event: started\ndata: broken\n\n']), { snapshotId }), /Invalid investigation event/);
  await assert.rejects(readInvestigationStream(body([event('result', { ...report, snapshot_id: 'other' })]), { snapshotId }), /mismatched/);
});

test('progress uses known tools and actual outcomes without duplicate calls', () => {
  let state = initialProgress();
  assert.match(progressLabel(state), /Connecting/);
  state = reduceProgress(state, 'started', {});
  assert.match(progressLabel(state), /Waiting/);
  state = reduceProgress(state, 'tool_started', { number: 1, tool: 'search_code' });
  assert.match(progressLabel(state), /Search repository/);
  assert.equal(reduceProgress(state, 'tool_started', { number: 1, tool: 'search_code' }), state);
  assert.equal(reduceProgress(state, 'tool_started', { number: 2, tool: 'unknown' }), state);
  state = reduceProgress(state, 'tool_finished', { number: 1, tool: 'search_code', ok: false, duration_ms: 12 });
  assert.equal(state.calls[0].status, 'failed');
  assert.equal(state.calls[0].duration, 12);
  state = reduceProgress(state, 'saving', {});
  assert.match(progressLabel(state), /Saving/);
});

test('one POST negotiates SSE, carries owner token, and preserves final report', async (t) => {
  const original = globalThis.fetch;
  t.after(() => { globalThis.fetch = original; setOwnerToken(''); });
  let calls = 0;
  setOwnerToken('owner-test');
  globalThis.fetch = async (path, options) => {
    calls++;
    assert.equal(path, '/api/snapshots/snapshot/investigations');
    assert.equal(options.method, 'POST');
    assert.equal(options.headers.get('Accept'), 'text/event-stream');
    assert.equal(options.headers.get('Authorization'), 'Bearer owner-test');
    assert.deepEqual(JSON.parse(options.body), { question: 'Café code?', use_semantic: false });
    return new Response(body([event('result', report)]), { headers: { 'Content-Type': 'text/event-stream' } });
  };
  assert.deepEqual(await streamInvestigation(snapshotId, { question: 'Café code?', use_semantic: false }), report);
  assert.equal(calls, 1);
});

test('HTTP rejection, JSON compatibility and interrupted streams do not retry', async (t) => {
  const original = globalThis.fetch;
  t.after(() => { globalThis.fetch = original; });
  let calls = 0;
  globalThis.fetch = async () => {
    calls++;
    if (calls === 1) return Response.json({ detail: 'Public limit reached' }, { status: 429 });
    if (calls === 2) return Response.json(report);
    return new Response(body([event('started', {})]), { headers: { 'Content-Type': 'text/event-stream' } });
  };
  await assert.rejects(streamInvestigation(snapshotId, {}), /Public limit reached/);
  assert.deepEqual(await streamInvestigation(snapshotId, {}), report);
  await assert.rejects(streamInvestigation(snapshotId, {}), /before the final report/);
  assert.equal(calls, 3);
});

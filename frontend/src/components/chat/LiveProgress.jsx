import { progressLabel } from '../../services/investigationStream.js';

export default function LiveProgress({ progress }) {
  const done = progress.calls.filter((call) => call.status !== 'running').length;
  return <div className="mt-[9px] grid gap-2 text-[12px]">
    <div className="flex items-center gap-2 text-ui-primary font-semibold min-w-0" role="status">
      <span className="progress-spinner" aria-hidden="true" />
      <span>{progressLabel(progress)}</span>
    </div>
    {progress.calls.length > 0 && <>
      <ul className="live-progress-list" aria-label="Recent investigation tools">
        {progress.calls.slice(-3).map((call) => <li key={call.number}>
          <span className={`progress-tool-mark ${call.status}`} aria-hidden="true">
            {call.status === 'completed' ? '✓' : call.status === 'failed' ? '!' : '·'}
          </span>
          <span>{call.label}</span>
          <span className="progress-tool-detail">
            {call.status === 'running' ? 'Running' : call.status === 'failed' ? 'Failed'
              : call.duration === null ? 'Done' : `${call.duration} ms`}
          </span>
        </li>)}
      </ul>
      <span className="muted small">{done} tool {done === 1 ? 'call' : 'calls'} finished</span>
    </>}
  </div>;
}

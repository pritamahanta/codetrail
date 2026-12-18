import { useEffect, useRef, useState } from 'react';
import { PANEL_WIDTHS } from './panelWidths.js';

export default function ResizeHandle({ side, value, max, onResize, controls }) {
  const active = useRef(null);
  const [dragging, setDragging] = useState(false);
  const limits = PANEL_WIDTHS[side];
  const direction = side === 'left' ? 1 : -1;
  const label = side === 'left' ? 'Resize repositories' : 'Resize investigation details';

  useEffect(() => {
    if (!dragging) return;
    document.body.classList.add('resizing-panels');
    return () => document.body.classList.remove('resizing-panels');
  }, [dragging]);

  function finish(event) {
    if (active.current?.id !== event.pointerId) return;
    active.current = null;
    setDragging(false);
    if (event.currentTarget.hasPointerCapture?.(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId);
  }

  return <div className={`resize-handle ${dragging ? 'dragging' : ''}`} role="separator" tabIndex={0}
    aria-label={label} aria-controls={controls} aria-orientation="vertical" aria-valuemin={limits.min}
    aria-valuemax={max} aria-valuenow={value} aria-valuetext={`${value} pixels`}
    title={`${label}: drag or use arrow keys. Double-click to reset.`}
    onPointerDown={(event) => {
      if (event.button !== 0 || active.current) return;
      event.currentTarget.focus();
      event.preventDefault();
      active.current = { id: event.pointerId, x: event.clientX, width: value };
      event.currentTarget.setPointerCapture(event.pointerId);
      setDragging(true);
    }}
    onPointerMove={(event) => {
      const start = active.current;
      if (start?.id === event.pointerId) onResize(start.width + direction * (event.clientX - start.x));
    }}
    onPointerUp={finish} onPointerCancel={finish} onLostPointerCapture={finish}
    onDoubleClick={() => onResize(limits.initial)}
    onKeyDown={(event) => {
      let next;
      if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
        next = value + direction * (event.key === 'ArrowRight' ? 1 : -1) * (event.shiftKey ? 32 : 16);
      } else if (event.key === 'Home') next = limits.min;
      else if (event.key === 'End') next = max;
      else return;
      event.preventDefault();
      onResize(next);
    }}><span className="resize-grip" aria-hidden="true">
      {Array.from({ length: 6 }, (_, index) => <span key={index} />)}
    </span></div>;
}

// The toggle remains mounted in the same rail when a panel is collapsed.
// Its click target is separate from the drag surface, so it never starts a resize.
export function PanelRail({ side, open, onToggle, toggleRef, controls, ...resizeProps }) {
  const label = side === 'left' ? 'repositories' : 'details';
  const action = `${open ? 'Hide' : 'Show'} ${label}`;
  const pointsLeft = side === 'left' ? open : !open;
  return <div className={`panel-rail ${open ? 'is-open' : 'is-closed'}`}>
    {open && <ResizeHandle side={side} controls={controls} {...resizeProps} />}
    <button type="button" className="secondary rail-toggle" ref={toggleRef}
      aria-label={action} title={action} aria-controls={controls} aria-expanded={open} onClick={onToggle}>
      <span className={`rail-chevron ${pointsLeft ? 'points-left' : 'points-right'}`} aria-hidden="true" />
    </button>
  </div>;
}

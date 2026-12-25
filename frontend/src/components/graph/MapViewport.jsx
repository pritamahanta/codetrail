import { useEffect, useRef, useState } from 'react';
import { fitMap, mapAnchor, mapScreenGeometry, mapViewBox, panMap, zoomMap, MAP_ZOOM_STEP, MAX_MAP_ZOOM, MIN_MAP_ZOOM } from '../../utils/mapViewport.js';

export default function MapViewport({ width, height, children }) {
  const [view, setView] = useState(fitMap);
  const [dragging, setDragging] = useState(false);
  const svg = useRef(null);
  const drag = useRef(null);
  const box = mapViewBox(view, width, height);
  const zoomBy = (factor) => setView((current) => zoomMap(current, width, height, factor));

  useEffect(() => {
    const element = svg.current;
    if (!element) return;
    function wheel(event) {
      // Ordinary wheel scrolling belongs to the inspector, not the graph.
      if (!event.ctrlKey && !event.metaKey) return;
      event.preventDefault();
      if (drag.current || !event.deltaY) return;
      const rect = element.getBoundingClientRect();
      setView((current) => zoomMap(current, width, height,
        event.deltaY < 0 ? MAP_ZOOM_STEP : 1 / MAP_ZOOM_STEP,
        mapAnchor(rect, mapViewBox(current, width, height), event.clientX, event.clientY)));
    }
    element.addEventListener('wheel', wheel, { passive: false });
    return () => element.removeEventListener('wheel', wheel);
  }, [width, height]);

  function finish(event) {
    if (drag.current?.id !== event.pointerId) return;
    drag.current = null;
    setDragging(false);
    if (event.currentTarget.hasPointerCapture?.(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId);
  }

  function onKeyDown(event) {
    // Preserve the node buttons' own keyboard behavior.
    if (event.target !== event.currentTarget) return;
    const directions = {
      ArrowLeft: [-box.width * 0.15, 0], ArrowRight: [box.width * 0.15, 0],
      ArrowUp: [0, -box.height * 0.15], ArrowDown: [0, box.height * 0.15],
    };
    if (event.key === '+' || event.key === '=') zoomBy(MAP_ZOOM_STEP);
    else if (event.key === '-') zoomBy(1 / MAP_ZOOM_STEP);
    else if (event.key === '0') setView(fitMap());
    else if (directions[event.key]) {
      const [dx, dy] = directions[event.key];
      setView((current) => panMap(current, width, height, dx, dy));
    } else return;
    event.preventDefault();
  }

  return <div className="overflow-hidden bg-ui-surface border border-solid border-ui-border rounded-[8px]">
    <div className="map-controls flex items-center justify-end gap-1 pt-1.5 px-2 pb-0" aria-label="Map navigation">
      <button className="secondary" type="button" aria-label="Zoom out" title="Zoom out"
        disabled={view.zoom <= MIN_MAP_ZOOM} onClick={() => zoomBy(1 / MAP_ZOOM_STEP)}>−</button>
      <span className="min-w-[38px] text-center text-[11px] text-ui-muted tabular-nums" aria-live="polite">{Math.round(view.zoom * 100)}%</span>
      <button className="secondary" type="button" aria-label="Zoom in" title="Zoom in"
        disabled={view.zoom >= MAX_MAP_ZOOM} onClick={() => zoomBy(MAP_ZOOM_STEP)}>+</button>
      <button className="secondary map-fit" type="button" title="Fit entire map" onClick={() => setView(fitMap())}>Fit</button>
    </div>
    <svg ref={svg} viewBox={`${box.x} ${box.y} ${box.width} ${box.height}`}
      preserveAspectRatio="xMidYMid meet" role="group" aria-label="File import map" tabIndex={0}
      style={{ '--map-height': `${Math.min(460, Math.max(220, height))}px` }}
      className={`map-viewport${view.zoom > MIN_MAP_ZOOM ? ' can-pan' : ''}${dragging ? ' panning' : ''}`}
      onPointerDown={(event) => {
        if (event.button !== 0 || drag.current || view.zoom <= MIN_MAP_ZOOM || event.target.closest?.('.map-node')) return;
        const geometry = mapScreenGeometry(event.currentTarget.getBoundingClientRect(), box);
        if (!geometry) return;
        event.preventDefault();
        event.currentTarget.focus();
        drag.current = { id: event.pointerId, x: event.clientX, y: event.clientY, view, scale: geometry.scale };
        event.currentTarget.setPointerCapture(event.pointerId);
        setDragging(true);
      }}
      onPointerMove={(event) => {
        const start = drag.current;
        if (start?.id !== event.pointerId) return;
        setView(panMap(start.view, width, height, (start.x - event.clientX) / start.scale, (start.y - event.clientY) / start.scale));
      }}
      onPointerUp={finish} onPointerCancel={finish} onLostPointerCapture={finish} onKeyDown={onKeyDown}>
      {children}
    </svg>
    <p className="map-navigation-help muted small">Zoom in, then drag the background to move. Ctrl/⌘ + scroll to zoom.</p>
  </div>;
}

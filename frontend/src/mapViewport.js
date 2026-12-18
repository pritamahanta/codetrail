export const MIN_MAP_ZOOM = 1;
export const MAX_MAP_ZOOM = 4;
export const MAP_ZOOM_STEP = 1.25;
export const fitMap = () => ({ x: 0, y: 0, zoom: 1 });

const clamp = (value, min, max) => Math.max(min, Math.min(max, value));

export function mapViewBox(view, width, height) {
  const zoom = clamp(view.zoom, MIN_MAP_ZOOM, MAX_MAP_ZOOM);
  return { x: view.x, y: view.y, width: width / zoom, height: height / zoom };
}

function boundedView(view, width, height) {
  const box = mapViewBox(view, width, height);
  return {
    zoom: clamp(view.zoom, MIN_MAP_ZOOM, MAX_MAP_ZOOM),
    x: clamp(view.x, 0, Math.max(0, width - box.width)),
    y: clamp(view.y, 0, Math.max(0, height - box.height)),
  };
}

// Preserve the graph point under the requested anchor (center by default).
export function zoomMap(view, width, height, factor, anchor = { x: 0.5, y: 0.5 }) {
  const zoom = clamp(view.zoom * factor, MIN_MAP_ZOOM, MAX_MAP_ZOOM);
  const old = mapViewBox(view, width, height);
  return boundedView({
    zoom,
    x: view.x + clamp(anchor.x, 0, 1) * (old.width - width / zoom),
    y: view.y + clamp(anchor.y, 0, 1) * (old.height - height / zoom),
  }, width, height);
}

export function panMap(view, width, height, dx, dy) {
  return boundedView({ ...view, x: view.x + dx, y: view.y + dy }, width, height);
}

// SVG uses preserveAspectRatio="xMidYMid meet"; account for its letterboxing
// rather than treating the entire element rectangle as graph coordinates.
export function mapScreenGeometry(rect, box) {
  const scale = Math.min(rect.width / box.width, rect.height / box.height);
  if (!(scale > 0) || !Number.isFinite(scale)) return null;
  const width = box.width * scale, height = box.height * scale;
  return { scale, width, height, left: rect.left + (rect.width - width) / 2, top: rect.top + (rect.height - height) / 2 };
}

export function mapAnchor(rect, box, clientX, clientY) {
  const geometry = mapScreenGeometry(rect, box);
  if (!geometry) return { x: 0.5, y: 0.5 };
  return {
    x: clamp((clientX - geometry.left) / geometry.width, 0, 1),
    y: clamp((clientY - geometry.top) / geometry.height, 0, 1),
  };
}

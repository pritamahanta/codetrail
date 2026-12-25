import { useEffect, useId, useState } from 'react';
import { api } from '../../services/api.js';
import MapViewport from './MapViewport.jsx';
import { buildCodeMap, evidenceFiles, MAP_LIMITS } from '../../utils/codeMap.js';

export default function CodeMap({ snapshotId, commitSha, evidence, onEvidenceSelect }) {
  const [graph, setGraph] = useState(null);
  const [selected, setSelected] = useState('');
  const marker = `arrow-${useId().replaceAll(':', '')}`;
  useEffect(() => {
    const controller = new AbortController();
    setGraph(null); setSelected('');
    const seeds = evidenceFiles(evidence).slice(0, MAP_LIMITS.seeds);
    async function load() {
      const pages = await Promise.all(seeds.map(async (file) => {
        try {
          const page = await api(`/snapshots/${snapshotId}/files/${file.id}/neighbors?direction=both&limit=${MAP_LIMITS.importsPerFile}`,
            { signal: controller.signal });
          if (page.snapshot_id !== snapshotId || page.commit_sha !== commitSha || page.file_id !== file.id) {
            throw new Error('The import response does not match this snapshot and file.');
          }
          return { file, page };
        } catch (error) { return { file, error: error.message }; }
      }));
      if (!controller.signal.aborted) {
        const result = buildCodeMap(evidence, pages);
        setGraph(result); setSelected(result.nodes[0]?.id || '');
      }
    }
    load();
    return () => controller.abort();
  }, [snapshotId, commitSha, evidence]);

  if (!evidence.length) return <section className="code-map"><h4>Focused code map</h4><p className="muted">No source evidence was collected, so there are no evidence files to map.</p></section>;
  if (!graph) return <p role="status">Loading import relationships…</p>;
  const columns = [graph.nodes.filter((node) => node.evidence.length), graph.nodes.filter((node) => !node.evidence.length)];
  const positions = new Map(columns.flatMap((nodes, column) => nodes.map((node, row) => [node.id, {
    x: column === 0 ? 8 : 222, y: 32 + row * 66, column,
  }])));
  const height = Math.max(...columns.map((nodes) => nodes.length), 1) * 66 + 38;
  const focused = graph.nodes.find((node) => node.id === selected);
  const related = graph.edges.filter((edge) => edge.source === selected || edge.target === selected);
  const byId = new Map(graph.nodes.map((node) => [node.id, node]));
  return <section className="code-map">
    <h4>Focused code map</h4>
    <p className="muted small">Evidence files and their direct import neighbors. A → B means A imports B. These are not function calls, execution order, or guaranteed change impacts.</p>
    <MapViewport width={400} height={height}>
      <defs><marker id={marker} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" className="map-arrow" /></marker></defs>
      <text x="8" y="18" className="map-heading">Evidence files</text><text x="222" y="18" className="map-heading">Import neighbors</text>
      {graph.edges.map((edge) => {
        const source = positions.get(edge.source), target = positions.get(edge.target);
        const same = source.column === target.column;
        const sx = source.x + (source.column === 0 ? 170 : 0), tx = target.x + (target.column === 0 ? 170 : 0);
        const sy = source.y + 23, ty = target.y + 23;
        const bend = same ? (source.column === 0 ? 30 : -30) : (tx - sx) / 2;
        const self = edge.source === edge.target;
        const path = `M ${sx} ${sy - (self ? 10 : 0)} C ${sx + bend} ${sy - (self ? 25 : 0)}, ${same ? tx + bend : tx - bend} ${ty + (self ? 25 : 0)}, ${tx} ${ty + (self ? 10 : 0)}`;
        return <path key={edge.id} d={path} className={`map-edge ${edge.source === selected || edge.target === selected ? 'active' : ''}`} markerEnd={`url(#${marker})`}>
          <title>{byId.get(edge.source).path} imports {byId.get(edge.target).path}</title></path>;
      })}
      {graph.nodes.map((node) => {
        const point = positions.get(node.id);
        const basename = node.path.split('/').at(-1);
        const label = basename.length > 23 ? `${basename.slice(0, 22)}…` : basename;
        return <g key={node.id} className={`map-node ${node.evidence.length ? 'evidence' : ''} ${selected === node.id ? 'selected' : ''}`}
          role="button" tabIndex={0} aria-label={`Select ${node.path}`} aria-pressed={selected === node.id}
          onClick={() => setSelected(node.id)} onKeyDown={(event) => {
            if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); setSelected(node.id); }
          }} transform={`translate(${point.x}, ${point.y})`}>
          <title>{node.path}</title><rect width="170" height="46" rx="7" /><text x="8" y="19">{label}</text>
          <text x="8" y="35" className="map-caption">{node.evidence.length ? 'Source evidence' : 'Import context'}</text>
        </g>;
      })}
    </MapViewport>
    {focused && <div className="map-selection mt-3 p-3 border border-solid border-ui-border bg-ui-surface rounded-[8px] wrap-anywhere"><strong>{focused.path}</strong>
      {focused.evidence.length > 0 && <p className="small">Source windows: {focused.evidence.map((item) =>
        <button className="citation-link" type="button" key={item.evidence_id} onClick={() => onEvidenceSelect(item.evidence_id)}>{item.evidence_id}</button>)}</p>}
      {related.length === 0 && <p className="muted small">No resolved imports for this file are shown in this bounded view.</p>}
      <ul className="map-relations list-none p-0 m-0 text-[12px]">{related.map((edge) => <li key={edge.id}><span>{byId.get(edge.source).path} → {byId.get(edge.target).path}</span>
        <span className="small"> Import declarations: {edge.sites.map((site, index) => <a key={index} href={site.sourceUrl} target="_blank" rel="noreferrer">line {site.line} ↗ </a>)}</span>
      </li>)}</ul>
    </div>}
    <details className="map-coverage mt-3.5"><summary>Map coverage and limitations</summary>
    {graph.unresolved > 0 && <p className="muted small">{graph.unresolved} unresolved import records in the loaded pages have no target node. These may be external packages or unsupported resolution.</p>}
    {graph.warnings.length > 0 && <ul className="text-ui-warning-text pl-[18px] text-[12px]">{graph.warnings.map((text, index) => <li key={index}>{text}</li>)}</ul>}
    <p className="muted small">Bounded view: up to 6 evidence-file lookups, 20 import records per lookup, 12 files and 18 arrows. This is not a complete repository map.</p>
    </details>
  </section>;
}

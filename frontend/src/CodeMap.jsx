import { useEffect, useId, useState } from 'react';
import { api } from './api.js';
import { buildCodeMap, evidenceFiles, MAP_LIMITS } from './codeMap.js';

function openEvidence(id) {
  const element = document.getElementById(`evidence-${id}`);
  if (element) element.open = true;
}

export default function CodeMap({ snapshotId, commitSha, evidence }) {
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
    x: column === 0 ? 20 : 490, y: 40 + row * 82, column,
  }])));
  const height = Math.max(...columns.map((nodes) => nodes.length), 1) * 82 + 45;
  const focused = graph.nodes.find((node) => node.id === selected);
  const related = graph.edges.filter((edge) => edge.source === selected || edge.target === selected);
  const byId = new Map(graph.nodes.map((node) => [node.id, node]));
  return <section className="code-map">
    <h4>Focused code map</h4>
    <p className="muted small">Evidence files and their direct import neighbors. A → B means A imports B. These are not function calls, execution order, or guaranteed change impacts.</p>
    <div className="map-scroll"><svg viewBox={`0 0 820 ${height}`} role="group" aria-label="File import map">
      <defs><marker id={marker} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="#7388a7" /></marker></defs>
      <text x="20" y="20" className="map-heading">Evidence files</text><text x="490" y="20" className="map-heading">Import neighbors</text>
      {graph.edges.map((edge) => {
        const source = positions.get(edge.source), target = positions.get(edge.target);
        const same = source.column === target.column;
        const sx = source.x + (source.column === 0 ? 310 : 0), tx = target.x + (target.column === 0 ? 310 : 0);
        const sy = source.y + 27, ty = target.y + 27;
        const bend = same ? (source.column === 0 ? 70 : -70) : (tx - sx) / 2;
        const self = edge.source === edge.target;
        const path = `M ${sx} ${sy - (self ? 10 : 0)} C ${sx + bend} ${sy - (self ? 25 : 0)}, ${same ? tx + bend : tx - bend} ${ty + (self ? 25 : 0)}, ${tx} ${ty + (self ? 10 : 0)}`;
        return <path key={edge.id} d={path} className={`map-edge ${edge.source === selected || edge.target === selected ? 'active' : ''}`} markerEnd={`url(#${marker})`}>
          <title>{byId.get(edge.source).path} imports {byId.get(edge.target).path}</title></path>;
      })}
      {graph.nodes.map((node) => {
        const point = positions.get(node.id);
        const label = node.path.length > 34 ? `…${node.path.slice(-33)}` : node.path;
        return <g key={node.id} className={`map-node ${node.evidence.length ? 'evidence' : ''} ${selected === node.id ? 'selected' : ''}`}
          role="button" tabIndex={0} aria-label={`Select ${node.path}`} aria-pressed={selected === node.id}
          onClick={() => setSelected(node.id)} onKeyDown={(event) => {
            if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); setSelected(node.id); }
          }} transform={`translate(${point.x}, ${point.y})`}>
          <title>{node.path}</title><rect width="310" height="54" rx="7" /><text x="12" y="23">{label}</text>
          <text x="12" y="42" className="map-caption">{node.evidence.length ? 'Read as source evidence' : 'Import context only'}</text>
        </g>;
      })}
    </svg></div>
    {focused && <div className="map-selection"><strong>{focused.path}</strong>
      {focused.evidence.length > 0 && <p className="small">Source windows: {focused.evidence.map((item) =>
        <a key={item.evidence_id} href={`#evidence-${item.evidence_id}`} onClick={() => openEvidence(item.evidence_id)}>[{item.evidence_id}] </a>)}</p>}
      {related.length === 0 && <p className="muted small">No resolved imports for this file are shown in this bounded view.</p>}
      <ul className="map-relations">{related.map((edge) => <li key={edge.id}><span>{byId.get(edge.source).path} → {byId.get(edge.target).path}</span>
        <span className="small"> Import declarations: {edge.sites.map((site, index) => <a key={index} href={site.sourceUrl} target="_blank" rel="noreferrer">line {site.line} ↗ </a>)}</span>
      </li>)}</ul>
    </div>}
    {graph.unresolved > 0 && <p className="muted small">{graph.unresolved} unresolved import records in the loaded pages have no target node. These may be external packages or unsupported resolution.</p>}
    {graph.warnings.length > 0 && <ul className="map-warnings">{graph.warnings.map((text, index) => <li key={index}>{text}</li>)}</ul>}
    <p className="muted small">Bounded view: up to 6 evidence-file lookups, 20 import records per lookup, 12 files and 18 arrows. This is not a complete repository map.</p>
  </section>;
}

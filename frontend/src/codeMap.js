export const MAP_LIMITS = { seeds: 6, nodes: 12, edges: 18, importsPerFile: 20 };

export function evidenceFiles(evidence) {
  const files = new Map();
  for (const item of evidence) {
    if (!files.has(item.file_id)) files.set(item.file_id, {
      id: item.file_id, path: item.path, evidence: [], sourceUrl: item.source_url,
    });
    files.get(item.file_id).evidence.push(item);
  }
  return [...files.values()];
}

export function buildCodeMap(evidence, pages) {
  const files = evidenceFiles(evidence);
  const known = new Map(files.map((file) => [file.id, file]));
  const seeds = files.slice(0, MAP_LIMITS.seeds);
  const nodes = new Map(seeds.map((file) => [file.id, file]));
  const edges = new Map();
  const seen = new Set();
  const unresolved = new Set();
  const warnings = [];
  let omitted = 0;
  if (files.length > seeds.length) warnings.push(`Only the first ${seeds.length} of ${files.length} evidence files were queried.`);
  const relations = [];
  pages.forEach(({ file, page, error }) => {
    if (error) { warnings.push(`Imports unavailable for ${file.path}: ${error}`); return; }
    if (page.total > page.items.length) warnings.push(`Only ${page.items.length} of ${page.total} import records were loaded for ${file.path}.`);
    relations.push(...page.items);
  });
  relations.sort((a, b) => a.source_path.localeCompare(b.source_path)
    || a.line - b.line || a.specifier.localeCompare(b.specifier));
  for (const relation of relations) {
    const siteKey = JSON.stringify([relation.source_file_id, relation.target_file_id, relation.line, relation.specifier]);
    if (seen.has(siteKey)) continue;
    seen.add(siteKey);
    if (!relation.resolved || !relation.target_file_id) { unresolved.add(siteKey); continue; }
    const pair = JSON.stringify([relation.source_file_id, relation.target_file_id]);
    const needed = [...new Set([relation.source_file_id, relation.target_file_id])].filter((id) => !nodes.has(id));
    if (nodes.size + needed.length > MAP_LIMITS.nodes || (!edges.has(pair) && edges.size >= MAP_LIMITS.edges)) {
      omitted += 1; continue;
    }
    for (const id of needed) {
      const path = id === relation.source_file_id ? relation.source_path : relation.target_path;
      nodes.set(id, known.get(id) || { id, path, evidence: [], sourceUrl: null });
    }
    if (!edges.has(pair)) edges.set(pair, {
      id: pair, source: relation.source_file_id, target: relation.target_file_id, sites: [],
    });
    edges.get(pair).sites.push({ line: relation.line, specifier: relation.specifier, sourceUrl: relation.source_url });
  }
  if (omitted) warnings.push(`${omitted} loaded import records were omitted to keep the map within ${MAP_LIMITS.nodes} files and ${MAP_LIMITS.edges} arrows.`);
  return { nodes: [...nodes.values()], edges: [...edges.values()], warnings, unresolved: unresolved.size };
}

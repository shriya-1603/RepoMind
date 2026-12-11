import React, { useState, useCallback, useMemo, useEffect } from 'react';
import { useSearchParams } from 'react-router-dom';
import { motion, AnimatePresence } from 'framer-motion';
import {
  ReactFlow,
  ReactFlowProvider,
  Controls,
  Background,
  BackgroundVariant,
  useNodesState,
  useEdgesState,
  useReactFlow,
} from '@xyflow/react';
import type { Node, Edge, NodeMouseHandler } from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import {
  Search, GitBranch,
  ChevronLeft, ChevronRight, Loader2,
  Database, RefreshCw, WifiOff, Layers,
  FlaskConical, Info,
} from 'lucide-react';

import CustomNode from '../components/CustomNode';
import CustomEdge, { EDGE_OUT_COLOR, EDGE_IN_COLOR } from '../components/CustomEdge';
import RealGraphNodeComponent, { realNodeTypeConfig } from '../components/RealGraphNode';
import SubsystemNode from '../components/SubsystemNode';
import NodeDetailsPanel, { RelationshipDetailsPanel } from '../components/NodeDetailsPanel';
import SubsystemDetailsPanel from '../components/SubsystemDetailsPanel';
import { OnboardingOverlay } from '../components/OnboardingOverlay';
import { ExplorerHeader } from '../components/ExplorerHeader';
import type { NavPathItem } from '../components/ExplorerHeader';

import { useRealGraphData } from '../hooks/useRealGraphData';
import type { RealGraphNode, RealGraphEdge, RepositoryActivityData } from '../services/repoApi';
import { getRepositoryActivity } from '../services/repoApi';
import { useRepo } from '../contexts/RepoContext';

import { useExplorerState } from '../hooks/useExplorerState';
import { useExplorerLayout } from '../hooks/useExplorerLayout';
import { useExplorerCamera } from '../hooks/useExplorerCamera';
import { ExplorerContext } from '../contexts/ExplorerContext';

// ── React Flow node/edge type registrations ───────────────────────────────────
const nodeTypes = {
  customNode: CustomNode,
  realNode: RealGraphNodeComponent,
  subsystemNode: SubsystemNode,
};
const edgeTypes = { customEdge: CustomEdge };


function buildSymbolFileMaps(
  rawNodes: RealGraphNode[],
  rawEdges: { source: string; target: string; type: string }[],
  fileNodes: RealGraphNode[],
) {
  const fnToFile = new globalThis.Map<string, string>();
  const classToFile = new globalThis.Map<string, string>();
  rawEdges.forEach(e => {
    if (e.type === 'FILE_CONTAINS_FUNCTION') fnToFile.set(e.target, e.source);
    if (e.type === 'FILE_CONTAINS_CLASS') classToFile.set(e.target, e.source);
  });
  const clean = (p: string) => p.replace(/\\/g, '/').replace(/^\.\//, '');
  const fileByPath = new globalThis.Map<string, string>();
  fileNodes.forEach(f => {
    const paths = [f.metadata.path as string, f.metadata.rel_path as string, f.id];
    paths.forEach(p => { if (p && !fileByPath.has(clean(p))) fileByPath.set(clean(p), f.id); });
  });
  rawNodes.forEach(n => {
    if (n.type !== 'function' && n.type !== 'class') return;
    const fp = (n.metadata.file_path as string) ?? (n.metadata.path as string) ?? '';
    if (!fp) return;
    const fileId = fileByPath.get(clean(fp));
    if (!fileId) return;
    if (n.type === 'function') fnToFile.set(n.id, fileId);
    else classToFile.set(n.id, fileId);
  });
  return { fnToFile, classToFile };
}

/** Max rows rendered in the explorer sidebar; large repos have tens of thousands of nodes. */
const SIDEBAR_RENDER_LIMIT = 300;

/** Lookup tables built once per graph, so views never scan every node per item. */
interface GraphIndex {
  byId: globalThis.Map<string, RealGraphNode>;
  /** file id → ids of the functions/classes it defines (from FILE_CONTAINS_* edges) */
  symbolsOfFile: globalThis.Map<string, string[]>;
  /** function/class id → id of the file that defines it */
  fileOfSymbol: globalThis.Map<string, string>;
  importsOf: globalThis.Map<string, Set<string>>;
  importedBy: globalThis.Map<string, Set<string>>;
  callersOf: globalThis.Map<string, RealGraphEdge[]>;
  calleesOf: globalThis.Map<string, RealGraphEdge[]>;
}

function buildGraphIndex(rawNodes: RealGraphNode[], rawEdges: RealGraphEdge[]): GraphIndex {
  const byId = new globalThis.Map<string, RealGraphNode>();
  rawNodes.forEach(n => byId.set(n.id, n));
  const symbolsOfFile = new globalThis.Map<string, string[]>();
  const fileOfSymbol = new globalThis.Map<string, string>();
  const importsOf = new globalThis.Map<string, Set<string>>();
  const importedBy = new globalThis.Map<string, Set<string>>();
  const callersOf = new globalThis.Map<string, RealGraphEdge[]>();
  const calleesOf = new globalThis.Map<string, RealGraphEdge[]>();
  const push = <T,>(m: globalThis.Map<string, T[]>, k: string, v: T) => {
    const arr = m.get(k); if (arr) arr.push(v); else m.set(k, [v]);
  };
  const add = (m: globalThis.Map<string, Set<string>>, k: string, v: string) => {
    const s = m.get(k); if (s) s.add(v); else m.set(k, new Set([v]));
  };
  rawEdges.forEach(e => {
    if (e.type === 'FILE_CONTAINS_FUNCTION' || e.type === 'FILE_CONTAINS_CLASS') {
      push(symbolsOfFile, e.source, e.target);
      fileOfSymbol.set(e.target, e.source);
    } else if (e.type === 'FILE_IMPORTS_FILE') {
      add(importsOf, e.source, e.target);
      add(importedBy, e.target, e.source);
    } else if (e.type === 'FUNCTION_CALLS_FUNCTION') {
      push(callersOf, e.target, e);
      push(calleesOf, e.source, e);
    }
  });
  // Symbols are sorted by where they appear in their file
  symbolsOfFile.forEach(ids => ids.sort((a, b) =>
    ((byId.get(a)?.metadata.line_number as number) ?? 0) - ((byId.get(b)?.metadata.line_number as number) ?? 0)));
  return { byId, symbolsOfFile, fileOfSymbol, importsOf, importedBy, callersOf, calleesOf };
}

/** Root-level tool configuration (lint, format, build config): hidden with tests by default. */
const CONFIG_FILE_RE = /(^|\/)(\.[^/]+rc(\.[a-z]+)?|[^/]*\.config(\.[a-z]+)*\.[a-z]+|[^/]*config(-[a-z]+)?\.(js|cjs|mjs|ts|json)|babel\.config[^/]*|jest\.[^/]*|vitest\.[^/]*|rollup\.[^/]*|webpack\.[^/]*|gulpfile[^/]*|Gruntfile[^/]*)$/i;

/** Lay items out in columns by dependency: things that mostly use others on the left,
 *  things that are mostly used (shared code) on the right. Items with no links go in a
 *  compact grid underneath. Order within a column follows the average position of
 *  neighbours, which keeps linked items near each other. */
function layeredLayout(
  ids: string[],
  links: { a: string; b: string; w: number }[],
  colGap = 300,
  rowGap = 112,
): globalThis.Map<string, { x: number; y: number }> {
  const pos = new globalThis.Map<string, { x: number; y: number }>();
  const idSet = new Set(ids);
  const out = new globalThis.Map<string, string[]>();
  const inn = new globalThis.Map<string, string[]>();
  const linked = new Set<string>();
  links.forEach(({ a, b }) => {
    if (!idSet.has(a) || !idSet.has(b) || a === b) return;
    (out.get(a) ?? out.set(a, []).get(a)!).push(b);
    (inn.get(b) ?? inn.set(b, []).get(b)!).push(a);
    linked.add(a); linked.add(b);
  });

  // Column = how much an item is used versus how much it uses (link weights).
  // Pure users (apps, entry points) go left, pure providers (shared code) go right.
  // Unlike a strict layering this stays stable when folders depend on each other in cycles.
  const inW = new globalThis.Map<string, number>();
  const outW = new globalThis.Map<string, number>();
  links.forEach(({ a, b, w }) => {
    if (!idSet.has(a) || !idSet.has(b) || a === b) return;
    outW.set(a, (outW.get(a) ?? 0) + w);
    inW.set(b, (inW.get(b) ?? 0) + w);
  });
  const linkedIds = ids.filter(id => linked.has(id));
  const nCols = Math.max(2, Math.min(6, Math.round(Math.sqrt(linkedIds.length) / 1.3)));
  const layers: string[][] = Array.from({ length: nCols }, () => []);
  linkedIds.forEach(id => {
    const i = inW.get(id) ?? 0, o = outW.get(id) ?? 0;
    const score = (i - o) / (i + o || 1); // -1 … 1
    layers[Math.min(nCols - 1, Math.round(((score + 1) / 2) * (nCols - 1)))].push(id);
  });

  // Order within layers: two barycentre sweeps
  const rank = new globalThis.Map<string, number>();
  layers.forEach(l => l.forEach((id, i) => rank.set(id, i)));
  const neighbours = (id: string) => [...(out.get(id) ?? []), ...(inn.get(id) ?? [])];
  for (let sweep = 0; sweep < 4; sweep++) {
    layers.forEach(l => {
      const bc = new globalThis.Map<string, number>();
      l.forEach(id => {
        const ns = neighbours(id).filter(n => rank.has(n));
        bc.set(id, ns.length ? ns.reduce((s, n) => s + rank.get(n)!, 0) / ns.length : rank.get(id)!);
      });
      l.sort((x, y) => bc.get(x)! - bc.get(y)!);
      l.forEach((id, i) => rank.set(id, i));
    });
  }

  // Very tall columns wrap into sub-columns so the map stays roughly landscape
  const maxRows = Math.max(5, Math.ceil(Math.sqrt(linkedIds.length) * 1.25));
  let x = 0;
  let tallest = 0;
  layers.filter(l => l.length).forEach(l => {
    const subCols = Math.max(1, Math.ceil(l.length / maxRows));
    const rows = Math.ceil(l.length / subCols);
    l.forEach((id, i) => {
      const sc = Math.floor(i / rows);
      const r = i % rows;
      pos.set(id, { x: x + sc * colGap * 0.85, y: (r - (rows - 1) / 2) * rowGap });
    });
    tallest = Math.max(tallest, rows);
    x += colGap * (1 + (subCols - 1) * 0.85);
  });

  // Unlinked items: grid below the layered part
  const loose = ids.filter(id => !linked.has(id));
  if (loose.length) {
    const cols = Math.max(4, Math.ceil(Math.sqrt(loose.length * 2)));
    const top = linkedIds.length ? ((tallest - 1) / 2) * rowGap + rowGap * 1.6 : 0;
    loose.forEach((id, i) => pos.set(id, { x: (i % cols) * (colGap * 0.85), y: top + Math.floor(i / cols) * rowGap }));
  }
  return pos;
}

// ── Loading overlays ──────────────────────────────────────────────────────────
const GraphLoadingOverlay: React.FC = () => (
  <div className="absolute inset-0 flex flex-col items-center justify-center z-10 pointer-events-none">
    <motion.div
      initial={{ opacity: 0, scale: 0.9 }}
      animate={{ opacity: 1, scale: 1 }}
      className="glass rounded-2xl px-8 py-6 border border-white/8 flex flex-col items-center gap-4 shadow-3xl bg-slate-950/85"
    >
      <div className="relative">
        <Loader2 size={28} className="text-[#FF6B1A] animate-spin" />
      </div>
      <div className="text-center">
        <div className="text-sm font-semibold text-slate-200 font-[Syne]">Loading System map</div>
        <div className="text-[11px] text-slate-500 mt-1 font-mono">Aligning subsystems...</div>
      </div>
    </motion.div>
  </div>
);

const GraphEmptyState: React.FC = () => (
  <div className="absolute inset-0 flex flex-col items-center justify-center z-10 pointer-events-none">
    <motion.div
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      className="glass rounded-2xl px-8 py-7 border border-white/8 flex flex-col items-center gap-3 shadow-3xl text-center max-w-xs bg-slate-950/85"
    >
      <Database size={28} className="text-slate-655" />
      <div>
        <div className="text-sm font-semibold text-slate-300 font-[Syne]">No Graph Data</div>
        <div className="text-[11px] text-slate-500 mt-1 leading-relaxed">
          Analyze a repository first to populate the system explorer.
        </div>
      </div>
    </motion.div>
  </div>
);

const GraphErrorState: React.FC<{ message: string; onRetry?: () => void }> = ({ message, onRetry }) => (
  <div className="absolute inset-0 flex flex-col items-center justify-center z-10 pointer-events-none">
    <motion.div
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      className="glass rounded-2xl px-8 py-7 border border-rose-500/20 flex flex-col items-center gap-3 shadow-3xl text-center max-w-sm pointer-events-auto bg-slate-950/85"
    >
      <div className="w-10 h-10 rounded-full bg-rose-500/10 border border-rose-500/20 flex items-center justify-center">
        <WifiOff size={18} className="text-rose-400" />
      </div>
      <div>
        <div className="text-sm font-semibold text-rose-300 font-[Syne]">Graph Unavailable</div>
        <div className="text-[11px] text-slate-500 mt-1 leading-relaxed font-mono">{message}</div>
      </div>
      {onRetry && (
        <button
          onClick={onRetry}
          className="flex items-center gap-2 px-4 py-2 bg-rose-500/10 hover:bg-rose-500/20 border border-rose-500/20 text-rose-300 rounded-xl text-xs font-semibold transition-all"
        >
          <RefreshCw size={12} /> Retry
        </button>
      )}
    </motion.div>
  </div>
);

// ── Graph Explorer Inner ──────────────────────────────────────────────────────
const GraphExplorerInner: React.FC = () => {
  const { analysisId, repoName } = useRepo();
  const { nodes: rawNodes, edges: rawEdges, loading, error, refetch } = useRealGraphData(analysisId);

  // ── Graph data validation diagnostic ────────────────────────────────────────
  useEffect(() => {
    if (rawNodes.length === 0) return;
    const typeCounts: Record<string, number> = {};
    rawNodes.forEach(n => { typeCounts[n.type] = (typeCounts[n.type] ?? 0) + 1; });
    console.info('[RepoMind] Graph loaded:', rawNodes.length, 'nodes', rawEdges.length, 'edges | types:', typeCounts);
  }, [rawNodes, rawEdges]);

  // View Mode: 'system' (Subsystem Map) or 'graph' (Flat Dependency Graph)
  const [viewMode] = useState<'system' | 'graph'>('system');
  const [isSidebarCollapsed, setIsSidebarCollapsed] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [filterType, setFilterType] = useState<string>('all');
  const [, setHoveredEdge] = useState<Edge | null>(null);
  const [hoveredNodeId, setHoveredNodeId] = useState<string | null>(null);

  // 1. Exploration hooks state
  const {
    expandedSubsystemId,
    selectedSubsystemId,
    selectedFileId,
    expandSubsystem,
    collapseSubsystem,
    selectSubsystem,
    selectFile,
    clearSelection: rawClearSelection
  } = useExplorerState();

  const clearSelection = useCallback(() => {
    rawClearSelection();
    setSelectedEdge(null);
  }, [rawClearSelection]);

  const isRealGraph = rawNodes.length > 0;
  // Progressive navigation trail state
  const [navPath, setNavPath] = useState<NavPathItem[]>([
    { id: 'system', label: 'Repository', type: 'system' }
  ]);

  // Selected entity state (class or function drill-down)
  const [selectedEntityId, setSelectedEntityId] = useState<string | null>(null);
  const [selectedEdge, setSelectedEdge] = useState<Edge | null>(null);

  // Progressive Disclosure: show sibling functions toggle for Level 3
  const [showSiblings, setShowSiblings] = useState(false);

  // Tests, docs and tool config are hidden from the map until asked for
  const [showTestsAndConfig, setShowTestsAndConfig] = useState(false);
  // How many items a "+N more" card has revealed, per view (key = view id + list name)
  const [revealLimits, setRevealLimits] = useState<Record<string, number>>({});
  const limitFor = useCallback((key: string, base: number) => revealLimits[key] ?? base, [revealLimits]);
  const [legendOpen, setLegendOpen] = useState(false);

  const graphIndex = useMemo(() => buildGraphIndex(rawNodes, rawEdges), [rawNodes, rawEdges]);

  // Detail panel slide collapse state
  const [isDetailsCollapsed, setIsDetailsCollapsed] = useState(false);
  const [isDetailsExpanded, setIsDetailsExpanded] = useState(false);

  // Git activity database cache
  const [gitActivity, setGitActivity] = useState<RepositoryActivityData | null>(null);
  
  // Multi-stop path search
  const [searchStops, setSearchStops] = useState<string[]>(['']);
  const [searchMode, setSearchMode] = useState<'single' | 'path'>('single');

  useEffect(() => {
    if (!analysisId) return;
    getRepositoryActivity(analysisId)
      .then(data => setGitActivity(data))
      .catch(err => console.error("Failed to load repo activity", err));
  }, [analysisId]);

  // 3. Progressive Codebase Exploration Projection Layer
  const projectedGraph = useMemo(() => {
    const current = navPath[navPath.length - 1];

    // Helper: add a node+edge pair safely
    const addNode = (
      map: globalThis.Map<string, Node>,
      id: string, label: string, type: string,
      x: number, y: number, metadata: Record<string, unknown> = {},
      extra: Record<string, unknown> = {}
    ) => {
      if (map.has(id)) return;
      map.set(id, { id, type: 'realNode', position: { x, y }, data: { label, type, metadata, ...extra } });
    };

    const addEdge = (
      map: globalThis.Map<string, Edge>,
      id: string, source: string, target: string,
      edgeType: string, label: string,
      properties: Record<string, any> = {}
    ) => {
      if (map.has(id)) return;
      map.set(id, { id, source, target, type: 'customEdge', data: { type: edgeType, label, properties } });
    };

    // Helper to match paths (absolute vs relative, backslash vs slash)
    // ──────────────────────────────────────────────────────────────────────────
    // LEVEL 1 — System / Repository Overview
    // Show top 15 files by centrality, with file→file import edges between them
    // ──────────────────────────────────────────────────────────────────────────
    // ──────────────────────────────────────────────────────────────────────────
    // LEVEL 0 — Multi-Node Stop-Based Search & Path Finder
    // ──────────────────────────────────────────────────────────────────────────
    if (current && current.type === 'multi-search') {
      const nodesMap = new globalThis.Map<string, Node>();
      const edgesMap = new globalThis.Map<string, Edge>();

      // Find matching nodes for each search query
      const matched = searchStops
        .map(q => q.trim().toLowerCase())
        .filter(Boolean)
        .map(q => rawNodes.find(n => n.label.toLowerCase().includes(q)))
        .filter((n): n is RealGraphNode => !!n);

      if (matched.length === 0) {
        return { nodes: [], edges: [] };
      }

      const mainNode = matched[0];
      const otherStops = matched.slice(1);

      // Build function/class to file lookup maps (indexed; a per-symbol scan of
      // every file froze the explorer on large repositories)
      const { fnToFile, classToFile } = buildSymbolFileMaps(rawNodes, rawEdges, rawNodes.filter(f => f.type === 'file'));

      // Build unified adjacency map (handles direct and projected file-to-file import connections)
      const unifiedAdjacency = new globalThis.Map<string, Set<string>>();
      const edgeMeta = new globalThis.Map<string, { type: string; label: string }>();

      const addAdjacency = (src: string, tgt: string, type: string, label: string) => {
        if (!unifiedAdjacency.has(src)) unifiedAdjacency.set(src, new Set());
        unifiedAdjacency.get(src)!.add(tgt);
        edgeMeta.set(`${src}|${tgt}`, { type, label });
      };

      rawEdges.forEach(e => {
        // Direct connections
        addAdjacency(e.source, e.target, e.type, e.type.toLowerCase().replace(/_/g, ' '));

        // Projected File-to-File imports
        if (e.type === 'FUNCTION_CALLS_FUNCTION') {
          const srcFile = fnToFile.get(e.source);
          const tgtFile = fnToFile.get(e.target);
          if (srcFile && tgtFile && srcFile !== tgtFile) {
            addAdjacency(srcFile, tgtFile, 'IMPORTS', 'imports');
          }
        }
        if (e.type === 'INHERITS_FROM') {
          const srcFile = classToFile.get(e.source);
          const tgtFile = classToFile.get(e.target);
          if (srcFile && tgtFile && srcFile !== tgtFile) {
            addAdjacency(srcFile, tgtFile, 'IMPORTS', 'imports');
          }
        }
      });

      const cx = 550, cy = 400;
      
      // 1. Place Main Node in Center
      addNode(nodesMap, mainNode.id, mainNode.label, mainNode.type, cx, cy, mainNode.metadata, { isFocused: true });

      // 2. Position other searched stops in a circle around center
      const rInner = 260;
      otherStops.forEach((n, idx) => {
        const angle = (idx / Math.max(otherStops.length, 1)) * Math.PI * 2 - Math.PI / 2;
        addNode(nodesMap, n.id, n.label, n.type, Math.cos(angle) * rInner + cx, Math.sin(angle) * rInner + cy, n.metadata);
      });

      // 3. Trace connections strictly between the matched searched stops (no duplicates)
      const pathEdges = new Set<string>();
      const seenPairs = new Set<string>();

      matched.forEach(n1 => {
        matched.forEach(n2 => {
          if (n1.id === n2.id) return;
          
          const pairKey = [n1.id, n2.id].sort().join('↔');
          if (seenPairs.has(pairKey)) return;

          // Check n1 -> n2 connection
          if (unifiedAdjacency.get(n1.id)?.has(n2.id)) {
            pathEdges.add(`${n1.id}|${n2.id}`);
            seenPairs.add(pairKey);
          }
        });
      });

      // Add connections / edges
      pathEdges.forEach(edgeKey => {
        const [src, tgt] = edgeKey.split('|');
        const meta = edgeMeta.get(edgeKey) ?? { type: 'IMPORTS', label: 'imports' };
        addEdge(edgesMap, `multi:${src}→${tgt}`, src, tgt, meta.type, meta.label);
      });

      return { nodes: Array.from(nodesMap.values()), edges: Array.from(edgesMap.values()) };
    }

    // ──────────────────────────────────────────────────────────────────────────
    // LEVEL 1 — Folder map of the WHOLE repository.
    // Every analyzed file belongs to exactly one node on screen: a sub-folder
    // (aggregated, with its file / function / class totals) or the file itself.
    // Edges are real import/call links between those nodes, counted.
    // Click a folder to open it; click a file for its detail view.
    // (This replaces a view that showed only the 35 "top" files.)
    // ──────────────────────────────────────────────────────────────────────────
    if (current.type === 'system' || current.type === 'folder') {
      let prefix = current.type === 'folder' ? current.id.replace(/^folder:/, '') : '';
      const pathOf = (n: RealGraphNode) =>
        ((n.metadata.rel_path as string) || (n.metadata.path as string) || n.label || '').replace(/\\/g, '/');
      const isAuxiliary = (n: RealGraphNode) => {
        const cat = (n.metadata.category as string) || 'source';
        return cat === 'test' || cat === 'docs' || CONFIG_FILE_RE.test(pathOf(n));
      };
      const fileNodes = rawNodes.filter(n => n.type === 'file' && (showTestsAndConfig || !isAuxiliary(n)));

      // A folder holding only one sub-folder would show a single box (flask: src/);
      // open such folders automatically (src/ → src/flask/).
      for (let depth = 0; depth < 8; depth++) {
        const rest = fileNodes.map(pathOf)
          .filter(p => !prefix || p.startsWith(prefix + '/'))
          .map(p => (prefix ? p.slice(prefix.length + 1) : p));
        if (!rest.length || rest.some(r => !r.includes('/'))) break;
        const heads = new Set(rest.map(r => r.split('/')[0]));
        if (heads.size !== 1) break;
        prefix = (prefix ? prefix + '/' : '') + [...heads][0];
      }

      // Assign each file under the prefix to a child bucket
      const childOfFile = new globalThis.Map<string, string>();
      const folderStats = new globalThis.Map<string, { files: number; functions: number; classes: number; source: number; test: number; docs: number }>();
      const directFiles: RealGraphNode[] = [];
      fileNodes.forEach(f => {
        const p = pathOf(f);
        if (prefix && !p.startsWith(prefix + '/')) return;
        const rest = prefix ? p.slice(prefix.length + 1) : p;
        const slash = rest.indexOf('/');
        if (slash === -1) {
          directFiles.push(f);
          childOfFile.set(f.id, f.id);
          return;
        }
        const folderPath = (prefix ? prefix + '/' : '') + rest.slice(0, slash);
        const key = `folder:${folderPath}`;
        childOfFile.set(f.id, key);
        const st = folderStats.get(key) ?? { files: 0, functions: 0, classes: 0, source: 0, test: 0, docs: 0 };
        st.files += 1;
        st.functions += (f.metadata.functions_count as number) || 0;
        st.classes += (f.metadata.classes_count as number) || 0;
        const cat = (f.metadata.category as string) || 'source';
        if (cat === 'test') st.test += 1; else if (cat === 'docs') st.docs += 1; else st.source += 1;
        folderStats.set(key, st);
      });

      // Real links between children: file imports, and calls between files
      const linkCounts = new globalThis.Map<string, { imports: number; calls: number }>();
      const bump = (a?: string, b?: string, kind: 'imports' | 'calls' = 'imports') => {
        if (!a || !b || a === b) return;
        const key = `${a}|${b}`;
        const c = linkCounts.get(key) ?? { imports: 0, calls: 0 };
        c[kind] += 1;
        linkCounts.set(key, c);
      };
      rawEdges.forEach(e => {
        if (e.type === 'FILE_IMPORTS_FILE') {
          bump(childOfFile.get(e.source), childOfFile.get(e.target), 'imports');
        } else if (e.type === 'FUNCTION_CALLS_FUNCTION' || e.type === 'FILE_CALLS_FUNCTION') {
          const sf = graphIndex.fileOfSymbol.get(e.source) ?? (e.source.startsWith('file:') ? e.source : undefined);
          const tf = graphIndex.fileOfSymbol.get(e.target);
          if (sf && tf) bump(childOfFile.get(sf), childOfFile.get(tf), 'calls');
        }
      });

      // Folders first, then files by how connected they are; a "+N more" card reveals the rest
      const viewKey = `files:${current.id}`;
      const fileCap = limitFor(viewKey, 60);
      const degree = new globalThis.Map<string, number>();
      linkCounts.forEach((c, key) => {
        const [a, b] = key.split('|');
        degree.set(a, (degree.get(a) ?? 0) + c.imports + c.calls);
        degree.set(b, (degree.get(b) ?? 0) + c.imports + c.calls);
      });
      const folders = Array.from(folderStats.entries()).sort((a, b) => b[1].files - a[1].files);
      const filesSorted = [...directFiles].sort((a, b) =>
        (degree.get(b.id) ?? 0) - (degree.get(a.id) ?? 0) || pathOf(a).localeCompare(pathOf(b)));
      const shownFiles = filesSorted.slice(0, fileCap);
      const hiddenFiles = filesSorted.length - shownFiles.length;

      const items: { id: string; label: string; type: string; metadata: Record<string, unknown> }[] = [
        ...folders.map(([key, st]) => ({
          id: key,
          label: key.replace(/^folder:/, '').split('/').pop() + '/',
          type: 'folder',
          metadata: {
            path: key.replace(/^folder:/, ''),
            file_count: st.files,
            functions_count: st.functions,
            classes_count: st.classes,
            source_files: st.source,
            test_files: st.test,
            docs_files: st.docs,
          },
        })),
        ...shownFiles.map(f => ({ id: f.id, label: f.label, type: 'file', metadata: f.metadata })),
      ];

      const shown = new Set(items.map(i => i.id));
      const visibleLinks = Array.from(linkCounts.entries())
        .filter(([key]) => { const [a, b] = key.split('|'); return shown.has(a) && shown.has(b); })
        .sort((x, y) => (y[1].imports + y[1].calls) - (x[1].imports + x[1].calls));
      const positions = layeredLayout(
        items.map(i => i.id),
        visibleLinks.map(([key, c]) => { const [a, b] = key.split('|'); return { a, b, w: c.imports + c.calls }; }),
      );

      const nodes: Node[] = items.map(it => ({
        id: it.id,
        type: 'realNode',
        position: positions.get(it.id) ?? { x: 0, y: 0 },
        data: { label: it.label, type: it.type, metadata: it.metadata },
      }));
      if (hiddenFiles > 0) {
        const maxY = Math.max(0, ...nodes.map(n => n.position.y));
        nodes.push({
          id: `more:${viewKey}`,
          type: 'realNode',
          position: { x: 0, y: maxY + 140 },
          data: { label: `Show more: ${shownFiles.length} of ${filesSorted.length} files shown`, displayName: `+${hiddenFiles} more files`, type: 'more', metadata: { more_key: viewKey, more_base: fileCap } },
        });
      }

      const edgesMap = new globalThis.Map<string, Edge>();
      // Strongest links first; cap so the map stays legible
      visibleLinks.slice(0, 400).forEach(([key, c]) => {
        const [a, b] = key.split('|');
        const parts: string[] = [];
        if (c.imports) parts.push(`${c.imports} import${c.imports === 1 ? '' : 's'}`);
        if (c.calls) parts.push(`${c.calls} call${c.calls === 1 ? '' : 's'}`);
        addEdge(edgesMap, `agg:${key}`, a, b, c.imports ? 'FILE_IMPORTS_FILE' : 'PROJECTED_DEPENDENCY', parts.join(', '), { imports: c.imports, calls: c.calls, aggregated: true });
      });

      return { nodes, edges: Array.from(edgesMap.values()) };
    }

    // ──────────────────────────────────────────────────────────────────────────
    // LEVEL 2 — File Detail View
    // Left: files that import it  |  Centre: the file, its functions and classes below
    // Right: files it imports. Every list is complete behind a "+N more" card.
    // ──────────────────────────────────────────────────────────────────────────
    if (current.type === 'file') {
      const fileId = current.id;
      const fileNode = graphIndex.byId.get(fileId);
      const nodesMap = new globalThis.Map<string, Node>();
      const edgesMap = new globalThis.Map<string, Edge>();
      const COL_X = 600, ROW = 92;

      addNode(nodesMap, fileId, fileNode?.label ?? fileId, 'file', 0, 0, fileNode?.metadata ?? {}, { isFocused: true });

      // Functions and classes this file defines, in source order (from its FILE_CONTAINS_* edges)
      const symKey = `symbols:${fileId}`;
      const symbolIds = graphIndex.symbolsOfFile.get(fileId) ?? [];
      const symLimit = limitFor(symKey, 24);
      const SYM_COLS = 2;
      symbolIds.slice(0, symLimit).forEach((sid, idx) => {
        const s = graphIndex.byId.get(sid);
        if (!s) return;
        addNode(nodesMap, s.id, s.label, s.type,
          (idx % SYM_COLS) * 250 - 125, 150 + Math.floor(idx / SYM_COLS) * ROW, s.metadata);
        addEdge(edgesMap, `contains:${fileId}→${s.id}`, fileId, s.id,
          s.type === 'class' ? 'FILE_CONTAINS_CLASS' : 'FILE_CONTAINS_FUNCTION', 'contains');
      });
      if (symbolIds.length > symLimit) {
        const rows = Math.ceil(symLimit / SYM_COLS);
        addNode(nodesMap, `more:${symKey}`, `Show more: ${symLimit} of ${symbolIds.length} symbols shown`, 'more',
          -125, 150 + rows * ROW, { more_key: symKey, more_base: symLimit }, { displayName: `+${symbolIds.length - symLimit} more` });
      }

      // Neighbouring files: imports (right) and imported-by (left).
      // Without import data, fall back to files linked by calls.
      let imports = Array.from(graphIndex.importsOf.get(fileId) ?? []);
      let importers = Array.from(graphIndex.importedBy.get(fileId) ?? []);
      let projected = false;
      if (imports.length === 0 && importers.length === 0) {
        projected = true;
        const outF = new Set<string>(), inF = new Set<string>();
        symbolIds.forEach(sid => {
          (graphIndex.calleesOf.get(sid) ?? []).forEach(e => {
            const f = graphIndex.fileOfSymbol.get(e.target); if (f && f !== fileId) outF.add(f);
          });
          (graphIndex.callersOf.get(sid) ?? []).forEach(e => {
            const f = graphIndex.fileOfSymbol.get(e.source); if (f && f !== fileId) inF.add(f);
          });
        });
        imports = Array.from(outF);
        importers = Array.from(inF);
      }
      if (!showTestsAndConfig) {
        const keep = (id: string) => {
          const n = graphIndex.byId.get(id);
          return !n || ((n.metadata.category as string) || 'source') === 'source';
        };
        imports = imports.filter(keep);
        importers = importers.filter(keep);
      }
      const byName = (a: string, b: string) => (graphIndex.byId.get(a)?.label ?? a).localeCompare(graphIndex.byId.get(b)?.label ?? b);
      imports.sort(byName);
      importers = importers.filter(id => !imports.includes(id)).sort(byName);

      const placeColumn = (ids: string[], side: 1 | -1, key: string, edgeDir: 'out' | 'in') => {
        const limit = limitFor(key, 12);
        const shownIds = ids.slice(0, limit).filter(id => graphIndex.byId.has(id));
        const total = shownIds.length + (ids.length > limit ? 1 : 0);
        const startY = -((total - 1) / 2) * ROW + 150;
        shownIds.forEach((id, idx) => {
          const n = graphIndex.byId.get(id)!;
          // Neighbours come from many folders: show "folder/file" so same-named files differ
          const parts = n.label.replace(/\\/g, '/').split('/');
          addNode(nodesMap, n.id, n.label, 'file', side * COL_X, startY + idx * ROW, n.metadata,
            { displayName: parts.slice(-2).join('/') });
          const [src, tgt] = edgeDir === 'out' ? [fileId, n.id] : [n.id, fileId];
          const real = !projected;
          addEdge(edgesMap, `${edgeDir}:${src}→${tgt}`, src, tgt,
            real ? 'FILE_IMPORTS_FILE' : 'PROJECTED_DEPENDENCY', real ? 'imports' : 'calls into',
            real ? {} : { confidence: 'inferred', resolution_method: 'projected' });
        });
        if (ids.length > limit) {
          addNode(nodesMap, `more:${key}`, `Show more: ${limit} of ${ids.length} files shown`, 'more',
            side * COL_X, startY + shownIds.length * ROW, { more_key: key, more_base: limit }, { displayName: `+${ids.length - limit} more` });
        }
      };
      placeColumn(imports, 1, `imports:${fileId}`, 'out');
      placeColumn(importers, -1, `importers:${fileId}`, 'in');

      return { nodes: Array.from(nodesMap.values()), edges: Array.from(edgesMap.values()) };
    }

    // ── LEVEL 3a: Function Detail ──
    // Top: siblings from the same file (optional) | Left: callers | Centre | Right: callees
    if (current.type === 'function') {
      const fnId = current.id;
      const fnNode = graphIndex.byId.get(fnId);
      const nodesMap = new globalThis.Map<string, Node>();
      const edgesMap = new globalThis.Map<string, Edge>();
      const ROW = 100, COL_X = 420;

      addNode(nodesMap, fnId, fnNode?.label ?? fnId.split(':').pop() ?? fnId,
        'function', 0, 0, fnNode?.metadata ?? {}, { isFocused: true });

      const fnFileId = graphIndex.fileOfSymbol.get(fnId);
      if (fnFileId && showSiblings) {
        const siblings = (graphIndex.symbolsOfFile.get(fnFileId) ?? [])
          .filter(id => id !== fnId && graphIndex.byId.get(id)?.type === 'function')
          .slice(0, 8);
        const totalW = Math.max(siblings.length - 1, 0) * 230;
        siblings.forEach((sid, idx) => {
          const s = graphIndex.byId.get(sid)!;
          addNode(nodesMap, s.id, s.label, 'function', -totalW / 2 + idx * 230, -260, s.metadata, { dimmed: true });
          addEdge(edgesMap, `sibling:${fnId}|${s.id}`, fnId, s.id, 'SIBLING_FUNCTION', 'sibling');
        });
      }

      const column = (edges: RealGraphEdge[], pick: 'source' | 'target', side: 1 | -1, key: string) => {
        const ids = Array.from(new Set(edges.map(e => e[pick]))).filter(id => id !== fnId && graphIndex.byId.has(id));
        const limit = limitFor(key, 12);
        const shownIds = ids.slice(0, limit);
        const total = shownIds.length + (ids.length > limit ? 1 : 0);
        const startY = -((total - 1) / 2) * ROW;
        shownIds.forEach((id, idx) => {
          const n = graphIndex.byId.get(id)!;
          addNode(nodesMap, n.id, n.label, n.type, side * COL_X, startY + idx * ROW, n.metadata);
          const raw = edges.find(e => e[pick] === id);
          const [src, tgt] = pick === 'source' ? [id, fnId] : [fnId, id];
          addEdge(edgesMap, `${pick}:${src}|${tgt}`, src, tgt, 'FUNCTION_CALLS_FUNCTION', 'calls', raw?.properties);
        });
        if (ids.length > limit) {
          addNode(nodesMap, `more:${key}`, `Show more: ${limit} of ${ids.length} shown`, 'more',
            side * COL_X, startY + shownIds.length * ROW, { more_key: key, more_base: limit }, { displayName: `+${ids.length - limit} more` });
        }
      };
      column(graphIndex.callersOf.get(fnId) ?? [], 'source', -1, `callers:${fnId}`);
      column(graphIndex.calleesOf.get(fnId) ?? [], 'target', 1, `callees:${fnId}`);

      return { nodes: Array.from(nodesMap.values()), edges: Array.from(edgesMap.values()) };
    }

    // ── LEVEL 3b: Class Detail ──
    // Above: parent classes | Centre | Right: subclasses | Below: methods grid
    if (current.type === 'class') {
      const classId = current.id;
      const classNode = graphIndex.byId.get(classId);
      const nodesMap = new globalThis.Map<string, Node>();
      const edgesMap = new globalThis.Map<string, Edge>();

      addNode(nodesMap, classId, classNode?.label ?? classId.split(':').pop() ?? classId,
        'class', 0, 0, classNode?.metadata ?? {}, { isFocused: true });

      // Methods: functions in the same file whose class is this one
      const classFile = graphIndex.fileOfSymbol.get(classId);
      const methodKey = `methods:${classId}`;
      const methods = (classFile ? graphIndex.symbolsOfFile.get(classFile) ?? [] : [])
        .map(id => graphIndex.byId.get(id)!)
        .filter(n => n && n.type === 'function' && (n.metadata.class_name as string) === classNode?.label);
      const mLimit = limitFor(methodKey, 18);
      const cols = 3;
      methods.slice(0, mLimit).forEach((m, idx) => {
        addNode(nodesMap, m.id, m.label, 'function', (idx % cols - 1) * 240, 170 + Math.floor(idx / cols) * 100, m.metadata);
        addEdge(edgesMap, `method:${classId}|${m.id}`, classId, m.id, 'CLASS_CONTAINS_FUNCTION', 'method');
      });
      if (methods.length > mLimit) {
        addNode(nodesMap, `more:${methodKey}`, `Show more: ${mLimit} of ${methods.length} methods shown`, 'more',
          -240, 170 + Math.ceil(mLimit / cols) * 100, { more_key: methodKey, more_base: mLimit }, { displayName: `+${methods.length - mLimit} more` });
      }

      const inherits = (t: string) => t === 'INHERITS_FROM' || t === 'CLASS_INHERITS_CLASS';
      rawEdges.filter(e => inherits(e.type) && e.source === classId).slice(0, 4)
        .forEach((e, idx) => {
          const p = graphIndex.byId.get(e.target);
          if (!p || nodesMap.has(p.id)) return;
          addNode(nodesMap, p.id, p.label, 'class', idx * 240 - 120, -200, p.metadata);
          addEdge(edgesMap, `parent:${e.id}`, e.source, e.target, 'INHERITS_FROM', 'inherits');
        });

      const childEdges = rawEdges.filter(e => inherits(e.type) && e.target === classId);
      const shownChildren = childEdges.slice(0, 8);
      const childStartY = -((shownChildren.length - 1) / 2) * 100;
      shownChildren.forEach((e, idx) => {
        const ch = graphIndex.byId.get(e.source);
        if (!ch || nodesMap.has(ch.id)) return;
        addNode(nodesMap, ch.id, ch.label, 'class', 480, childStartY + idx * 100, ch.metadata);
        addEdge(edgesMap, `child:${e.id}`, e.source, e.target, 'INHERITS_FROM', 'inherited by');
      });

      return { nodes: Array.from(nodesMap.values()), edges: Array.from(edgesMap.values()) };
    }

    return { nodes: [], edges: [] };

  }, [navPath, rawNodes, rawEdges, showSiblings, searchStops, graphIndex, showTestsAndConfig, limitFor]);



  // Layout hook for subsystem minimap
  const { subsystems, layoutNodes } = useExplorerLayout(
    rawNodes.length > 0 ? rawNodes : [],
    rawEdges.length > 0 ? rawEdges : [],
    viewMode === 'system' ? expandedSubsystemId : null
  );

  // Camera controls
  const { zoomToNode, resetCamera } = useExplorerCamera();

  const [localNodes, setLocalNodes, onNodesChange] = useNodesState<Node>([]);
  const [localEdges, setLocalEdges, onEdgesChange] = useEdgesState<Edge>([]);
  const { fitView } = useReactFlow();
  // Store fitView in a ref so it's not a useEffect dep (React Flow guarantees it's stable)
  const fitViewRef = React.useRef(fitView);
  React.useEffect(() => { fitViewRef.current = fitView; });
  // Width of the details panel over the right of the canvas (set each render below),
  // so fitting the view never puts the focused node underneath it.
  const panelWidthRef = React.useRef(0);
  const fitGraph = useCallback((opts: { nodes?: { id: string }[]; duration?: number } = {}) => {
    fitViewRef.current?.({
      nodes: opts.nodes,
      duration: opts.duration ?? 500,
      maxZoom: 1.25,
      padding: { top: '120px', bottom: '56px', left: '72px', right: `${panelWidthRef.current + 56}px` },
    });
  }, []);

  // Sync projected graph to React Flow — runs only when projectedGraph changes
  useEffect(() => {
    setLocalNodes(projectedGraph.nodes as any);
    setLocalEdges(projectedGraph.edges as any);
    if (projectedGraph.nodes.length > 0) {
      // Delay allows React Flow to measure node dimensions before fitting viewport
      const t = setTimeout(() => fitGraph({ duration: 400 }), 220);
      return () => clearTimeout(t);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectedGraph]);

  // Alias for ReactFlow component
  const nodes = localNodes;
  const processedEdges = useMemo(() => {
    const activeNodeId = hoveredNodeId || selectedEntityId || selectedFileId;
    return localEdges.map(edge => {
      const isConnected = activeNodeId && (edge.source === activeNodeId || edge.target === activeNodeId);
      const direction = !activeNodeId ? undefined
        : edge.source === activeNodeId ? 'out'
        : edge.target === activeNodeId ? 'in'
        : undefined;
      return {
        ...edge,
        data: {
          ...edge.data,
          direction,
          isHighlighted: isConnected,
          opacity: activeNodeId 
            ? (isConnected ? 0.95 : 0.04) 
            : 0.12 // Faint default opacity to avoid clutter
        }
      };
    });
  }, [localEdges, hoveredNodeId, selectedEntityId, selectedFileId]);

  const edges = processedEdges;

  // Dynamic Navigation Driller
  const handleExploreNode = useCallback((
    id: string, 
    type: 'file' | 'class' | 'function' | 'folder', 
    focusTarget?: 'center' | 'containment' | 'dependencies'
  ) => {
    setIsDetailsCollapsed(false);
    const matchedNode = rawNodes.find(n => n.id === id);
    const label = type === 'folder'
      ? id.replace(/^folder:/, '').split('/').pop() + '/'
      : (matchedNode?.label ?? id).split('/').pop() ?? id;
    if (type === 'folder') {
      setNavPath(prev => {
        const existsIdx = prev.findIndex(item => item.id === id);
        if (existsIdx !== -1) return prev.slice(0, existsIdx + 1);
        // Keep the trail as Repository › parent folders › this folder
        const base = prev.filter(item => item.type === 'system' || (item.type === 'folder' && id.startsWith(item.id + '/')));
        return [...base, { id, label, type: 'folder' }];
      });
      selectFile(null);
      setSelectedEntityId(null);
      return;
    }
    
    if (!focusTarget) {
      setShowSiblings(false);
    }

    setNavPath(prev => {
      const existsIdx = prev.findIndex(item => item.id === id);
      if (existsIdx !== -1) {
        return prev.slice(0, existsIdx + 1);
      }
      return [...prev, { id, label, type }];
    });

    if (type === 'file') {
      selectFile(id);
      setSelectedEntityId(null);
    } else {
      setSelectedEntityId(id);
    }

    // Focus buttons in the panel fit just those parts of the view
    if (focusTarget === 'containment' || focusTarget === 'dependencies') {
      setTimeout(() => {
        const targets = localNodes.filter(n => focusTarget === 'containment'
          ? (n.data?.type === 'function' || n.data?.type === 'class')
          : (n.data?.type === 'file' && n.id !== id));
        if (targets.length > 0) fitGraph({ nodes: [{ id }, ...targets], duration: 600 });
      }, 100);
    }
  }, [rawNodes, selectFile, localNodes, fitGraph]);

  // Breadcrumbs Trail click handler
  const handleBreadcrumbClick = useCallback((idx: number) => {
    // Reset sibling functions visibility on breadcrumb jump
    setShowSiblings(false);

    setNavPath(prev => {
      const sliced = prev.slice(0, idx + 1);
      const target = sliced[sliced.length - 1];
      if (target.id === 'system' || target.type === 'folder') {
        selectFile(null);
        setSelectedEntityId(null);
      } else if (target.type === 'file') {
        selectFile(target.id);
        setSelectedEntityId(null);
      } else {
        setSelectedEntityId(target.id);
      }
      return sliced;
    });
  }, [selectFile]);

  // ── The current view lives in the URL (?node=…), so views can be shared and Back works ──
  const [searchParams, setSearchParams] = useSearchParams();
  const buildTrail = useCallback((id: string): NavPathItem[] | null => {
    const root: NavPathItem = { id: 'system', label: 'Repository', type: 'system' };
    const folderTrail = (path: string) => {
      const parts = path.split('/').filter(Boolean);
      return parts.map((_, i) => ({ id: `folder:${parts.slice(0, i + 1).join('/')}`, label: parts[i] + '/', type: 'folder' as const }));
    };
    const fileTrail = (fileId: string): NavPathItem[] | null => {
      const f = graphIndex.byId.get(fileId);
      if (!f) return null;
      const p = ((f.metadata.rel_path as string) || (f.metadata.path as string) || f.label).replace(/\\/g, '/');
      const dir = p.includes('/') ? p.slice(0, p.lastIndexOf('/')) : '';
      return [...folderTrail(dir), { id: fileId, label: p.split('/').pop() ?? p, type: 'file' }];
    };
    if (id === 'system') return [root];
    if (id.startsWith('folder:')) return [root, ...folderTrail(id.slice(7))];
    const n = graphIndex.byId.get(id);
    if (!n) return null;
    if (n.type === 'file') { const t = fileTrail(id); return t ? [root, ...t] : null; }
    if (n.type === 'function' || n.type === 'class') {
      const fileId = graphIndex.fileOfSymbol.get(id);
      const t = fileId ? fileTrail(fileId) : [];
      return [root, ...(t ?? []), { id, label: n.label, type: n.type }];
    }
    return null;
  }, [graphIndex]);

  const currentViewId = navPath[navPath.length - 1]?.id ?? 'system';
  const urlViewId = searchParams.get('node') ?? 'system';
  const lastSyncedRef = React.useRef<string | null>(null);
  // URL → view (first load with a link, and Back/Forward)
  useEffect(() => {
    if (!isRealGraph || urlViewId === currentViewId || urlViewId === lastSyncedRef.current) return;
    const trail = buildTrail(urlViewId);
    lastSyncedRef.current = urlViewId;
    if (!trail) return;
    // Syncing from the URL (an external store) is what this effect is for
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setNavPath(trail);
    const last = trail[trail.length - 1];
    if (last.type === 'file') { selectFile(last.id); setSelectedEntityId(null); }
    else if (last.type === 'function' || last.type === 'class') { selectFile(null); setSelectedEntityId(last.id); }
    else { selectFile(null); setSelectedEntityId(null); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [urlViewId, isRealGraph, buildTrail]);
  // View → URL (each drill-down is a history entry)
  useEffect(() => {
    if (!isRealGraph || currentViewId === 'multi-search') return;
    if (currentViewId === urlViewId) { lastSyncedRef.current = currentViewId; return; }
    if (lastSyncedRef.current === urlViewId || lastSyncedRef.current === null) {
      lastSyncedRef.current = currentViewId;
      const next = new URLSearchParams(searchParams);
      if (currentViewId === 'system') next.delete('node'); else next.set('node', currentViewId);
      setSearchParams(next);
    }
    // Runs only when the view changes, never because the graph finished loading
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentViewId]);

  const selectedSubsystem = useMemo(() => {
    return subsystems.find(s => s.id === selectedSubsystemId) || null;
  }, [subsystems, selectedSubsystemId]);

  const selectedFileNode = useMemo(() => {
    return selectedFileId ? graphIndex.byId.get(selectedFileId) ?? null : null;
  }, [graphIndex, selectedFileId]);

  const selectedEntityNode = useMemo(() => {
    return selectedEntityId ? graphIndex.byId.get(selectedEntityId) ?? null : null;
  }, [graphIndex, selectedEntityId]);

  const panelVisible = !!(selectedSubsystem || selectedFileNode || selectedEntityNode || selectedEdge) && !isDetailsCollapsed;
  const panelWidth = panelVisible ? (isDetailsExpanded ? 650 : 380) : 0;
  // Re-fit when the panel opens, closes or changes width
  const prevPanelWidth = React.useRef(panelWidth);
  useEffect(() => {
    panelWidthRef.current = panelWidth;
    if (prevPanelWidth.current === panelWidth) return;
    prevPanelWidth.current = panelWidth;
    const t = setTimeout(() => fitGraph({ duration: 350 }), 320);
    return () => clearTimeout(t);
  }, [panelWidth, fitGraph]);

  const getLatestCommitForNode = useCallback((n: RealGraphNode | null) => {
    if (!n || !gitActivity || !gitActivity.recentCommits) return null;
    const meta = n.metadata || {};
    const filePath = (meta.file_path as string) ?? (meta.path as string) ?? (n.id.includes(':') ? n.id.split(':')[0] : n.id);
    if (!filePath) return null;

    const clean = (p: string) => p.replace(/\\/g, '/').toLowerCase();
    const cPath = clean(filePath);

    return gitActivity.recentCommits.find(c => 
      c.filesChanged?.some(fc => {
        const cFc = clean(fc);
        return cFc === cPath || cPath.endsWith('/' + cFc) || cFc.endsWith('/' + cPath);
      })
    ) || null;
  }, [gitActivity]);

  const getCommitsForNode = useCallback((n: RealGraphNode | null) => {
    if (!n || !gitActivity || !gitActivity.recentCommits) return [];
    const meta = n.metadata || {};
    const filePath = (meta.file_path as string) ?? (meta.path as string) ?? (n.id.includes(':') ? n.id.split(':')[0] : n.id);
    if (!filePath) return [];

    const clean = (p: string) => p.replace(/\\/g, '/').toLowerCase();
    const cPath = clean(filePath);

    return gitActivity.recentCommits.filter(c => 
      c.filesChanged?.some(fc => {
        const cFc = clean(fc);
        return cFc === cPath || cPath.endsWith('/' + cFc) || cFc.endsWith('/' + cPath);
      })
    );
  }, [gitActivity]);

  // Sidebar list filters
  const sidebarNodes = useMemo(() => {
    const q = searchQuery.toLowerCase();
    return rawNodes.filter(n =>
      (filterType === 'all' || n.type === filterType) &&
      (q === '' || n.label.toLowerCase().includes(q) || (n.metadata.file_path as string | undefined)?.toLowerCase().includes(q))
    );
  }, [rawNodes, searchQuery, filterType]);


  // Node click handler
  const onNodeClick: NodeMouseHandler = useCallback((_event, node) => {
    setSelectedEdge(null);
    const isSubsystemNode = node.id.startsWith('subsystem:');
    if (isSubsystemNode) {
      const subId = node.id.replace('subsystem:', '');
      selectSubsystem(subId);
    } else {
      const nodeType = node.data?.type ?? 'file';
      if (node.id.startsWith('more:')) {
        // Reveal the next batch of a capped list
        const meta = (node.data?.metadata ?? {}) as { more_key?: string; more_base?: number };
        if (meta.more_key) {
          const key = meta.more_key;
          const base = meta.more_base ?? 0;
          setRevealLimits(prev => ({ ...prev, [key]: base + Math.max(base, 12) }));
        }
        return;
      }
      handleExploreNode(node.id, nodeType as 'file' | 'class' | 'function' | 'folder');
    }
  }, [selectSubsystem, handleExploreNode, setSelectedEdge]);

  // Edge click handler
  const onEdgeClick = useCallback((_event: React.MouseEvent, edge: Edge) => {
    rawClearSelection();
    setSelectedEntityId(null);
    setSelectedEdge(edge);
  }, [rawClearSelection]);

  // Trigger search actions: center, expand, and spotlight
  const triggerSearch = (query: string) => {
    const cleanQuery = query.trim().toLowerCase();
    if (!cleanQuery) return;

    const matchedNode = rawNodes.find(n => n.label.toLowerCase().includes(cleanQuery));
    if (matchedNode) {
      handleExploreNode(matchedNode.id, matchedNode.type as any);
    }
  };

  const triggerMultiSearch = () => {
    const matched = searchStops
      .map(q => q.trim().toLowerCase())
      .filter(Boolean)
      .map(q => rawNodes.find(n => n.label.toLowerCase().includes(q)))
      .filter(Boolean);

    if (matched.length === 0) return;

    setNavPath([
      { id: 'multi-search', label: 'Multi-Search Trace', type: 'multi-search' }
    ]);
    
    // Fit view to the search stops
    setTimeout(() => {
      fitGraph({ duration: 600 });
    }, 200);
  };

  const clearMultiSearch = () => {
    setSearchStops(['']);
    setNavPath([{ id: 'system', label: 'Repository', type: 'system' }]);
    selectFile(null);
    setSelectedEntityId(null);
  };

  const typeFilters = useMemo(() => {
    if (isRealGraph) {
      return ['all', ...new Set(rawNodes.map(n => n.type as string))];
    }
    return ['all', 'component', 'hook', 'util', 'type', 'context', 'api'];
  }, [isRealGraph, rawNodes]);

  const nodesSearchFiltered = useMemo(() => {
    const q = searchQuery.toLowerCase();
    if (isRealGraph) {
      return rawNodes.filter(n =>
        q === '' || n.label.toLowerCase().includes(q) || (n.metadata.file_path as string | undefined)?.toLowerCase().includes(q)
      );
    }
    return [];
  }, [isRealGraph, rawNodes, searchQuery]);

  const typeFilterCounts = useMemo(() => {
    const counts: Record<string, number> = { all: nodesSearchFiltered.length };
    nodesSearchFiltered.forEach(n => {
      const t = n.type as string;
      counts[t] = (counts[t] ?? 0) + 1;
    });
    return counts;
  }, [nodesSearchFiltered]);

  return (
    <ExplorerContext.Provider
      value={{
        expandedSubsystemId,
        expandSubsystem,
        collapseSubsystem,
        zoomToNode,
        resetCamera,
        layoutNodes
      }}
    >
      <div className="flex h-full relative font-sans">
        <OnboardingOverlay />

        {/* Left Sidebar */}
        <motion.div
          animate={{ width: isSidebarCollapsed ? 56 : 260 }}
          className="glass border-r border-[#222222] bg-[#0E0E0E] flex flex-col flex-shrink-0 z-10 relative overflow-hidden"
        >
          {isSidebarCollapsed ? (
            <div className="flex flex-col items-center py-4 gap-6 h-full">
              <button
                onClick={() => setIsSidebarCollapsed(false)}
                className="p-1.5 rounded-lg border border-[#222222] bg-[#131313] text-[#A0A0A0] hover:text-[#F5F5F5] transition-colors"
                title="Expand Sidebar"
              >
                <ChevronRight size={14} />
              </button>
              <div className="w-full border-t border-[#222222] my-1" />
              <div className="flex flex-col items-center gap-4 text-[#A0A0A0] font-mono text-[10px]">
                <GitBranch size={16} className="text-[#FF6B1A]" />
                <span>{rawNodes.length} N</span>
              </div>
            </div>
          ) : (
            <>
              <div className="p-3 border-b border-[#222222] bg-white/[0.01]">
                <div className="flex items-center gap-2 mb-3">
                  <div className="w-7 h-7 rounded-full bg-blue-500/10 flex items-center justify-center text-blue-400 border border-blue-500/20 flex-shrink-0">
                    <GitBranch size={13} />
                  </div>
                  <span className="text-[12px] font-bold text-slate-200 truncate max-w-[125px] font-mono" title={repoName || 'Explorer'}>
                    {repoName || 'Explorer'}
                  </span>
                  <button
                    onClick={() => setIsSidebarCollapsed(true)}
                    className="p-1.5 rounded-lg border border-[#222222] bg-[#0E0E12] text-[#A0A0A0] hover:text-[#F5F5F5] ml-auto transition-colors"
                    title="Collapse Sidebar"
                  >
                    <ChevronLeft size={13} />
                  </button>
                </div>
                
                <div className="flex items-center gap-4 text-[10px] text-slate-400 font-mono my-3 px-1">
                  <div className="flex items-center gap-1.5">
                    <span className="w-1.5 h-1.5 rounded-full bg-[#10B981]" />
                    <span>Nodes: {rawNodes.length}</span>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <span className="w-1.5 h-1.5 rounded-full bg-[#3B82F6]" />
                    <span>Edges: {rawEdges.length}</span>
                  </div>
                </div>

                {/* Search & Pathfinder Switcher */}
                <div className="grid grid-cols-2 border border-white/5 rounded-xl p-0.5 bg-[#0B0B0F] mb-3">
                  <button
                    onClick={() => setSearchMode('single')}
                    className={`text-[9px] py-1.5 font-bold uppercase tracking-wider rounded-lg transition-all font-mono ${
                      searchMode === 'single' ? 'bg-[#141b2e] border border-blue-500/20 text-[#60a5fa] shadow-sm' : 'text-slate-500 hover:text-slate-300 border border-transparent'
                    }`}
                  >
                    Single Search
                  </button>
                  <button
                    onClick={() => setSearchMode('path')}
                    className={`text-[9px] py-1.5 font-bold uppercase tracking-wider rounded-lg transition-all font-mono ${
                      searchMode === 'path' ? 'bg-[#141b2e] border border-blue-500/20 text-[#60a5fa] shadow-sm' : 'text-slate-500 hover:text-slate-300 border border-transparent'
                    }`}
                  >
                    Path Finder
                  </button>
                </div>

                {searchMode === 'single' ? (
                  <div className="relative">
                    <Search size={11} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
                    <input
                      value={searchQuery}
                      onChange={e => setSearchQuery(e.target.value)}
                      onKeyDown={e => e.key === 'Enter' && triggerSearch(searchQuery)}
                      placeholder="Search & Focus..."
                      className="w-full bg-[#0B0B0F] border border-white/5 rounded-xl pl-8 pr-3 py-1.5 text-[10.5px] text-slate-300 placeholder-slate-650 focus:outline-none focus:border-blue-500/40 transition-colors font-mono"
                    />
                  </div>
                ) : (
                  <div className="flex flex-col gap-2 bg-white/[0.01] border border-white/5 rounded-xl p-2.5">
                    {searchStops.map((stop, idx) => (
                      <div key={idx} className="flex items-center gap-1.5 relative">
                        <Search size={10} className="absolute left-2.5 text-slate-550" />
                        <input
                          value={stop}
                          onChange={e => {
                            const newStops = [...searchStops];
                            newStops[idx] = e.target.value;
                            setSearchStops(newStops);
                          }}
                          placeholder={idx === 0 ? "Start (Main Node)..." : `Stop ${idx + 1}...`}
                          className="w-full bg-[#0B0B0F] border border-white/5 rounded-lg pl-7 pr-7 py-1.5 text-[10.5px] text-slate-300 placeholder-slate-600 focus:outline-none focus:border-blue-500/40 transition-all font-mono"
                        />
                        {searchStops.length > 1 && (
                          <button
                            onClick={() => {
                              const newStops = searchStops.filter((_, sIdx) => sIdx !== idx);
                              setSearchStops(newStops);
                            }}
                            className="absolute right-2.5 text-slate-550 hover:text-rose-500 text-[10px] p-0.5 rounded transition-colors"
                            title="Remove Stop"
                          >
                            ×
                          </button>
                        )}
                      </div>
                    ))}
                    <div className="flex gap-2 mt-1">
                      <button
                        onClick={() => setSearchStops([...searchStops, ''])}
                        className="flex-1 text-[9px] font-bold py-1.5 rounded-lg bg-white/[0.03] border border-white/5 text-slate-400 hover:text-slate-200 transition-colors uppercase tracking-wider"
                      >
                        + Add Stop
                      </button>
                      <button
                        onClick={triggerMultiSearch}
                        className="flex-1 text-[9px] font-bold py-1.5 rounded-lg bg-[#FF6B1A] text-[#04050A] hover:bg-[#ff8033] transition-colors uppercase tracking-wider shadow-md hover:shadow-lg"
                      >
                        Trace Path
                      </button>
                    </div>
                    {navPath[0]?.id === 'multi-search' && (
                      <button
                        onClick={clearMultiSearch}
                        className="w-full text-[9px] font-bold py-1.5 rounded-lg bg-rose-500/10 border border-rose-500/20 text-rose-455 hover:bg-rose-500/20 transition-colors uppercase tracking-wider"
                      >
                        Clear Pathfinder
                      </button>
                    )}
                  </div>
                )}

                <div className="text-[10px] font-bold text-slate-500 uppercase tracking-widest mb-2 mt-4 font-mono px-1">FILTER CLASS</div>
                <div className="grid grid-cols-2 gap-2 mt-1">
                  {typeFilters.map(t => {
                    const isActive = filterType === t;
                    const count = typeFilterCounts[t] ?? 0;
                    return (
                      <button
                        key={t}
                        onClick={() => setFilterType(t)}
                        className={`flex flex-col items-start p-2 rounded-xl border text-left transition-all ${
                          isActive
                            ? 'bg-[#131b2e] border-blue-500/30 text-blue-400'
                            : 'bg-[#0B0B0F] border-white/5 text-slate-400 hover:bg-white/[0.02]'
                        }`}
                      >
                        <span className={`text-[10px] font-bold uppercase tracking-wider ${isActive ? 'text-blue-400' : 'text-slate-300'}`}>
                          {t}
                        </span>
                        <span className="text-[9px] text-slate-500 mt-0.5 font-mono">
                          {count} items
                        </span>
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="flex-1 overflow-y-auto p-2 space-y-0.5 bg-white/[0.005]">
                {loading ? (
                  Array.from({ length: 6 }).map((_, i) => (
                    <div key={i} className="shimmer h-8 rounded-lg mx-0.5" />
                  ))
                ) : isRealGraph ? (
                  <>
                  {sidebarNodes.length > SIDEBAR_RENDER_LIMIT && (
                    <div className="px-2.5 py-1.5 text-[10px] text-slate-500">
                      Showing {SIDEBAR_RENDER_LIMIT.toLocaleString()} of {sidebarNodes.length.toLocaleString()}. Search or filter to narrow the list.
                    </div>
                  )}
                  {sidebarNodes.slice(0, SIDEBAR_RENDER_LIMIT).map(node => {
                    const cfg = realNodeTypeConfig[node.type as string];
                    const isSelected = node.id === selectedFileId || node.id === selectedEntityId;
                    return (
                      <button
                        key={node.id}
                        onClick={() => { handleExploreNode(node.id, node.type as any); }}
                        className={`w-full text-left px-2.5 py-2 rounded-lg transition-all flex items-center gap-2 group border ${
                          isSelected
                            ? 'bg-[#FF6B1A]/15 border-[#FF6B1A]/20 shadow-md'
                            : 'border-transparent hover:bg-white/[0.04]'
                        }`}
                      >
                        <div
                          className="w-1.5 h-1.5 rounded-full flex-shrink-0"
                          style={{ background: cfg?.color ?? '#FF6B1A' }}
                        />
                        <span className="text-[11px] font-mono text-slate-400 group-hover:text-slate-200 truncate transition-colors">
                          {node.label}
                        </span>
                      </button>
                    );
                  })}
                  </>
                ) : null}
              </div>
            </>
          )}
        </motion.div>

        {/* Graph Canvas */}
        <div className="flex-1 relative bg-transparent">
          
          {/* Explorer Context Header */}
          <ExplorerHeader
            viewMode={viewMode}
            activeSubsystemName={expandedSubsystemId ? (subsystems.find(s => s.id === expandedSubsystemId)?.name ?? null) : null}
            activeFileName={selectedFileId ? (rawNodes.find(n => n.id === selectedFileId)?.label ?? null) : null}
            navPath={navPath}
            onBreadcrumbClick={handleBreadcrumbClick}
          />

          {/* View mode toggle */}
          <div className="absolute top-4 right-4 z-10 flex gap-2 pointer-events-auto">
            {navPath[navPath.length - 1]?.type === 'function' && (
              <button
                onClick={() => setShowSiblings(prev => !prev)}
                className="flex items-center gap-1.5 px-3 py-2 rounded-xl text-[10px] font-mono font-bold uppercase tracking-wider border glass border-white/10 text-slate-350 hover:text-slate-100 hover:border-white/20 active:scale-95 shadow-md"
              >
                <Layers size={11} className={showSiblings ? 'text-amber-500' : 'text-slate-400'} />
                {showSiblings ? 'Hide Sibling Functions' : 'Show Sibling Functions'}
              </button>
            )}
            {['system', 'folder', 'file'].includes(navPath[navPath.length - 1]?.type ?? '') && (
              <button
                onClick={() => setShowTestsAndConfig(prev => !prev)}
                title="Tests, docs and tool config files (lint, build, format) are hidden from the map by default"
                className={`flex items-center gap-1.5 px-3 py-2 rounded-xl text-[10px] font-mono font-bold uppercase tracking-wider border glass active:scale-95 shadow-md ${
                  showTestsAndConfig ? 'border-amber-500/40 text-amber-300' : 'border-white/10 text-slate-350 hover:text-slate-100 hover:border-white/20'
                }`}
              >
                <FlaskConical size={11} />
                {showTestsAndConfig ? 'Hide tests & config' : 'Show tests & config'}
              </button>
            )}
          </div>

          {/* Loading / Error states overlays */}
          <AnimatePresence>
            {loading && <GraphLoadingOverlay key="loading" />}
          </AnimatePresence>

          <AnimatePresence>
            {!loading && !error && rawNodes.length === 0 && (
              <GraphEmptyState key="empty" />
            )}
          </AnimatePresence>

          <AnimatePresence>
            {!loading && !!error && (
              <GraphErrorState key="error" message={error} onRetry={refetch} />
            )}
          </AnimatePresence>

          <ReactFlow
            nodes={nodes}
            edges={edges}
            onNodesChange={onNodesChange}
            onEdgesChange={onEdgesChange}
            onNodeClick={onNodeClick}
            onEdgeClick={onEdgeClick}
            onNodeMouseEnter={(_, node) => setHoveredNodeId(node.id)}
            onNodeMouseLeave={() => setHoveredNodeId(null)}
            onEdgeMouseEnter={(_, edge) => setHoveredEdge(edge)}
            onEdgeMouseLeave={() => setHoveredEdge(null)}
            onPaneClick={() => { clearSelection(); setSelectedEntityId(null); }}
            nodeTypes={nodeTypes}
            edgeTypes={edgeTypes}
            nodesDraggable={false}
            nodesConnectable={false}
            minZoom={0.08}
            maxZoom={2.5}
            proOptions={{ hideAttribution: true }}
            style={{ background: 'transparent' }}
          >
            <Controls className="bottom-6 left-6" />
            <Background variant={BackgroundVariant.Dots} gap={24} size={1} color="rgba(255,255,255,0.03)" />
          </ReactFlow>

          {/* Edge/Connection Legend (collapsed to a button so it never covers the map) */}
          <div style={{ position: 'absolute', bottom: '24px', left: '64px', zIndex: 10, display: 'flex', flexDirection: 'column', alignItems: 'flex-start', gap: '6px' }}>
            {legendOpen && (
              <div style={{
                background: 'rgba(15, 15, 20, 0.92)',
                backdropFilter: 'blur(12px)',
                border: '1px solid rgba(255,255,255,0.08)',
                borderRadius: '12px',
                padding: '12px 14px',
                display: 'flex',
                flexDirection: 'column',
                gap: '8px',
                width: '210px',
              }}>
            {/* Direction: colour, relative to the selected node */}
            <div style={{ fontSize: '9px', fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.08em', color: 'rgba(148, 163, 184, 0.55)', borderBottom: '1px solid rgba(255,255,255,0.05)', paddingBottom: '4px' }}>
              Selected node
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
              {[
                { color: EDGE_OUT_COLOR, label: 'Outgoing: what it uses' },
                { color: EDGE_IN_COLOR, label: 'Incoming: what uses it' },
              ].map(item => (
                <div key={item.label} style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                  <svg width="24" height="8" style={{ flexShrink: 0 }}>
                    <line x1="0" y1="4" x2="19" y2="4" stroke={item.color} strokeWidth="2" />
                    <path d="M18,1 L24,4 L18,7 z" fill={item.color} />
                  </svg>
                  <span style={{ fontSize: '10px', color: 'rgba(255,255,255,0.8)' }}>{item.label}</span>
                </div>
              ))}
            </div>

            {/* Kind of link: line style */}
            <div style={{ fontSize: '9px', fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.08em', color: 'rgba(148, 163, 184, 0.55)', borderBottom: '1px solid rgba(255,255,255,0.05)', paddingBottom: '4px', marginTop: '4px' }}>
              Link type
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
              {[
                { dash: undefined, width: 2, label: 'Import' },
                { dash: '4 4', width: 1.5, label: 'Dependency via calls' },
                { dash: undefined, width: 1.25, label: 'Call' },
                { dash: '4 3', width: 1.5, label: 'Call (inferred type)' },
                { dash: '2 4', width: 1.5, label: 'Call (unresolved)' },
                { dash: '2 2', width: 1, label: 'Contains' },
                { dash: undefined, width: 3, label: 'Inherits' },
              ].map(item => (
                <div key={item.label} style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                  <svg width="24" height="4" style={{ flexShrink: 0 }}>
                    <line x1="0" y1="2" x2="24" y2="2" stroke="rgba(203,213,225,0.75)" strokeWidth={item.width} strokeDasharray={item.dash} />
                  </svg>
                  <span style={{ fontSize: '10px', color: 'rgba(255,255,255,0.8)' }}>{item.label}</span>
                </div>
              ))}
            </div>
                <div style={{ fontSize: '9px', color: 'rgba(148,163,184,0.6)', lineHeight: 1.4 }}>
                  Hover or select a node to colour its links.
                </div>
              </div>
            )}
            <button
              onClick={() => setLegendOpen(o => !o)}
              className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-[10px] font-mono font-bold uppercase tracking-wider border glass border-white/10 text-slate-400 hover:text-slate-100 bg-slate-950/80"
            >
              <Info size={11} /> {legendOpen ? 'Hide legend' : 'Legend'}
            </button>
          </div>
        </div>

        {/* Side Detail Inspector Panels */}
        <AnimatePresence>
          {(selectedSubsystem || selectedFileNode || selectedEntityNode || selectedEdge) && (
            <motion.div
              key="details-drawer"
              initial={{ x: '100%' }}
              animate={{ x: isDetailsCollapsed ? '100%' : '0%' }}
              exit={{ x: '100%' }}
              transition={{ type: 'spring', damping: 26, stiffness: 190 }}
              style={{ 
                width: isDetailsExpanded ? '650px' : '380px',
                transition: 'width 0.3s cubic-bezier(0.4, 0, 0.2, 1)'
              }}
              className="absolute right-0 top-0 h-full z-20"
            >
              {/* Pull-tab handle for sliding in/out */}
              <button
                onClick={() => setIsDetailsCollapsed(prev => !prev)}
                style={{
                  position: 'absolute',
                  left: isDetailsCollapsed ? '-20px' : '-20px',
                  top: '50%',
                  transform: 'translateY(-50%)',
                  width: '20px',
                  height: '64px',
                  background: 'rgba(10, 14, 28, 0.95)',
                  backdropFilter: 'blur(22px)',
                  borderLeft: '1px solid rgba(255,255,255,0.08)',
                  borderTop: '1px solid rgba(255,255,255,0.08)',
                  borderBottom: '1px solid rgba(255,255,255,0.08)',
                  borderRadius: '8px 0 0 8px',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  color: 'rgba(148,163,184,0.65)',
                  cursor: 'pointer',
                  boxShadow: '-4px 0 16px rgba(0,0,0,0.5)',
                  transition: 'all 0.15s ease',
                  pointerEvents: 'auto',
                  zIndex: 30,
                }}
                onMouseEnter={e => {
                  e.currentTarget.style.color = '#ff6b1a';
                  e.currentTarget.style.width = '24px';
                  e.currentTarget.style.left = '-24px';
                }}
                onMouseLeave={e => {
                  e.currentTarget.style.color = 'rgba(148,163,184,0.65)';
                  e.currentTarget.style.width = '20px';
                  e.currentTarget.style.left = '-20px';
                }}
                title={isDetailsCollapsed ? "Expand sidebar details" : "Collapse sidebar details"}
              >
                {isDetailsCollapsed ? <ChevronLeft size={12} /> : <ChevronRight size={12} />}
              </button>

              {selectedSubsystem && !selectedFileId && (
                <SubsystemDetailsPanel
                  subsystem={selectedSubsystem}
                  onClose={clearSelection}
                />
              )}
              {selectedFileNode && (
                <NodeDetailsPanel
                  node={selectedFileNode}
                  onClose={clearSelection}
                  onExploreNode={handleExploreNode}
                  rawEdges={rawEdges}
                  rawNodes={rawNodes}
                  isActive={selectedFileId === navPath[navPath.length - 1]?.id}
                  showSiblings={showSiblings}
                  onToggleSiblings={() => setShowSiblings(prev => !prev)}
                  latestCommit={getLatestCommitForNode(selectedFileNode)}
                  commits={getCommitsForNode(selectedFileNode)}
                  onCollapse={() => setIsDetailsCollapsed(true)}
                  isExpanded={isDetailsExpanded}
                  onToggleExpand={() => setIsDetailsExpanded(prev => !prev)}
                />
              )}
              {selectedEntityNode && (
                <NodeDetailsPanel
                  node={selectedEntityNode}
                  onClose={() => {
                    setSelectedEntityId(null);
                  }}
                  onExploreNode={handleExploreNode}
                  rawEdges={rawEdges}
                  rawNodes={rawNodes}
                  isActive={selectedEntityId === navPath[navPath.length - 1]?.id}
                  showSiblings={showSiblings}
                  onToggleSiblings={() => setShowSiblings(prev => !prev)}
                  latestCommit={getLatestCommitForNode(selectedEntityNode)}
                  commits={getCommitsForNode(selectedEntityNode)}
                  onCollapse={() => setIsDetailsCollapsed(true)}
                  isExpanded={isDetailsExpanded}
                  onToggleExpand={() => setIsDetailsExpanded(prev => !prev)}
                />
              )}
              {selectedEdge && (
                <RelationshipDetailsPanel
                  edge={selectedEdge}
                  onClose={() => setSelectedEdge(null)}
                  isExpanded={isDetailsExpanded}
                  onToggleExpand={() => setIsDetailsExpanded(prev => !prev)}
                />
              )}
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </ExplorerContext.Provider>
  );
};

const GraphExplorer: React.FC = () => (
  <div className="h-[calc(100vh-56px)] bg-transparent relative">
    <div
      className="absolute inset-0 pointer-events-none z-30 opacity-[0.015]"
      style={{
        background: 'linear-gradient(rgba(18, 16, 16, 0) 50%, rgba(0, 0, 0, 0.25) 50%), linear-gradient(90deg, rgba(255, 0, 0, 0.06), rgba(0, 255, 0, 0.02), rgba(0, 0, 255, 0.06))',
        backgroundSize: '100% 4px, 6px 100%',
      }}
    />
    <ReactFlowProvider>
      <GraphExplorerInner />
    </ReactFlowProvider>
  </div>
);

export default GraphExplorer;

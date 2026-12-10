import React, { memo, useState, useMemo } from 'react';
import { motion } from 'framer-motion';
import {
  X, FileCode, Zap, Box, PackageOpen, Database,
  Hash, Code2, Tag, Layers, ChevronRight, GitMerge,
  GitCommit, ShieldAlert, BarChart3,
  Maximize2, Minimize2, ArrowRight, Info, Shield
} from 'lucide-react';
import type { RealGraphNode, RealGraphEdge, RecentCommit } from '../services/repoApi';
import { realNodeTypeConfig } from './RealGraphNode';
import { useRepo } from '../contexts/RepoContext';
import { useNavigate } from 'react-router-dom';

interface NodeDetailsPanelProps {
  node: RealGraphNode;
  onClose: () => void;
  onExploreNode?: (id: string, type: 'file' | 'class' | 'function', focusTarget?: 'center' | 'containment' | 'dependencies') => void;
  rawEdges?: RealGraphEdge[];
  rawNodes?: RealGraphNode[];
  isActive?: boolean;
  showSiblings?: boolean;
  onToggleSiblings?: () => void;
  latestCommit?: RecentCommit | null;
  commits?: RecentCommit[] | null;
  onCollapse?: () => void;
  isExpanded?: boolean;
  onToggleExpand?: () => void;
}

// ── Section helpers ────────────────────────────────────────────────────────────

/** Show a real number, or "—" when the analysis did not record one. */
const formatMetric = (value: unknown): string =>
  typeof value === 'number' && Number.isFinite(value) ? String(value) : '—';

/** Functions + classes from the file node's metadata (backend writes *_count with an "s"). */
const formatSymbolCount = (meta: Record<string, unknown>): string => {
  const fns = meta.functions_count ?? meta.function_count;
  const classes = meta.classes_count ?? meta.class_count;
  if (typeof fns !== 'number' && typeof classes !== 'number') return '—';
  return String((typeof fns === 'number' ? fns : 0) + (typeof classes === 'number' ? classes : 0));
};

const SectionLabel: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <div style={{
    fontSize: '9px',
    textTransform: 'uppercase',
    letterSpacing: '0.14em',
    color: 'rgba(148,163,184,0.45)',
    fontWeight: 800,
    marginBottom: '6px',
    fontFamily: 'Outfit, sans-serif',
  }}>
    {children}
  </div>
);


const TagPill: React.FC<{ value: string; color: string }> = ({ value, color }) => (
  <span style={{
    display: 'inline-flex',
    alignItems: 'center',
    padding: '2.5px 8px',
    borderRadius: '6px',
    fontSize: '9.5px',
    fontFamily: 'JetBrains Mono, monospace',
    fontWeight: 600,
    color,
    background: `${color}12`,
    border: `1px solid ${color}25`,
  }}>
    {value}
  </span>
);

// ── Node type icons ────────────────────────────────────────────────────────────

const typeIcons: Record<string, React.ComponentType<any>> = {
  repository: Database,
  file: FileCode,
  function: Zap,
  class: Box,
  import: PackageOpen,
  component: Layers,
  hook: GitMerge,
  api: Code2,
  util: Zap,
  type: Tag,
  context: Layers,
  page: FileCode,
  config: Hash,
};

/** A plain summary built only from facts the analysis measured. Returns null when
 *  there is nothing real to say (the section is then hidden). */
const getFactSummary = (node: RealGraphNode, rawEdges: RealGraphEdge[]): string | null => {
  const meta = node.metadata || {};
  if (meta.description) return String(meta.description);
  const plural = (n: number, w: string) => `${n.toLocaleString()} ${w}${n === 1 ? '' : 's'}`;

  if (node.type === 'file') {
    let fns = 0, classes = 0, imports = 0, importers = 0;
    rawEdges.forEach(e => {
      if (e.source === node.id && e.type === 'FILE_CONTAINS_FUNCTION') fns++;
      else if (e.source === node.id && e.type === 'FILE_CONTAINS_CLASS') classes++;
      else if (e.type === 'FILE_IMPORTS_FILE') {
        if (e.source === node.id) imports++;
        if (e.target === node.id) importers++;
      }
    });
    const parts = [`Defines ${plural(fns, 'function')} and ${plural(classes, 'class')}`.replace('classs', 'classes')];
    parts.push(`imports ${plural(imports, 'file')} from this repository`);
    parts.push(`and is imported by ${plural(importers, 'file')}`);
    const cat = meta.category as string | undefined;
    const tail = cat === 'test' ? ' It is a test file.' : cat === 'docs' ? ' It is documentation.' : '';
    return parts.join(', ') + '.' + tail;
  }

  if (node.type === 'function' || node.type === 'class') {
    let callers = 0, callees = 0;
    rawEdges.forEach(e => {
      if (e.type !== 'FUNCTION_CALLS_FUNCTION') return;
      if (e.target === node.id) callers++;
      if (e.source === node.id) callees++;
    });
    const where = meta.line_number ? ` at line ${meta.line_number}` : '';
    const owner = meta.class_name ? ` as a method of ${meta.class_name}` : '';
    if (node.type === 'class') return `Class defined${where}.`;
    return `Defined${where}${owner}. Called from ${plural(callers, 'place')}; calls ${plural(callees, 'function')} found in this repository.`;
  }
  return null;
};

/** GitHub (or GitLab) web URL for the analysed repository, if it has one. */
const webRepoUrl = (repoUrl: string | null): string | null => {
  if (!repoUrl || !/^https?:\/\/(www\.)?(github\.com|gitlab\.com)\//.test(repoUrl)) return null;
  return repoUrl.replace(/\.git$/, '').replace(/\/$/, '');
};

// ── Main Panel ─────────────────────────────────────────────────────────────────

const NodeDetailsPanel: React.FC<NodeDetailsPanelProps> = memo(({ node, onClose, onExploreNode, rawEdges = [], rawNodes = [], showSiblings = false, onToggleSiblings, latestCommit, commits = [], onCollapse, isExpanded = false, onToggleExpand }) => {
  const navigate = useNavigate();
  const [selectedCommitForModal, setSelectedCommitForModal] = useState<RecentCommit | null>(null);
  const { repoUrl } = useRepo();
  const webUrl = webRepoUrl(repoUrl);
  const summary = useMemo(() => getFactSummary(node, rawEdges), [node, rawEdges]);
  const nodeById = useMemo(() => new Map(rawNodes.map(n => [n.id, n])), [rawNodes]);

  const nodeCommits = useMemo(() => {
    if (commits && commits.length > 0) return commits;
    return latestCommit ? [latestCommit] : [];
  }, [commits, latestCommit]);

  const uniqueAuthors = useMemo(() => {
    return Array.from(new Set(nodeCommits.map(c => c.authorName)));
  }, [nodeCommits]);

  const cfg = realNodeTypeConfig[node.type as string] ?? realNodeTypeConfig.file;
  const Icon = typeIcons[node.type as string] ?? FileCode;
  const meta = node.metadata || {};

  const filePath = (meta.file_path as string) ?? (meta.rel_path as string) ?? (meta.path as string) ?? '';
  const lineNumber = meta.line_number;
  const params = (meta.params as string[]) ?? [];
  const decorators = (meta.decorators as string[]) ?? [];
  const bases = (meta.bases as string[]) ?? [];

  return (
    <div
      style={{
        position: 'absolute',
        right: 0,
        top: 0,
        height: '100%',
        width: isExpanded ? '650px' : '380px',
        zIndex: 20,
        display: 'flex',
        flexDirection: 'column',
        background: 'linear-gradient(160deg, rgba(255, 255, 255, 0.04), rgba(255, 255, 255, 0.015)) #04050A',
        borderLeft: '1px solid rgba(255, 255, 255, 0.07)',
        boxShadow: '0 24px 64px -24px rgba(0,0,0,0.8), inset 0 1px 0 rgba(255,255,255,0.06)',
        overflowY: 'hidden',
        transition: 'width 0.3s cubic-bezier(0.4, 0, 0.2, 1)',
      }}
    >
      {/* Top Accent Line */}
      <div style={{
        height: '2px',
        background: `linear-gradient(90deg, transparent, ${cfg.color}, transparent)`,
        opacity: 0.8,
      }} />

      {/* Header */}
      <div style={{
        padding: '16px 18px',
        borderBottom: '1px solid rgba(255,255,255,0.04)',
        display: 'flex',
        alignItems: 'center',
        gap: '12px',
        flexShrink: 0,
        background: 'rgba(255,255,255,0.01)',
      }}>
        <div style={{
          width: 36, height: 36,
          borderRadius: 10,
          background: `linear-gradient(135deg, ${cfg.color}22, ${cfg.color}05)`,
          border: `1px solid ${cfg.color}35`,
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          flexShrink: 0,
          boxShadow: `0 0 16px ${cfg.color}15`,
        }}>
          <Icon size={16} style={{ color: cfg.color }} />
        </div>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{
            fontSize: '12.5px',
            fontWeight: 700,
            color: '#f8fafc',
            fontFamily: 'Outfit, sans-serif',
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
          }} title={node.label}>
            {node.label}
          </div>
          <div style={{
            fontSize: '9px',
            color: cfg.color,
            textTransform: 'uppercase',
            letterSpacing: '0.12em',
            fontWeight: 800,
            fontFamily: 'Outfit, sans-serif',
            marginTop: '2.5px',
          }}>
            {cfg.label}
          </div>
        </div>
        
        {/* Header Controls */}
        <div style={{ display: 'flex', gap: '5px', alignItems: 'center', flexShrink: 0 }}>
          {onCollapse && (
            <button
              onClick={onCollapse}
              style={{
                background: 'rgba(255,255,255,0.03)',
                border: '1px solid rgba(255,255,255,0.06)',
                borderRadius: '6px',
                color: 'rgba(148,163,184,0.6)',
                cursor: 'pointer',
                padding: '5px',
                display: 'flex',
                transition: 'all 0.2s',
              }}
              title="Collapse Panel"
              onMouseEnter={e => {
                e.currentTarget.style.color = '#3b82f6';
                e.currentTarget.style.background = 'rgba(59,130,246,0.08)';
              }}
              onMouseLeave={e => {
                e.currentTarget.style.color = 'rgba(148,163,184,0.6)';
                e.currentTarget.style.background = 'rgba(255,255,255,0.03)';
              }}
            >
              <ChevronRight size={13} />
            </button>
          )}
          {(node.type === 'function' || node.type === 'class' || node.type === 'file') && (
            <button
              onClick={() => navigate(`/impact?target=${encodeURIComponent(node.id)}`)}
              style={{
                background: 'rgba(255,107,26,0.08)',
                border: '1px solid rgba(255,107,26,0.25)',
                borderRadius: '6px',
                color: '#FFB347',
                cursor: 'pointer',
                padding: '4px 8px',
                display: 'flex',
                alignItems: 'center',
                gap: '4px',
                fontSize: '10px',
                fontWeight: 600,
              }}
              title="What depends on this? Open Impact Analysis"
            >
              <Zap size={11} /> Impact
            </button>
          )}
          <button
            onClick={onToggleExpand}
            style={{
              background: 'rgba(255,255,255,0.03)',
              border: '1px solid rgba(255,255,255,0.06)',
              borderRadius: '6px',
              color: 'rgba(148,163,184,0.6)',
              cursor: 'pointer',
              padding: '5px',
              display: 'flex',
              transition: 'all 0.2s',
            }}
            title={isExpanded ? "Contract Panel Width" : "Expand Panel Width"}
            onMouseEnter={e => {
              e.currentTarget.style.color = '#3b82f6';
              e.currentTarget.style.background = 'rgba(59,130,246,0.08)';
            }}
            onMouseLeave={e => {
              e.currentTarget.style.color = 'rgba(148,163,184,0.6)';
              e.currentTarget.style.background = 'rgba(255,255,255,0.03)';
            }}
          >
            {isExpanded ? <Minimize2 size={13} /> : <Maximize2 size={13} />}
          </button>
          <button
            onClick={onClose}
            style={{
              background: 'rgba(255,255,255,0.03)',
              border: '1px solid rgba(255,255,255,0.06)',
              borderRadius: '6px',
              color: 'rgba(148,163,184,0.6)',
              cursor: 'pointer',
              padding: '5px',
              display: 'flex',
              transition: 'all 0.2s',
            }}
            title="Close Inspector"
            onMouseEnter={e => {
              e.currentTarget.style.color = '#f87171';
              e.currentTarget.style.background = 'rgba(239,68,68,0.08)';
            }}
            onMouseLeave={e => {
              e.currentTarget.style.color = 'rgba(148,163,184,0.6)';
              e.currentTarget.style.background = 'rgba(255,255,255,0.03)';
            }}
          >
            <X size={13} />
          </button>
        </div>
      </div>

      {/* Scrollable Content Body */}
      <div style={{
        flex: 1,
        overflowY: 'auto',
        padding: '16px 18px',
        display: 'flex',
        flexDirection: 'column',
        gap: '16px',
        background: 'linear-gradient(180deg, rgba(255,255,255,0.01) 0%, transparent 100%)',
      }}>
        {/* Identity block */}
        <section style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
          <SectionLabel>Identity</SectionLabel>
          <div style={{
            background: 'rgba(255,255,255,0.015)',
            border: '1px solid rgba(255,255,255,0.04)',
            borderRadius: '8px',
            padding: '10px 12px',
            display: 'flex',
            flexDirection: 'column',
            gap: '2px',
          }}>
            {filePath && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '3px' }}>
                <span style={{ fontSize: '8px', textTransform: 'uppercase', letterSpacing: '0.08em', color: 'rgba(148,163,184,0.4)' }}>Relative File Path</span>
                <span style={{ fontSize: '10.5px', color: '#e2e8f0', fontFamily: 'JetBrains Mono, monospace', wordBreak: 'break-all', lineHeight: 1.35 }}>
                  {filePath}
                </span>
              </div>
            )}
            {lineNumber !== undefined && (
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: filePath ? '6px' : 0, borderTop: filePath ? '1px solid rgba(255,255,255,0.03)' : 'none', paddingTop: filePath ? '6px' : 0 }}>
                <span style={{ fontSize: '8px', textTransform: 'uppercase', letterSpacing: '0.08em', color: 'rgba(148,163,184,0.4)' }}>Start Line</span>
                <span style={{ fontSize: '11px', color: '#3b82f6', fontFamily: 'JetBrains Mono, monospace', fontWeight: 700 }}>
                  #{lineNumber}
                </span>
              </div>
            )}
          </div>
        </section>

        {/* Summary: measured facts only */}
        {summary && (
          <section style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
            <SectionLabel>Summary</SectionLabel>
            <div style={{
              background: 'rgba(255, 107, 26, 0.02)',
              borderLeft: `3px solid ${cfg.color}`,
              borderRadius: '0 8px 8px 0',
              padding: '10px 12px',
              fontSize: '11px',
              color: 'rgba(226, 232, 240, 0.85)',
              lineHeight: 1.5,
            }}>
              {summary}
            </div>
          </section>
        )}

        {/* Commit History */}
        {nodeCommits.length > 0 && (
          <section style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <SectionLabel>Recent changes ({nodeCommits.length})</SectionLabel>
              <span style={{ fontSize: '8px', color: 'rgba(148,163,184,0.4)', fontFamily: 'Outfit, sans-serif' }}>
                {uniqueAuthors.length} Author{uniqueAuthors.length > 1 ? 's' : ''}: {uniqueAuthors.join(', ')}
              </span>
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
              {nodeCommits.slice(0, 3).map((commit) => (
                <div 
                  key={commit.sha}
                  onClick={() => setSelectedCommitForModal(commit)}
                  style={{
                    background: 'rgba(255,255,255,0.015)',
                    border: '1px solid rgba(255,255,255,0.04)',
                    borderRadius: '8px',
                    padding: '8px 10px',
                    display: 'flex',
                    flexDirection: 'column',
                    gap: '4px',
                    cursor: 'pointer',
                    transition: 'all 0.2s',
                    position: 'relative',
                  }}
                  onMouseEnter={(e) => {
                    e.currentTarget.style.background = 'rgba(59,130,246,0.04)';
                    e.currentTarget.style.borderColor = 'rgba(59,130,246,0.2)';
                  }}
                  onMouseLeave={(e) => {
                    e.currentTarget.style.background = 'rgba(255,255,255,0.015)';
                    e.currentTarget.style.borderColor = 'rgba(255,255,255,0.04)';
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                    <div style={{ width: 12, height: 12, borderRadius: '50%', background: '#3b82f615', border: '1px solid #3b82f640', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                      <GitCommit size={6} style={{ color: '#3b82f6' }} />
                    </div>
                    <span style={{ fontSize: '9px', color: '#e2e8f0', fontWeight: 600 }}>{commit.authorName}</span>
                    <span style={{ fontSize: '8px', color: 'rgba(148, 163, 184, 0.4)', marginLeft: 'auto', fontFamily: 'JetBrains Mono, monospace' }}>
                      {commit.sha.slice(0, 7)}
                    </span>
                  </div>
                  <div style={{ fontSize: '10px', color: 'rgba(226,232,240,0.8)', paddingLeft: '18px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                    {commit.message}
                  </div>
                  <div style={{ fontSize: '8px', color: 'rgba(148, 163, 184, 0.35)', paddingLeft: '18px' }}>
                    {new Date(commit.date).toLocaleDateString('en-US', { year: 'numeric', month: 'short', day: 'numeric' })}
                  </div>
                </div>
              ))}
              {nodeCommits.length > 3 && (
                <div style={{ fontSize: '8.5px', color: 'rgba(148,163,184,0.4)', textAlign: 'center', fontStyle: 'italic', marginTop: '2px' }}>
                  showing latest 3 of {nodeCommits.length}
                </div>
              )}
              <div style={{ fontSize: '8.5px', color: 'rgba(148,163,184,0.45)', lineHeight: 1.4 }}>
                Only the repository's 100 most recent commits are analysed.
                {webUrl && filePath && (
                  <> <a href={`${webUrl}/commits/HEAD/${filePath}`} target="_blank" rel="noreferrer" style={{ color: '#60a5fa' }}>Full history on {webUrl.includes('gitlab') ? 'GitLab' : 'GitHub'}</a></>
                )}
              </div>
            </div>
          </section>
        )}

        {/* Detailed Metrics Panel */}
        {node.type === 'file' && (
          <section style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
            <SectionLabel>File Metrics & Complexity</SectionLabel>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '8px' }}>
              <div style={{ background: 'rgba(255,255,255,0.015)', border: '1px solid rgba(255,255,255,0.04)', borderRadius: '8px', padding: '10px', display: 'flex', flexDirection: 'column', gap: '2px' }}>
                <span style={{ fontSize: '8px', color: 'rgba(148,163,184,0.4)', textTransform: 'uppercase', fontWeight: 700 }}>Lines of Code</span>
                <span style={{ fontSize: '14px', fontWeight: 700, color: '#f8fafc', fontFamily: 'JetBrains Mono, monospace' }}>
                  {formatMetric(meta.linesOfCode ?? meta.lines_of_code)}
                </span>
              </div>
              <div style={{ background: 'rgba(255,255,255,0.015)', border: '1px solid rgba(255,255,255,0.04)', borderRadius: '8px', padding: '10px', display: 'flex', flexDirection: 'column', gap: '2px' }}>
                <span style={{ fontSize: '8px', color: 'rgba(148,163,184,0.4)', textTransform: 'uppercase', fontWeight: 700 }}>Symbol Count</span>
                <span style={{ fontSize: '14px', fontWeight: 700, color: '#f8fafc', fontFamily: 'JetBrains Mono, monospace' }}>
                  {formatSymbolCount(meta)}
                </span>
              </div>
            </div>
            
          </section>
        )}

        {/* Structural properties */}
        {(decorators.length > 0 || bases.length > 0 || params.length > 0) && (
          <section style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
            <SectionLabel>Metadata Details</SectionLabel>
            <div style={{ display: 'flex', flexDirection: 'column', gap: '8px', background: 'rgba(255,255,255,0.01)', border: '1px solid rgba(255,255,255,0.03)', borderRadius: '8px', padding: '10px 12px' }}>
              {decorators.length > 0 && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '4px' }}>
                  <div style={{ fontSize: '8.5px', color: 'rgba(148,163,184,0.4)', textTransform: 'uppercase', fontWeight: 700 }}>Decorators</div>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: '4px' }}>
                    {decorators.map((dec, i) => <TagPill key={i} value={`@${dec}`} color="#a855f7" />)}
                  </div>
                </div>
              )}
              {bases.length > 0 && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '4px' }}>
                  <div style={{ fontSize: '8.5px', color: 'rgba(148,163,184,0.4)', textTransform: 'uppercase', fontWeight: 700 }}>Inherits From</div>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: '4px' }}>
                    {bases.map((base, i) => <TagPill key={i} value={base} color="#3b82f6" />)}
                  </div>
                </div>
              )}
              {params.length > 0 && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '4px' }}>
                  <div style={{ fontSize: '8.5px', color: 'rgba(148,163,184,0.4)', textTransform: 'uppercase', fontWeight: 700 }}>Method Arguments</div>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: '4px' }}>
                    {params.map((param, i) => <TagPill key={i} value={param} color="#10b981" />)}
                  </div>
                </div>
              )}
            </div>
          </section>
        )}

        {/* Structural references tree */}
        <section style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
          <SectionLabel>Relationships & References</SectionLabel>
          <div style={{
            background: 'rgba(255,255,255,0.015)',
            border: '1px solid rgba(255,255,255,0.04)',
            borderRadius: '8px',
            padding: '12px',
            display: 'flex',
            flexDirection: 'column',
            gap: '12px'
          }}>
            {/* Containment details */}
            {node.type === 'file' && (
              <div>
                {(() => {
                  const children = rawEdges
                    .filter(e => e.source === node.id && (e.type === 'FILE_CONTAINS_FUNCTION' || e.type === 'FILE_CONTAINS_CLASS'))
                    .map(e => nodeById.get(e.target))
                    .filter((c): c is RealGraphNode => !!c)
                    .sort((a, b) => ((a.metadata.line_number as number) ?? 0) - ((b.metadata.line_number as number) ?? 0));
                  return (
                    <>
                      <div style={{ fontSize: '9px', color: 'rgba(148, 163, 184, 0.4)', fontWeight: 700, textTransform: 'uppercase', marginBottom: '6px' }}>Defined here ({children.length})</div>
                      <div style={{ display: 'flex', flexDirection: 'column', gap: '4px', maxHeight: '220px', overflowY: 'auto' }}>
                        {children.map(child => (
                          <button
                            key={child.id}
                            onClick={() => onExploreNode?.(child.id, child.type === 'class' ? 'class' : 'function')}
                            style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', fontSize: '11px', background: 'transparent', border: 'none', padding: '2px 0', cursor: 'pointer', textAlign: 'left' }}
                          >
                            <span style={{ color: '#e2e8f0', fontFamily: 'JetBrains Mono, monospace', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{child.label}</span>
                            <span style={{ fontSize: '9px', color: 'rgba(148,163,184,0.55)', fontFamily: 'JetBrains Mono, monospace', flexShrink: 0, marginLeft: 8 }}>
                              {child.type === 'class' ? 'class' : 'fn'}{child.metadata.line_number ? ` · L${child.metadata.line_number}` : ''}
                            </span>
                          </button>
                        ))}
                        {children.length === 0 && (
                          <div style={{ fontSize: '10px', color: 'rgba(148, 163, 184, 0.3)', fontStyle: 'italic' }}>No functions or classes found</div>
                        )}
                      </div>
                    </>
                  );
                })()}
              </div>
            )}

            {/* Inbound calls */}
            {node.type === 'function' && (
              <div>
                {(() => {
                  const incoming = rawEdges.filter(e => e.type === 'FUNCTION_CALLS_FUNCTION' && e.target === node.id);
                  return (
                    <>
                      <div style={{ fontSize: '9px', color: 'rgba(148, 163, 184, 0.4)', fontWeight: 700, textTransform: 'uppercase', marginBottom: '6px' }}>
                        Called By ({incoming.length})
                      </div>
                      {incoming.length > 0 ? (
                        <div style={{ display: 'flex', flexDirection: 'column', gap: '5px', maxHeight: '120px', overflowY: 'auto' }}>
                          {incoming.map((e, idx) => {
                            const caller = nodeById.get(e.source);
                            const path = caller?.metadata?.file_path?.split('/').pop() ?? caller?.metadata?.path?.split('/').pop() ?? '';
                            return (
                              <div key={idx} style={{ fontSize: '10.5px', color: '#f8fafc', display: 'flex', gap: '4px', alignItems: 'center' }}>
                                <span style={{ color: '#ff8a45', fontWeight: 600 }}>›</span>
                                <span style={{ fontFamily: 'JetBrains Mono, monospace' }}>{caller?.label ?? e.source}</span>
                                {path && <span style={{ color: 'rgba(148,163,184,0.4)', fontSize: '9px' }}>({path})</span>}
                              </div>
                            );
                          })}
                        </div>
                      ) : (
                        <div style={{ fontSize: '10px', color: 'rgba(148, 163, 184, 0.3)', fontStyle: 'italic' }}>No incoming calls detected</div>
                      )}
                    </>
                  );
                })()}
              </div>
            )}

            {/* Outbound calls */}
            {node.type === 'function' && (
              <div>
                {(() => {
                  const outgoing = rawEdges.filter(e => e.type === 'FUNCTION_CALLS_FUNCTION' && e.source === node.id);
                  return (
                    <>
                      <div style={{ fontSize: '9px', color: 'rgba(148, 163, 184, 0.4)', fontWeight: 700, textTransform: 'uppercase', marginBottom: '6px' }}>
                        Calls ({outgoing.length})
                      </div>
                      {outgoing.length > 0 ? (
                        <div style={{ display: 'flex', flexDirection: 'column', gap: '5px', maxHeight: '120px', overflowY: 'auto' }}>
                          {outgoing.map((e, idx) => {
                            const callee = nodeById.get(e.target);
                            const path = callee?.metadata?.file_path?.split('/').pop() ?? callee?.metadata?.path?.split('/').pop() ?? '';
                            return (
                              <div key={idx} style={{ fontSize: '10.5px', color: '#f8fafc', display: 'flex', gap: '4px', alignItems: 'center' }}>
                                <span style={{ color: '#3b82f6', fontWeight: 600 }}>›</span>
                                <span style={{ fontFamily: 'JetBrains Mono, monospace' }}>{callee?.label ?? e.target}</span>
                                {path && <span style={{ color: 'rgba(148,163,184,0.4)', fontSize: '9px' }}>({path})</span>}
                              </div>
                            );
                          })}
                        </div>
                      ) : (
                        <div style={{ fontSize: '10px', color: 'rgba(148, 163, 184, 0.3)', fontStyle: 'italic' }}>No outbound calls detected</div>
                      )}
                    </>
                  );
                })()}
              </div>
            )}
          </div>
        </section>

        {/* Progressive Actions (OVERHAULED BUTTONS) */}
        {onExploreNode && (
          <section style={{ display: 'flex', flexDirection: 'column', gap: '8px', marginTop: 'auto', paddingTop: '10px' }}>
            <SectionLabel>Progressive Actions</SectionLabel>
            
            {node.type === 'file' && (
              <>
                <motion.button
                  whileTap={{ scale: 0.97 }}
                  onClick={() => onExploreNode(node.id, 'file', 'containment')}
                  style={{
                    background: 'linear-gradient(135deg, #3B82F6, #1D4ED8)',
                    border: 'none',
                    borderRadius: '8px',
                    color: '#ffffff',
                    fontSize: '11px',
                    fontWeight: 700,
                    padding: '9px 16px',
                    cursor: 'pointer',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    gap: '6px',
                    boxShadow: '0 4px 12px rgba(59, 130, 246, 0.3)',
                    fontFamily: 'Outfit, sans-serif',
                  }}
                >
                  <BarChart3 size={12} />
                  Focus Contained Symbols
                </motion.button>

                <motion.button
                  whileTap={{ scale: 0.97 }}
                  onClick={() => onExploreNode(node.id, 'file', 'dependencies')}
                  style={{
                    background: 'rgba(255,255,255,0.03)',
                    border: '1px solid rgba(255,255,255,0.06)',
                    borderRadius: '8px',
                    color: '#e2e8f0',
                    fontSize: '11px',
                    fontWeight: 600,
                    padding: '9px 16px',
                    cursor: 'pointer',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    gap: '6px',
                    fontFamily: 'Outfit, sans-serif',
                    transition: 'all 0.2s',
                  }}
                  onMouseEnter={e => {
                    e.currentTarget.style.color = '#3b82f6';
                    e.currentTarget.style.border = '1px solid rgba(59,130,246,0.3)';
                    e.currentTarget.style.background = 'rgba(59,130,246,0.04)';
                  }}
                  onMouseLeave={e => {
                    e.currentTarget.style.color = '#e2e8f0';
                    e.currentTarget.style.border = '1px solid rgba(255,255,255,0.06)';
                    e.currentTarget.style.background = 'rgba(255,255,255,0.03)';
                  }}
                >
                  <Layers size={12} />
                  Focus Dependencies
                </motion.button>
              </>
            )}

            {node.type === 'function' && (
              <>
                <motion.button
                  whileTap={{ scale: 0.97 }}
                  onClick={() => onExploreNode(node.id, 'function', 'center')}
                  style={{
                    background: 'linear-gradient(135deg, #3B82F6, #1D4ED8)',
                    border: 'none',
                    borderRadius: '8px',
                    color: '#ffffff',
                    fontSize: '11px',
                    fontWeight: 700,
                    padding: '9px 16px',
                    cursor: 'pointer',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    gap: '6px',
                    boxShadow: '0 4px 12px rgba(59, 130, 246, 0.3)',
                    fontFamily: 'Outfit, sans-serif',
                  }}
                >
                  <BarChart3 size={12} />
                  Refit Call Chain on Canvas
                </motion.button>

                {onToggleSiblings && (
                  <motion.button
                    whileTap={{ scale: 0.97 }}
                    onClick={onToggleSiblings}
                    style={{
                      background: 'rgba(255,255,255,0.03)',
                      border: '1px solid rgba(255,255,255,0.06)',
                      borderRadius: '8px',
                      color: '#e2e8f0',
                      fontSize: '11px',
                      fontWeight: 600,
                      padding: '9px 16px',
                      cursor: 'pointer',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      gap: '6px',
                      fontFamily: 'Outfit, sans-serif',
                      transition: 'all 0.2s',
                    }}
                    onMouseEnter={e => {
                      e.currentTarget.style.color = '#3b82f6';
                      e.currentTarget.style.border = '1px solid rgba(59,130,246,0.3)';
                      e.currentTarget.style.background = 'rgba(59,130,246,0.04)';
                    }}
                    onMouseLeave={e => {
                      e.currentTarget.style.color = '#e2e8f0';
                      e.currentTarget.style.border = '1px solid rgba(255,255,255,0.06)';
                      e.currentTarget.style.background = 'rgba(255,255,255,0.03)';
                    }}
                  >
                    <Layers size={12} style={{ color: showSiblings ? '#f59e0b' : '#94a3b8' }} />
                    {showSiblings ? 'Hide Sibling Functions' : 'Show Sibling Functions'}
                  </motion.button>
                )}
              </>
            )}

            {node.type === 'class' && (
              <motion.button
                whileTap={{ scale: 0.97 }}
                onClick={() => onExploreNode(node.id, 'class', 'center')}
                style={{
                  background: 'linear-gradient(135deg, #3B82F6, #1D4ED8)',
                  border: 'none',
                  borderRadius: '8px',
                  color: '#ffffff',
                  fontSize: '11px',
                  fontWeight: 700,
                  padding: '9px 16px',
                  cursor: 'pointer',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  gap: '6px',
                  boxShadow: '0 4px 12px rgba(59, 130, 246, 0.3)',
                  fontFamily: 'Outfit, sans-serif',
                }}
              >
                <Layers size={12} />
                Focus Class Structure
              </motion.button>
            )}
          </section>
        )}
      {selectedCommitForModal && (
        <div style={{
          position: 'absolute',
          inset: 0,
          background: 'rgba(5, 5, 8, 0.96)',
          backdropFilter: 'blur(12px)',
          zIndex: 50,
          padding: '20px',
          display: 'flex',
          flexDirection: 'column',
          gap: '16px',
          overflowY: 'auto',
          borderLeft: '1px solid rgba(255,255,255,0.08)',
        }}>
          {/* Modal Header */}
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', borderBottom: '1px solid rgba(255,255,255,0.08)', paddingBottom: '10px' }}>
            <span style={{ fontSize: '12px', fontWeight: 700, color: '#3b82f6', fontFamily: 'Outfit, sans-serif' }}>Commit Details</span>
            <button 
              onClick={() => setSelectedCommitForModal(null)}
              style={{ background: 'transparent', border: 'none', color: '#94a3b8', cursor: 'pointer', display: 'flex', alignItems: 'center', justifyContent: 'center' }}
            >
              <X size={16} />
            </button>
          </div>

          {/* Commit Info */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: '8px', fontSize: '11px', fontFamily: 'Outfit, sans-serif' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between' }}>
              <span style={{ color: 'rgba(148,163,184,0.5)' }}>SHA</span>
              <span style={{ fontFamily: 'JetBrains Mono, monospace', color: '#e2e8f0', userSelect: 'all' }}>{selectedCommitForModal.sha}</span>
            </div>
            <div style={{ display: 'flex', justifyContent: 'space-between' }}>
              <span style={{ color: 'rgba(148,163,184,0.5)' }}>Author</span>
              <span style={{ color: '#e2e8f0' }}>{selectedCommitForModal.authorName} &lt;{selectedCommitForModal.authorEmail}&gt;</span>
            </div>
            <div style={{ display: 'flex', justifyContent: 'space-between' }}>
              <span style={{ color: 'rgba(148,163,184,0.5)' }}>Date</span>
              <span style={{ color: '#e2e8f0' }}>{new Date(selectedCommitForModal.date).toLocaleString()}</span>
            </div>
            <div style={{ marginTop: '4px' }}>
              <span style={{ color: 'rgba(148,163,184,0.5)', display: 'block', marginBottom: '4px' }}>Commit Message</span>
              <p style={{ margin: 0, color: '#f8fafc', background: 'rgba(255,255,255,0.02)', padding: '8px', borderRadius: '6px', border: '1px solid rgba(255,255,255,0.04)', fontSize: '11.5px', lineHeight: '1.4' }}>
                {selectedCommitForModal.message}
              </p>
            </div>
          </div>

          {/* Files this commit touched (from git), and a link to the real diff */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
            <span style={{ fontSize: '9px', textTransform: 'uppercase', letterSpacing: '0.1em', color: 'rgba(148,163,184,0.5)', fontWeight: 700 }}>
              Files changed ({selectedCommitForModal.filesChanged?.length ?? 0})
            </span>
            <div style={{ maxHeight: '260px', overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: '3px' }}>
              {(selectedCommitForModal.filesChanged ?? []).map(f => (
                <div key={f} style={{
                  fontSize: '10px', fontFamily: 'JetBrains Mono, monospace', wordBreak: 'break-all',
                  color: filePath && (f === filePath || f.endsWith('/' + filePath) || filePath.endsWith('/' + f)) ? '#fbbf24' : '#94a3b8',
                }}>
                  {f}
                </div>
              ))}
            </div>
            {webUrl && (
              <a
                href={`${webUrl}/commit/${selectedCommitForModal.sha}`}
                target="_blank"
                rel="noreferrer"
                style={{ fontSize: '11px', color: '#60a5fa', marginTop: '4px' }}
              >
                View the full diff on {webUrl.includes('gitlab') ? 'GitLab' : 'GitHub'} →
              </a>
            )}
          </div>
        </div>
      )}
      </div>
    </div>
  );
});

NodeDetailsPanel.displayName = 'NodeDetailsPanel';
export default NodeDetailsPanel;

interface RelationshipDetailsPanelProps {
  edge: any;
  onClose: () => void;
  isExpanded?: boolean;
  onToggleExpand?: () => void;
}

export const RelationshipDetailsPanel: React.FC<RelationshipDetailsPanelProps> = ({
  edge,
  onClose,
  isExpanded = false,
  onToggleExpand
}) => {
  const type = String(edge.data?.type || edge.type || '').toUpperCase();
  const properties = edge.data?.properties || {};
  const confidence = properties.confidence ? String(properties.confidence).toUpperCase() : (properties.aggregated ? 'MEASURED' : 'NOT RECORDED');
  const resolution = properties.aggregated
    ? `${properties.imports ?? 0} imports and ${properties.calls ?? 0} calls between the files inside`
    : String(properties.resolution_method || 'not recorded').toLowerCase();
  const classification = String(properties.classification || (type === 'FILE_IMPORTS_FILE' ? 'DEPENDENCY' : 'USER_DEFINED')).toUpperCase();
  
  const evidenceVar = properties.evidence_variable;
  const evidenceType = properties.evidence_type;
  const evidenceAssign = properties.evidence_assignment;
  const evidenceLookup = properties.evidence_lookup;
  const hasEvidence = !!(evidenceVar || evidenceType || evidenceAssign || evidenceLookup);
  
  const getShortName = (id: string) => id.split(':').pop() || id;
  const sourceLabel = getShortName(edge.source);
  const targetLabel = getShortName(edge.target);

  return (
    <div
      style={{
        position: 'absolute',
        right: 0,
        top: 0,
        height: '100%',
        width: isExpanded ? '650px' : '380px',
        zIndex: 20,
        display: 'flex',
        flexDirection: 'column',
        background: 'linear-gradient(160deg, rgba(255, 255, 255, 0.04), rgba(255, 255, 255, 0.015)) #04050A',
        borderLeft: '1px solid rgba(255, 255, 255, 0.07)',
        boxShadow: '0 24px 64px -24px rgba(0,0,0,0.8), inset 0 1px 0 rgba(255,255,255,0.06)',
        overflowY: 'hidden',
        transition: 'width 0.3s cubic-bezier(0.4, 0, 0.2, 1)',
      }}
    >
      <div style={{ height: '2px', background: 'linear-gradient(90deg, #3b82f6, #60a5fa)', width: '100%' }} />

      <header style={{ padding: '16px 20px', borderBottom: '1px solid rgba(255,255,255,0.06)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: '2px' }}>
          <span style={{ fontSize: '10px', textTransform: 'uppercase', letterSpacing: '0.12em', color: '#3b82f6', fontWeight: 700, fontFamily: 'Outfit, sans-serif' }}>
            Relationship Details
          </span>
          <h2 style={{ margin: 0, fontSize: '14px', fontWeight: 600, color: '#f8fafc', fontFamily: 'Syne, sans-serif' }}>
            {type.replace(/_/g, ' ')}
          </h2>
        </div>
        <div style={{ display: 'flex', gap: '8px' }}>
          {onToggleExpand && (
            <button
              onClick={onToggleExpand}
              style={{
                background: 'rgba(255,255,255,0.03)',
                border: '1px solid rgba(255,255,255,0.06)',
                borderRadius: '6px',
                color: 'rgba(148,163,184,0.6)',
                cursor: 'pointer',
                padding: '5px',
                display: 'flex',
                transition: 'all 0.2s',
              }}
              title={isExpanded ? "Contract Panel Width" : "Expand Panel Width"}
            >
              {isExpanded ? <Minimize2 size={13} /> : <Maximize2 size={13} />}
            </button>
          )}
          <button
            onClick={onClose}
            style={{
              background: 'rgba(255,255,255,0.03)',
              border: '1px solid rgba(255,255,255,0.06)',
              borderRadius: '6px',
              color: 'rgba(148,163,184,0.6)',
              cursor: 'pointer',
              padding: '5px',
              display: 'flex',
              transition: 'all 0.2s',
            }}
          >
            <X size={13} />
          </button>
        </div>
      </header>

      <div style={{ flex: 1, padding: '20px', overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: '20px', fontFamily: 'Outfit, sans-serif' }}>
        <div style={{ background: 'rgba(255,255,255,0.02)', border: '1px solid rgba(255,255,255,0.04)', borderRadius: '8px', padding: '14px 16px', display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '12px' }}>
          <div style={{ flex: 1, display: 'flex', flexDirection: 'column', gap: '2px' }}>
            <span style={{ fontSize: '9px', textTransform: 'uppercase', color: 'rgba(148,163,184,0.5)', fontWeight: 700 }}>Source</span>
            <span style={{ fontSize: '12.5px', color: '#e2e8f0', wordBreak: 'break-all', fontFamily: 'JetBrains Mono, monospace' }}>{sourceLabel}</span>
          </div>
          <ArrowRight size={16} style={{ color: 'rgba(148,163,184,0.4)', flexShrink: 0 }} />
          <div style={{ flex: 1, display: 'flex', flexDirection: 'column', gap: '2px' }}>
            <span style={{ fontSize: '9px', textTransform: 'uppercase', color: 'rgba(148,163,184,0.5)', fontWeight: 700 }}>Target</span>
            <span style={{ fontSize: '12.5px', color: '#e2e8f0', wordBreak: 'break-all', fontFamily: 'JetBrains Mono, monospace' }}>{targetLabel}</span>
          </div>
        </div>

        <section style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
          <h3 style={{ margin: 0, fontSize: '10px', textTransform: 'uppercase', color: 'rgba(148,163,184,0.5)', letterSpacing: '0.08em', fontWeight: 700 }}>
            Analysis Metadata
          </h3>
          
          <div style={{ display: 'flex', flexDirection: 'column', gap: '1px', background: 'rgba(255,255,255,0.01)', border: '1px solid rgba(255,255,255,0.04)', borderRadius: '8px', overflow: 'hidden' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', padding: '10px 14px', borderBottom: '1px solid rgba(255,255,255,0.03)', fontSize: '11.5px' }}>
              <span style={{ color: 'rgba(148,163,184,0.6)' }}>Relationship Type</span>
              <span style={{ color: '#ffffff', fontFamily: 'JetBrains Mono, monospace', fontSize: '11px' }}>{type}</span>
            </div>

            <div style={{ display: 'flex', justifyContent: 'space-between', padding: '10px 14px', borderBottom: '1px solid rgba(255,255,255,0.03)', fontSize: '11.5px' }}>
              <span style={{ color: 'rgba(148,163,184,0.6)' }}>Classification</span>
              <span style={{ color: '#f97316', fontWeight: 600 }}>{classification}</span>
            </div>

            <div style={{ display: 'flex', justifyContent: 'space-between', padding: '10px 14px', borderBottom: '1px solid rgba(255,255,255,0.03)', fontSize: '11.5px' }}>
              <span style={{ color: 'rgba(148,163,184,0.6)' }}>Resolution Method</span>
              <span style={{ color: '#e2e8f0' }}>{resolution.replace(/_/g, ' ')}</span>
            </div>

            <div style={{ display: 'flex', justifyContent: 'space-between', padding: '10px 14px', fontSize: '11.5px' }}>
              <span style={{ color: 'rgba(148,163,184,0.6)' }}>Confidence Status</span>
              <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
                {confidence === 'NONE' || confidence === 'LOW' ? (
                  <ShieldAlert size={12} style={{ color: '#ef4444' }} />
                ) : (
                  <Shield size={12} style={{ color: '#10b981' }} />
                )}
                <span style={{ color: confidence === 'NONE' || confidence === 'LOW' ? '#ef4444' : '#10b981', fontWeight: 600 }}>
                  {confidence}
                </span>
              </div>
            </div>
          </div>
        </section>

        <section style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
          <h3 style={{ margin: 0, fontSize: '10px', textTransform: 'uppercase', color: 'rgba(148,163,184,0.5)', letterSpacing: '0.08em', fontWeight: 700 }}>
            Explanation
          </h3>
          <div style={{
            display: 'flex',
            gap: '10px',
            background: confidence === 'NONE' ? 'rgba(239, 68, 68, 0.03)' : 'rgba(59, 130, 246, 0.03)',
            border: confidence === 'NONE' ? '1px solid rgba(239, 68, 68, 0.15)' : '1px solid rgba(59, 130, 246, 0.15)',
            borderRadius: '8px',
            padding: '12px 14px',
            fontSize: '11.5px',
            lineHeight: '1.5',
            color: '#94a3b8'
          }}>
            <Info size={14} style={{ color: confidence === 'NONE' ? '#ef4444' : '#3b82f6', flexShrink: 0, marginTop: '2px' }} />
            <div>
              {type === 'FILE_IMPORTS_FILE' && (
                <span>
                  This relationship was identified via explicit import statements. <strong>{sourceLabel}</strong> directly references the module path to <strong>{targetLabel}</strong>, indicating a physical module dependency.
                </span>
              )}
              {type === 'PROJECTED_DEPENDENCY' && (
                <span>
                  This is an inferred module dependency. It was projected from function calls or inheritance patterns because no explicit import parser mapped this connection directly.
                </span>
              )}
              {type === 'FUNCTION_CALLS_FUNCTION' && confidence !== 'NONE' && (
                <span>
                  Deterministic call path identified. <strong>{sourceLabel}</strong> executes a call mapped to <strong>{targetLabel}</strong> using imported scope or direct symbol resolution.
                </span>
              )}
              {(confidence === 'NONE' || type.includes('UNRESOLVED')) && (
                <span>
                  <strong>Possible unresolved reference.</strong> The calling variable type could not be resolved statically. This link is visually distinguished to represent an ambiguous call path.
                </span>
              )}
              {type.includes('CONTAINS') && (
                <span>
                  Structural AST containment fact. This edge denotes that the file <strong>{sourceLabel}</strong> contains the definition block of the function/class <strong>{targetLabel}</strong>.
                </span>
              )}
            </div>
          </div>
        </section>

        {hasEvidence && (
          <section style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
            <h3 style={{ margin: 0, fontSize: '10px', textTransform: 'uppercase', color: 'rgba(148,163,184,0.5)', letterSpacing: '0.08em', fontWeight: 700 }}>
              Evidence / Provenance
            </h3>
            <div style={{ display: 'flex', flexDirection: 'column', gap: '1px', background: 'rgba(255,255,255,0.01)', border: '1px solid rgba(255,255,255,0.04)', borderRadius: '8px', overflow: 'hidden' }}>
              {properties.resolution_method && (
                <div style={{ display: 'flex', justifyContent: 'space-between', padding: '10px 14px', borderBottom: '1px solid rgba(255,255,255,0.03)', fontSize: '11.5px' }}>
                  <span style={{ color: 'rgba(148,163,184,0.6)' }}>Resolution Method</span>
                  <span style={{ color: '#10b981', fontFamily: 'JetBrains Mono, monospace', fontSize: '11px', fontWeight: 600 }}>{properties.resolution_method}</span>
                </div>
              )}
              {evidenceVar && (
                <div style={{ display: 'flex', justifyContent: 'space-between', padding: '10px 14px', borderBottom: '1px solid rgba(255,255,255,0.03)', fontSize: '11.5px' }}>
                  <span style={{ color: 'rgba(148,163,184,0.6)' }}>Variable</span>
                  <span style={{ color: '#e2e8f0', fontFamily: 'JetBrains Mono, monospace', fontSize: '11px' }}>{evidenceVar}</span>
                </div>
              )}
              {evidenceType && (
                <div style={{ display: 'flex', justifyContent: 'space-between', padding: '10px 14px', borderBottom: '1px solid rgba(255,255,255,0.03)', fontSize: '11.5px' }}>
                  <span style={{ color: 'rgba(148,163,184,0.6)' }}>Inferred Type</span>
                  <span style={{ color: '#3b82f6', fontWeight: 600 }}>{evidenceType}</span>
                </div>
              )}
              {evidenceAssign && (
                <div style={{ display: 'flex', justifyContent: 'space-between', padding: '10px 14px', borderBottom: '1px solid rgba(255,255,255,0.03)', fontSize: '11.5px' }}>
                  <span style={{ color: 'rgba(148,163,184,0.6)' }}>Assignment</span>
                  <span style={{ color: '#e2e8f0', fontFamily: 'JetBrains Mono, monospace', fontSize: '11px' }}>{evidenceAssign}</span>
                </div>
              )}
              {evidenceLookup && (
                <div style={{ display: 'flex', justifyContent: 'space-between', padding: '10px 14px', fontSize: '11.5px' }}>
                  <span style={{ color: 'rgba(148,163,184,0.6)' }}>Method Lookup</span>
                  <span style={{ color: '#f97316', fontFamily: 'JetBrains Mono, monospace', fontSize: '11px', fontWeight: 600 }}>{evidenceLookup}</span>
                </div>
              )}
            </div>
          </section>
        )}
      </div>
    </div>
  );
};


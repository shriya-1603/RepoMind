import React, { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { motion, AnimatePresence } from 'framer-motion';
import {
  Zap, Search, Loader2, FileCode, Braces, Box, ArrowUpRight, FlaskConical, Info, AlertCircle, GitBranch,
} from 'lucide-react';
import { useRepo } from '../contexts/RepoContext';
import { getImpact, searchImpactTargets } from '../services/repoApi';
import type { ImpactCaller, ImpactNode, ImpactResult, ImpactDependentFile } from '../services/repoApi';
import { trackImpactAnalysis } from '../services/observability';

const TYPE_ICON = { function: Braces, class: Box, file: FileCode } as const;
const HOP_LABEL: Record<number, string> = { 1: 'Direct', 2: '2 hops away', 3: '3 hops away' };
const LIST_LIMIT = 60;

const shortPath = (p: string) => {
  const parts = p.split('/');
  return parts.length > 3 ? `…/${parts.slice(-3).join('/')}` : p;
};

// ── Target search (type-ahead over the analysed repository) ──────────────────
const TargetSearch: React.FC<{ analysisId: string; onPick: (n: ImpactNode) => void }> = ({ analysisId, onPick }) => {
  const [q, setQ] = useState('');
  const [results, setResults] = useState<ImpactNode[]>([]);
  const [loading, setLoading] = useState(false);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const term = q.trim();
    if (term.length < 2) { setResults([]); return; }
    let cancelled = false;
    setLoading(true);
    const t = setTimeout(() => {
      searchImpactTargets(analysisId, term)
        .then(r => { if (!cancelled) { setResults(r.results); setActive(0); setOpen(true); } })
        .catch(() => { if (!cancelled) setResults([]); })
        .finally(() => { if (!cancelled) setLoading(false); });
    }, 180);
    return () => { cancelled = true; clearTimeout(t); };
  }, [q, analysisId]);

  useEffect(() => {
    const close = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    document.addEventListener('mousedown', close);
    return () => document.removeEventListener('mousedown', close);
  }, []);

  const pick = (n: ImpactNode) => { onPick(n); setOpen(false); setQ(''); };

  return (
    <div ref={box} className="relative w-full">
      <Search size={15} className="absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-500" />
      <input
        value={q}
        onChange={e => setQ(e.target.value)}
        onFocus={() => results.length && setOpen(true)}
        onKeyDown={e => {
          if (!open || !results.length) return;
          if (e.key === 'ArrowDown') { e.preventDefault(); setActive(a => (a + 1) % results.length); }
          if (e.key === 'ArrowUp') { e.preventDefault(); setActive(a => (a - 1 + results.length) % results.length); }
          if (e.key === 'Enter') { e.preventDefault(); pick(results[active]); }
          if (e.key === 'Escape') setOpen(false);
        }}
        placeholder="Search a function, class or file…"
        aria-label="Search a function, class or file to analyse"
        className="w-full pl-10 pr-10 py-3 rounded-xl text-sm text-slate-200 placeholder:text-slate-600 bg-white/[0.03] border border-white/15 focus:outline-none focus:border-[#FF6B1A]/60"
      />
      {loading && <Loader2 size={14} className="absolute right-3.5 top-1/2 -translate-y-1/2 text-slate-500 animate-spin" />}
      <AnimatePresence>
        {open && q.trim().length >= 2 && (
          <motion.ul
            initial={{ opacity: 0, y: -4 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}
            className="absolute z-30 mt-1.5 w-full max-h-80 overflow-y-auto rounded-xl border border-white/12 bg-[#0B0C12] shadow-2xl py-1"
            role="listbox"
          >
            {results.length === 0 && !loading && (
              <li className="px-3.5 py-2.5 text-xs text-slate-500">No function, class or file matches “{q.trim()}”.</li>
            )}
            {results.map((n, i) => {
              const Icon = TYPE_ICON[n.type] ?? FileCode;
              return (
                <li key={n.id} role="option" aria-selected={i === active}>
                  <button
                    onMouseEnter={() => setActive(i)}
                    onClick={() => pick(n)}
                    className={`w-full text-left px-3.5 py-2 flex items-center gap-2.5 ${i === active ? 'bg-white/[0.06]' : ''}`}
                  >
                    <Icon size={13} className="text-[#FFB347] flex-shrink-0" />
                    <span className="text-xs text-slate-200 font-mono truncate">{n.label}</span>
                    {n.category === 'test' && <span className="text-[9px] px-1.5 py-0.5 rounded bg-white/5 text-slate-500">test</span>}
                    <span className="ml-auto text-[10px] text-slate-500 font-mono truncate max-w-[45%]">
                      {n.type === 'file' ? '' : `${shortPath(n.filePath)}${n.line ? `:${n.line}` : ''}`}
                    </span>
                  </button>
                </li>
              );
            })}
          </motion.ul>
        )}
      </AnimatePresence>
    </div>
  );
};

// ── Small pieces ─────────────────────────────────────────────────────────────
const Stat: React.FC<{ label: string; value: number; hint?: string }> = ({ label, value, hint }) => (
  <div className="rounded-xl border border-white/10 bg-white/[0.02] px-4 py-3">
    <div className="text-2xl font-bold text-slate-100 tabular-nums">{value.toLocaleString()}</div>
    <div className="text-[11px] text-slate-400 mt-0.5">{label}</div>
    {hint && <div className="text-[10px] text-slate-600 mt-0.5">{hint}</div>}
  </div>
);

const CallerRow: React.FC<{ c: ImpactCaller; onOpen: (id: string) => void }> = ({ c, onOpen }) => {
  const Icon = TYPE_ICON[c.type] ?? Braces;
  return (
    <button
      onClick={() => onOpen(c.id)}
      className="w-full text-left flex items-center gap-2.5 px-3 py-2 rounded-lg hover:bg-white/[0.04] group"
      title="Open in System Explorer"
    >
      <Icon size={12} className="text-slate-500 flex-shrink-0" />
      <span className="text-xs font-mono text-slate-200 truncate">{c.type === 'file' ? shortPath(c.label) : c.label}</span>
      {c.category === 'test' && <span className="text-[9px] px-1.5 py-0.5 rounded bg-white/5 text-slate-500 flex-shrink-0">test</span>}
      {c.confidence === 'LOW' && (
        <span className="text-[9px] px-1.5 py-0.5 rounded bg-amber-500/10 text-amber-300/80 flex-shrink-0"
          title="Linked by name: the receiver's type could not be determined, and this is the only definition with that name.">
          by name
        </span>
      )}
      <span className="ml-auto text-[10px] text-slate-500 font-mono truncate max-w-[50%]">
        {c.type === 'file' ? '' : `${shortPath(c.filePath)}${c.line ? `:${c.line}` : ''}`}
      </span>
      <ArrowUpRight size={11} className="text-slate-600 opacity-0 group-hover:opacity-100 flex-shrink-0" />
    </button>
  );
};

const Section: React.FC<{ title: string; count: number; children: React.ReactNode; note?: string }> = ({ title, count, children, note }) => (
  <section className="rounded-xl border border-white/10 bg-white/[0.015]">
    <header className="flex items-baseline gap-2 px-4 pt-3.5 pb-2">
      <h3 className="text-[11px] font-bold uppercase tracking-widest text-slate-400">{title}</h3>
      <span className="text-[11px] text-slate-500 tabular-nums">{count.toLocaleString()}</span>
      {note && <span className="ml-auto text-[10px] text-slate-600">{note}</span>}
    </header>
    <div className="px-1.5 pb-2">{children}</div>
  </section>
);

const Truncated: React.FC<{ shown: number; total: number }> = ({ shown, total }) =>
  total > shown ? <div className="px-3 py-1.5 text-[10px] text-slate-600">Showing {shown} of {total.toLocaleString()}.</div> : null;

// ── Page ─────────────────────────────────────────────────────────────────────
const ImpactAnalysis: React.FC = () => {
  const { analysisId, repoName } = useRepo();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const target = params.get('target');
  const [data, setData] = useState<ImpactResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!analysisId || !target) { setData(null); setError(null); return; }
    let cancelled = false;
    const t0 = Date.now();
    setLoading(true); setError(null);
    getImpact(analysisId, target)
      .then(r => { if (!cancelled) { setData(r); trackImpactAnalysis(analysisId, repoName || '', Date.now() - t0, true); } })
      .catch(e => {
        if (cancelled) return;
        setData(null);
        setError(e?.status === 404 || /not found/i.test(e?.message ?? '') ? 'Nothing in this repository matches that target.' : (e?.message || 'Impact analysis failed.'));
        trackImpactAnalysis(analysisId, repoName || '', Date.now() - t0, false);
      })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [analysisId, target, repoName]);

  const pick = (n: ImpactNode) => setParams({ target: n.id });
  const openInExplorer = (id: string) => navigate(`/graph?node=${encodeURIComponent(id)}`);

  const byHop = useMemo(() => {
    const m = new Map<number, ImpactCaller[]>();
    for (const c of data?.callers ?? []) m.set(c.hop, [...(m.get(c.hop) ?? []), c]);
    return [...m.entries()].sort((a, b) => a[0] - b[0]);
  }, [data]);

  const files = data?.dependentFiles ?? [];
  const sourceFiles = files.filter(f => f.category !== 'test');
  const testFiles = files.filter(f => f.category === 'test');
  const tn = data?.targetNode;
  const TargetIcon = tn ? TYPE_ICON[tn.type] ?? FileCode : FileCode;

  const fileRow = (f: ImpactDependentFile) => (
    <div key={f.path} className="flex items-center gap-2.5 px-3 py-1.5 text-xs">
      <FileCode size={12} className="text-slate-500 flex-shrink-0" />
      <span className="font-mono text-slate-300 truncate" title={f.path}>{f.path}</span>
      <span className="ml-auto text-[10px] text-slate-500 flex-shrink-0">
        {f.reason === 'imports' ? 'imports it' : 'calls into it'}{f.hop > 1 ? ` · ${f.hop} hops` : ''}
      </span>
    </div>
  );

  return (
    <div className="h-full overflow-y-auto">
      <div className="max-w-5xl mx-auto px-4 sm:px-6 py-6 space-y-5">
        <div>
          <h1 className="font-bold text-slate-100 flex items-center gap-2 font-[Syne] text-lg">
            <Zap size={18} className="text-[#FF6B1A]" /> Impact Analysis
          </h1>
          <p className="text-xs text-slate-500 mt-1">
            Pick a function, class or file to see everything in {repoName ?? 'this repository'} that depends on it: its callers, the code that imports it and its subclasses.
          </p>
        </div>

        {analysisId && <TargetSearch analysisId={analysisId} onPick={pick} />}

        {!target && !loading && (
          <div className="rounded-xl border border-dashed border-white/10 px-5 py-10 text-center text-sm text-slate-500">
            Search for something above, or open a function in System Explorer and choose “Impact”.
          </div>
        )}

        {loading && (
          <div className="flex items-center gap-2 text-sm text-slate-400 py-8 justify-center">
            <Loader2 size={16} className="animate-spin" /> Tracing dependents…
          </div>
        )}

        {error && !loading && (
          <div className="flex items-center gap-2 rounded-xl border border-rose-500/30 bg-rose-500/5 px-4 py-3 text-sm text-rose-300">
            <AlertCircle size={15} /> {error}
          </div>
        )}

        {data && tn && !loading && (
          <>
            <div className="rounded-xl border border-white/10 bg-white/[0.02] px-4 py-3.5 flex items-start gap-3">
              <TargetIcon size={18} className="text-[#FFB347] mt-0.5 flex-shrink-0" />
              <div className="min-w-0">
                <div className="text-sm font-mono text-slate-100 truncate">{tn.label}</div>
                <div className="text-[11px] text-slate-500 font-mono truncate">
                  {tn.type === 'file' ? tn.language : `${tn.filePath}${tn.line ? `:${tn.line}` : ''}`}
                </div>
              </div>
              <button
                onClick={() => openInExplorer(tn.id)}
                className="ml-auto text-[11px] text-slate-400 hover:text-[#FF6B1A] flex items-center gap-1 flex-shrink-0"
              >
                <GitBranch size={12} /> Open in Explorer
              </button>
            </div>

            {tn.alternatives && tn.alternatives.length > 0 && (
              <div className="text-[11px] text-slate-500">
                Also named like this:{' '}
                {tn.alternatives.slice(0, 5).map((a, i) => (
                  <button key={a.id} onClick={() => pick(a)} className="font-mono text-slate-400 hover:text-[#FF6B1A]">
                    {i > 0 && ', '}{a.label} <span className="text-slate-600">({shortPath(a.filePath)})</span>
                  </button>
                ))}
              </div>
            )}

            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <Stat label="Direct callers" value={data.counts.directCallers} />
              <Stat label="Indirect callers" value={data.counts.indirectCallers} hint={`up to ${data.maxHops} hops`} />
              <Stat label="Dependent source files" value={data.counts.dependentSourceFiles} />
              <Stat label="Test files affected" value={data.counts.testFiles} />
            </div>

            {data.isLowerBound && (
              <div className="flex items-start gap-2 text-[11px] text-slate-500 leading-relaxed">
                <Info size={13} className="mt-0.5 flex-shrink-0" />
                <span>
                  These are <strong className="text-slate-400">at least</strong> the code paths that depend on it. Calls made through
                  values whose type can't be known without running the code (callbacks, dynamic properties, reflection) are not traced.
                  Rows marked “by name” were linked by a unique method name.
                </span>
              </div>
            )}

            {byHop.length === 0 && data.subclasses.length === 0 && files.length === 0 && (
              <div className="rounded-xl border border-white/10 px-4 py-6 text-sm text-slate-400 text-center">
                Nothing else in the repository calls, imports or extends this. Changing it should be safe for the rest of the code
                {data.isLowerBound ? ', unless it is reached dynamically or from outside the repository' : ''}.
              </div>
            )}

            <div className="grid lg:grid-cols-2 gap-4">
              <div className="space-y-4">
                {byHop.map(([hop, list]) => (
                  <Section key={hop} title={`${HOP_LABEL[hop] ?? `${hop} hops`} callers`} count={list.length}
                    note={hop === 1 ? 'call it directly' : 'call a direct caller'}>
                    {list.slice(0, LIST_LIMIT).map(c => <CallerRow key={c.id} c={c} onOpen={openInExplorer} />)}
                    <Truncated shown={Math.min(LIST_LIMIT, list.length)} total={list.length} />
                  </Section>
                ))}
                {data.subclasses.length > 0 && (
                  <Section title="Subclasses" count={data.subclasses.length}>
                    {data.subclasses.slice(0, LIST_LIMIT).map(c => <CallerRow key={c.id} c={c} onOpen={openInExplorer} />)}
                  </Section>
                )}
              </div>
              <div className="space-y-4">
                {sourceFiles.length > 0 && (
                  <Section title="Source files to review" count={sourceFiles.length}>
                    {sourceFiles.slice(0, LIST_LIMIT).map(fileRow)}
                    <Truncated shown={Math.min(LIST_LIMIT, sourceFiles.length)} total={sourceFiles.length} />
                  </Section>
                )}
                {testFiles.length > 0 && (
                  <Section title="Tests to run" count={testFiles.length}>
                    <div className="px-3 pb-1 text-[10px] text-slate-600 flex items-center gap-1"><FlaskConical size={10} /> Test files that exercise this code</div>
                    {testFiles.slice(0, LIST_LIMIT).map(fileRow)}
                    <Truncated shown={Math.min(LIST_LIMIT, testFiles.length)} total={testFiles.length} />
                  </Section>
                )}
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  );
};

export default ImpactAnalysis;

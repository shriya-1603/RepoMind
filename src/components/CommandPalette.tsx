import React, { useState, useEffect, useRef } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { useNavigate } from 'react-router-dom';
import { Search, FileCode, Zap, Sparkles, LayoutDashboard, GitBranch, Shield, ArrowRight, Braces, Box } from 'lucide-react';
import { useRepo } from '../contexts/RepoContext';
import { getGraphReal } from '../services/repoApi';
import type { RealGraphNode } from '../services/repoApi';

const MAX_SYMBOL_RESULTS = 40;

interface CommandPaletteProps {
  isOpen: boolean;
  onClose: () => void;
}

interface CommandItem {
  id: string;
  title: string;
  subtitle: string;
  category: 'Actions' | 'Files' | 'Functions' | 'Classes';
  icon: React.ComponentType<any>;
  action: () => void;
}

const CommandPalette: React.FC<CommandPaletteProps> = ({ isOpen, onClose }) => {
  const [query, setQuery] = useState('');
  const [selectedIndex, setSelectedIndex] = useState(0);
  const containerRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const navigate = useNavigate();
  const { analysisId } = useRepo();
  const [symbols, setSymbols] = useState<RealGraphNode[]>([]);

  // Files, functions and classes of the active repository (the graph request is shared and cached).
  useEffect(() => {
    if (!isOpen || !analysisId) return;
    let cancelled = false;
    getGraphReal(analysisId)
      .then(g => {
        if (cancelled) return;
        setSymbols(g.nodes.filter(n => n.type === 'file' || n.type === 'function' || n.type === 'class'));
      })
      .catch(() => { if (!cancelled) setSymbols([]); });
    return () => { cancelled = true; };
  }, [isOpen, analysisId]);

  // Reset indices and focus on open
  useEffect(() => {
    if (isOpen) {
      setQuery('');
      setSelectedIndex(0);
      setTimeout(() => inputRef.current?.focus(), 80);
    }
  }, [isOpen]);

  // Click outside to close
  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        onClose();
      }
    };
    if (isOpen) {
      document.addEventListener('mousedown', handleClickOutside);
    }
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, [isOpen, onClose]);

  // Command palette contents
  const actions: CommandItem[] = [
    { id: 'act-dash',   title: 'Jump to Dashboard',         subtitle: 'Overview of repository metrics', category: 'Actions', icon: LayoutDashboard, action: () => { navigate('/dashboard'); onClose(); } },
    { id: 'act-graph',  title: 'Open System Explorer',       subtitle: 'Interactive dependency visualization', category: 'Actions', icon: GitBranch, action: () => { navigate('/graph'); onClose(); } },
    { id: 'act-search', title: 'Open Code Search',          subtitle: 'Find code by describing it in plain English', category: 'Actions', icon: Sparkles, action: () => { navigate('/search'); onClose(); } },
    { id: 'act-impact', title: 'Open Impact Analysis',      subtitle: 'What depends on a file or function', category: 'Actions', icon: Zap, action: () => { navigate('/impact'); onClose(); } },
    { id: 'act-onbd',   title: 'Start AI Onboarding',       subtitle: 'Guided walkthrough of codebase', category: 'Actions', icon: Shield, action: () => { navigate('/onboard'); onClose(); } },
  ];

  const q = query.trim().toLowerCase();
  const filteredActions = actions.filter(item =>
    item.title.toLowerCase().includes(q) || item.subtitle.toLowerCase().includes(q));

  // Symbols only once the user types, ranked: exact name, name prefix, name contains, path contains.
  const symbolItems: CommandItem[] = q.length < 2 ? [] : symbols
    .map(n => {
      const name = n.label.split('/').pop()!.toLowerCase();
      const path = String(n.metadata?.file_path ?? n.metadata?.path ?? n.label).toLowerCase();
      const rank = name === q ? 0 : name.startsWith(q) ? 1 : name.includes(q) ? 2 : path.includes(q) ? 3 : -1;
      return { n, rank };
    })
    .filter(x => x.rank >= 0)
    .sort((a, b) => a.rank - b.rank || a.n.label.length - b.n.label.length)
    .slice(0, MAX_SYMBOL_RESULTS)
    .map(({ n }) => {
      const file = String(n.metadata?.file_path ?? n.metadata?.path ?? '');
      const isFile = n.type === 'file';
      return {
        id: n.id,
        title: isFile ? n.label.split('/').pop()! : n.label,
        subtitle: isFile ? n.label : `${file}${n.metadata?.line_number ? `:${n.metadata.line_number}` : ''}`,
        category: isFile ? 'Files' : n.type === 'class' ? 'Classes' : 'Functions',
        icon: isFile ? FileCode : n.type === 'class' ? Box : Braces,
        action: () => { navigate(`/graph?node=${encodeURIComponent(n.id)}`); onClose(); },
      } as CommandItem;
    });

  const filtered = [...filteredActions, ...symbolItems];

  // Handle keyboard interaction
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (!isOpen) return;

      if (e.key === 'ArrowDown') {
        e.preventDefault();
        setSelectedIndex(prev => (prev + 1) % Math.max(1, filtered.length));
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        setSelectedIndex(prev => (prev - 1 + filtered.length) % Math.max(1, filtered.length));
      } else if (e.key === 'Enter') {
        e.preventDefault();
        if (filtered[selectedIndex]) {
          filtered[selectedIndex].action();
        }
      } else if (e.key === 'Escape') {
        e.preventDefault();
        onClose();
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, filtered, selectedIndex, onClose]);

  // Auto-scroll selected item into view
  const itemsContainerRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const activeEl = itemsContainerRef.current?.querySelector('[data-active="true"]');
    if (activeEl) {
      activeEl.scrollIntoView({ block: 'nearest' });
    }
  }, [selectedIndex]);

  // Group items by category for rendering
  const categories = filtered.reduce((acc, item) => {
    if (!acc[item.category]) acc[item.category] = [];
    acc[item.category].push(item);
    return acc;
  }, {} as Record<string, CommandItem[]>);

  // Flattened index mapping to get correct index mapping
  let currentIndexTracker = 0;

  return (
    <AnimatePresence>
      {isOpen && (
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.15 }}
          className="fixed inset-0 bg-black/60 backdrop-blur-md z-50 flex items-start justify-center pt-[12vh] px-4"
        >
          <motion.div
            initial={{ scale: 0.96, y: -8 }}
            animate={{ scale: 1, y: 0 }}
            exit={{ scale: 0.96, y: -8 }}
            transition={{ type: 'spring', damping: 25, stiffness: 350 }}
            ref={containerRef}
            className="w-full max-w-xl glass border border-white/10 rounded-2xl shadow-2xl glow-indigo overflow-hidden flex flex-col"
          >
            {/* Input bar */}
            <div className="flex items-center gap-3 px-4 py-3.5 border-b border-white/5">
              <Search size={18} className="text-slate-500 flex-shrink-0" />
              <input
                ref={inputRef}
                value={query}
                onChange={e => {
                  setQuery(e.target.value);
                  setSelectedIndex(0);
                }}
                placeholder="Search files, functions, classes or actions…"
                className="flex-1 bg-transparent text-sm text-slate-200 placeholder-slate-600 focus:outline-none"
              />
              <span className="text-[10px] bg-white/5 border border-white/10 text-slate-500 rounded px-1.5 py-0.5 font-mono">
                ESC
              </span>
            </div>

            {/* Results */}
            <div
              ref={itemsContainerRef}
              className="flex-1 max-h-[340px] overflow-y-auto p-2 space-y-3"
            >
              {filtered.length === 0 ? (
                <div className="py-12 text-center">
                  <span className="text-xs text-slate-500">No results found for "{query}"</span>
                </div>
              ) : (
                Object.entries(categories).map(([catName, items]) => (
                  <div key={catName}>
                    <div className="text-[10px] text-slate-600 uppercase tracking-widest font-semibold px-3 mb-1.5 mt-1">
                      {catName}
                    </div>
                    <div className="space-y-0.5">
                      {items.map(item => {
                        const globalIndex = currentIndexTracker++;
                        const isActive = globalIndex === selectedIndex;
                        const Icon = item.icon;

                        return (
                          <button
                            key={item.id}
                            data-active={isActive}
                            onClick={item.action}
                            onMouseEnter={() => setSelectedIndex(globalIndex)}
                            className={`w-full text-left px-3 py-2 rounded-xl flex items-center gap-3 transition-all relative ${
                              isActive ? 'bg-white/[0.05] border border-white/5 shadow-inner' : 'border border-transparent'
                            }`}
                          >
                            <div className={`w-8 h-8 rounded-lg flex items-center justify-center transition-all ${
                              isActive ? 'bg-indigo-500/20 text-indigo-400' : 'bg-white/[0.03] text-slate-500'
                            }`}>
                              <Icon size={15} />
                            </div>
                            <div className="flex-1 min-w-0">
                              <div className={`text-xs font-semibold ${isActive ? 'text-slate-100' : 'text-slate-400'}`}>
                                {item.title}
                              </div>
                              <div className="text-[10px] text-slate-600 truncate font-mono mt-0.5">
                                {item.subtitle}
                              </div>
                            </div>
                            {isActive && (
                              <motion.div
                                layoutId="arrow-run"
                                className="text-indigo-400 text-xs font-semibold flex items-center gap-1"
                              >
                                Run <ArrowRight size={10} />
                              </motion.div>
                            )}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                ))
              )}
            </div>

            {/* Footer */}
            <div className="px-4 py-2 bg-white/[0.01] border-t border-white/5 flex items-center justify-between text-[10px] text-slate-600">
              <div className="flex items-center gap-3">
                <span><kbd className="font-mono">↑↓</kbd> Navigate</span>
                <span><kbd className="font-mono">↵</kbd> Select</span>
              </div>
              <div>
                <span>Press <kbd className="font-mono font-semibold">Cmd+K</kbd> to toggle anywhere</span>
              </div>
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
};

export default CommandPalette;

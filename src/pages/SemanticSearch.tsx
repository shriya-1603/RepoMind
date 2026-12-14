import React, { useState, useRef, useEffect } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import {
  Search, Sparkles, Send, FileCode,
  Bot, User, Loader2, BookOpen, GitBranch,
} from 'lucide-react';
import { useRepo } from '../contexts/RepoContext';
import { getSemanticIndexStatus, getSemanticSearchReal } from '../services/repoApi';
import type { SemanticIndexStatus } from '../services/repoApi';
import type { SemanticSearchResult } from '../services/repoApi';
import { trackSearch } from '../services/observability';

// ── Suggested Queries ─────────────────────────────────────────────────────
const SUGGESTED_QUERIES = [
  'How are auth tokens validated?',
  'Where is rate limiting implemented?',
  'How does the graph layout work?',
  'What manages global user state?',
  'Which files handle API errors?',
];

interface Message {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  sources?: string[];
  loading?: boolean;
}

const typeNodeColors: Record<string, string> = {
  component: '#FF6F61', hook: '#DAA520', util: '#F5E8D8',
  type: '#FF4500', context: '#FF8C00', api: '#FFA500', page: '#FFA07A',
};

// ── Streaming Text Hook ───────────────────────────────────────────────────
const useStreamText = (text: string, speed = 10, active = true) => {
  const [displayedText, setDisplayedText] = useState('');
  const [isStreaming, setIsStreaming] = useState(false);

  useEffect(() => {
    if (!active || !text) {
      setDisplayedText(text);
      setIsStreaming(false);
      return;
    }
    setDisplayedText('');
    setIsStreaming(true);
    let count = 0;
    const interval = setInterval(() => {
      count += 2; // Stream 2 chars per tick for smooth natural output
      if (count <= text.length) {
        setDisplayedText(text.slice(0, count));
      } else {
        setDisplayedText(text);
        setIsStreaming(false);
        clearInterval(interval);
      }
    }, speed);
    return () => {
      clearInterval(interval);
      setIsStreaming(false);
    };
  }, [text, speed, active]);

  return { displayedText, isStreaming };
};

const FormattedAnswer: React.FC<{ text: string }> = ({ text }) => {
  const parts = text.split(/(`[^`]+`|\*\*[^*]+\*\*)/g);
  return (
    <span>
      {parts.map((part, i) => {
        if (part.startsWith('`') && part.endsWith('`')) {
          return (
            <span
              key={i}
              className="font-mono text-[#FFB347] bg-white/[0.06] px-1.5 py-0.5 rounded text-[11px] border border-white/10 font-normal inline-block align-baseline"
              style={{ color: '#FFB347', backgroundColor: 'rgba(255, 179, 71, 0.1)', textDecoration: 'none' }}
            >
              {part.slice(1, -1)}
            </span>
          );
        }
        if (part.startsWith('**') && part.endsWith('**')) {
          return (
            <strong key={i} className="text-slate-100 font-semibold" style={{ color: '#F1F5F9' }}>
              {part.slice(2, -2)}
            </strong>
          );
        }
        return <span key={i}>{part}</span>;
      })}
    </span>
  );
};

// ── AI Message Bubble ──────────────────────────────────────────────────────
interface MessageBubbleProps {
  msg: Message;
  isLatestAssistant: boolean;
  onFollowUpClick: (query: string) => void;
}
const MessageBubble: React.FC<MessageBubbleProps> = ({ msg, isLatestAssistant, onFollowUpClick }) => {
  const shouldStream = isLatestAssistant && msg.role === 'assistant' && !msg.loading && msg.id !== 'welcome';
  const { displayedText, isStreaming } = useStreamText(msg.content, 8, shouldStream);

  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      className={`flex gap-3 ${msg.role === 'user' ? 'flex-row-reverse' : ''}`}
    >
      {/* Avatar */}
      <div className={`w-8 h-8 rounded-full flex-shrink-0 flex items-center justify-center ${
        msg.role === 'assistant'
          ? 'bg-gradient-to-br from-[#FF6B1A] to-[#FFB347]'
          : 'bg-gradient-to-br from-slate-700 to-slate-800'
      }`}>
        {msg.role === 'assistant' ? <Bot size={16} className="text-white" /> : <User size={14} className="text-white" />}
      </div>

      {/* Bubble */}
      <div className={`max-w-[85%] ${msg.role === 'user' ? 'items-end' : 'items-start'} flex flex-col gap-1.5 w-full`}>
        <div className={`rounded-2xl px-4 py-3.5 text-xs leading-relaxed w-full ${
          msg.role === 'user'
            ? 'bg-[#FF6B1A]/10 border border-[#FF6B1A]/35 text-slate-200 rounded-tr-sm'
            : 'bg-[#0E0E0E] border border-[#222222] rounded-tl-sm text-slate-300 font-light'
        }`}>
          {msg.loading ? (
            <div className="flex items-center gap-2 py-1">
              <Loader2 size={14} className="text-[#FF6B1A] animate-spin" />
              <span className="text-slate-500 text-xs font-mono">Analyzing codebase AST & semantic index...</span>
            </div>
          ) : (
            <div className="space-y-4">
              {/* Answer Pane */}
              <div className="whitespace-pre-wrap">
                <FormattedAnswer text={shouldStream ? displayedText : msg.content} />
                {shouldStream && isStreaming && (
                  <span className="text-[#FF6B1A] cursor-blink inline-block ml-0.5">▊</span>
                )}
              </div>

              {/* Sources Pane */}
              {msg.sources && msg.sources.length > 0 && !isStreaming && (
                <div className="pt-3 border-t border-white/5 space-y-2">
                  <div className="text-[10px] uppercase tracking-wider text-slate-500 font-bold font-mono">Sources</div>
                  <div className="flex flex-wrap gap-2">
                    {msg.sources.map(src => (
                      <span key={src} className="inline-flex items-center gap-1.5 px-3 py-1 rounded-lg bg-[#131313] border border-[#222222] font-mono text-[10px] text-[#FFB347] hover:text-[#FF6B1A] hover:border-[#FF6B1A]/40 transition-colors cursor-pointer">
                        <FileCode size={10} />
                        {src.split('/').pop()}
                      </span>
                    ))}
                  </div>
                </div>
              )}

              {/* Related Components Pane */}
              {msg.sources && msg.sources.length > 0 && !isStreaming && (
                <div className="pt-3 border-t border-white/5 space-y-2">
                  <div className="text-[10px] uppercase tracking-wider text-slate-500 font-bold font-mono">Related Components</div>
                  <div className="grid grid-cols-2 gap-2">
                    {msg.sources.slice(0, 2).map((src, i) => {
                      const name = src.split('/').pop() || '';
                      return (
                        <div key={i} className="p-2 rounded-xl bg-[#131313] border border-[#222222] text-[10px] font-mono flex items-center justify-between">
                          <span className="text-slate-400 truncate max-w-[120px]">{name}</span>
                          <span className="badge badge-yellow text-[8px] flex-shrink-0">Active</span>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>

        {/* Suggested follow-up pills */}
        {msg.role === 'assistant' && !msg.loading && isLatestAssistant && !isStreaming && (
          <motion.div
            initial={{ opacity: 0, y: 4 }}
            animate={{ opacity: 1, y: 0 }}
            className="flex flex-wrap gap-1.5 mt-2 pl-0.5"
          >
            {['Where is this token refreshed?', 'Show me the test for this', 'What are the security implications?'].map(q => (
              <button
                key={q}
                onClick={() => onFollowUpClick(q)}
                className="text-[9px] font-semibold px-2.5 py-1 glass rounded-full border border-[#222222] bg-[#0E0E0E] text-[#FFB347] hover:text-[#FF6B1A] hover:border-[#FF6B1A]/30 transition-all active:scale-95 shadow-sm"
              >
                {q}
              </button>
            ))}
          </motion.div>
        )}
      </div>
    </motion.div>
  );
};

// ── Semantic Search Page ───────────────────────────────────────────────────────────────────────

const SemanticSearch: React.FC = () => {
  const { analysisId, repoName } = useRepo();
  const activeRepoLabel = repoName ?? 'this repository';
  const [query, setQuery] = useState('');
  const [messages, setMessages] = useState<Message[]>(() => {
    return analysisId ? [] : [
      {
        id: 'welcome',
        role: 'assistant',
        content: `No repository has been imported yet.\n\nImport a repository from the **Dashboard** to start asking questions about its codebase.`,
      },
    ];
  });
  
  // Set search results to empty list initially when active analysisId exists to avoid mock data
  const [searchResults, setSearchResults] = useState<SemanticSearchResult[]>([]);
  
  const [isSearching, setIsSearching] = useState(false);
  const [expandedResultIdx, setExpandedResultIdx] = useState<number | null>(null);
  
  const inputRef = useRef<HTMLInputElement>(null);
  const chatEndRef = useRef<HTMLDivElement>(null);

  const [searchError, setSearchError] = useState<string | null>(null);
  const [indexedCount, setIndexedCount] = useState<number | null>(null);
  const [indexStatus, setIndexStatus] = useState<SemanticIndexStatus | null>(null);

  // Semantic (embedding) index: built in the background after analysis; keyword search works meanwhile
  useEffect(() => {
    if (!analysisId) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    const poll = () => {
      getSemanticIndexStatus(analysisId)
        .then(s => {
          if (cancelled) return;
          setIndexStatus(s);
          if (s.state === 'building') timer = setTimeout(poll, 4000);
        })
        .catch(() => { if (!cancelled) setIndexStatus(null); });
    };
    poll();
    return () => { cancelled = true; clearTimeout(timer); };
  }, [analysisId]);
  const isLoading = isSearching;

  const handleSearch = async (q: string) => {
    if (!q.trim()) return;
    const trimmed = q.trim();
    setQuery('');
    setSearchError(null);

    const userMsg: Message = { id: `u-${Date.now()}`, role: 'user', content: trimmed };
    const loadingMsg: Message = { id: `l-${Date.now()}`, role: 'assistant', content: '', loading: true };

    setMessages(prev => [...prev, userMsg, loadingMsg]);
    setIsSearching(true);

    let answerContent = '';
    let sourcesList: string[] = [];

    const startTime = Date.now();

    if (analysisId) {
      try {
        const response = await getSemanticSearchReal(analysisId, trimmed);
        if (typeof response.indexed === 'number') setIndexedCount(response.indexed);
        const durationMs = Date.now() - startTime;
        trackSearch(analysisId, repoName || 'unknown', durationMs, true);

        {
          const results = response.results || [];
          setSearchResults(results);
          if (results.length > 0) {
            const topFiles = Array.from(new Set(results.map(r => r.filePath).filter(Boolean)));
            if (response.synthesis) {
              answerContent = response.synthesis;
            } else {
              const topHit = results[0];
              const lineInfo = topHit.lineStart ? ` (line ${topHit.lineStart})` : '';
              answerContent = `Found **${results.length}** grounded results across **${topFiles.length}** file(s) in this repository.\n\n` +
                `**Primary Location**: \`${topHit.filePath}\`${lineInfo}\n` +
                `*${topHit.reason}*\n\n` +
                `**Key Entities**:\n` +
                results.slice(0, 4).map(r => `- **\`${r.name || r.filePath.split('/').pop()}\`** in \`${r.filePath}\`${r.lineStart ? `:${r.lineStart}` : ''} — ${r.reason}`).join('\n');
            }
            sourcesList = topFiles;
          } else {
            answerContent = `I searched the codebase for "${trimmed}" but found no matching results. Please try another query.`;
          }
        }
      } catch (err: any) {
        const durationMs = Date.now() - startTime;
        trackSearch(analysisId, repoName || 'unknown', durationMs, false);
        console.error(err);
        answerContent = `Search failed: ${err.message || 'Unknown error'}`;
        setSearchError(err.message || 'Search failed');
      }
    } else {
      answerContent = 'Import a repository from the **Dashboard** first.';
    }

    const responseMsg: Message = {
      id: `a-${Date.now()}`,
      role: 'assistant',
      content: answerContent,
      sources: sourcesList,
    };

    setMessages(prev => [...prev.filter(m => !m.loading), responseMsg]);
    setIsSearching(false);

    setTimeout(() => {
      chatEndRef.current?.scrollIntoView({ behavior: 'smooth' });
    }, 100);
  };

  return (
    <div className="flex h-[calc(100vh-56px)] font-sans relative">
      {/* Scan line overlay */}
      <div className="absolute inset-0 pointer-events-none z-30 opacity-[0.015]" style={{ background: 'linear-gradient(rgba(18, 16, 16, 0) 50%, rgba(0, 0, 0, 0.25) 50%), linear-gradient(90deg, rgba(255, 0, 0, 0.06), rgba(0, 255, 0, 0.02), rgba(0, 0, 255, 0.06))', backgroundSize: '100% 4px, 6px 100%' }} />

      {/* No-repo empty state */}
      {!analysisId && (
        <div className="flex-1 flex flex-col items-center justify-center gap-4 text-center p-8">
          <div className="w-14 h-14 rounded-2xl bg-white/5 border border-white/10 flex items-center justify-center">
            <GitBranch size={24} className="text-slate-500" />
          </div>
          <div>
            <div className="text-sm font-semibold text-slate-300">No Repository Imported</div>
            <p className="text-xs text-slate-500 mt-1 max-w-xs leading-relaxed">
              Import a repository from the Dashboard to use Code Search.
            </p>
          </div>
        </div>
      )}

      {/* Main UI — only shown when analysisId exists */}
      {analysisId && (<>

      {/* Chat Panel */}
      <div className="flex-1 flex flex-col min-w-0 bg-transparent">
        {/* Header */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-white/12 bg-white/[0.03]">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-xl bg-gradient-to-br from-[#FF6B1A] to-[#FFB347] flex items-center justify-center">
              <Sparkles size={16} className="text-white" />
            </div>
            <div>
              <h1 className="font-semibold text-slate-200 text-sm font-[Syne]">Code Search</h1>
              <p className="text-xs text-slate-500">Describe what you are looking for in {activeRepoLabel}</p>
            </div>
          </div>
          <div className="flex flex-col items-end gap-0.5">
            {indexedCount !== null && (
              <div className="flex items-center gap-2">
                <div className="w-1.5 h-1.5 rounded-full bg-emerald-400" />
                <span className="text-[10px] font-mono text-slate-500 uppercase tracking-widest font-bold">{indexedCount.toLocaleString()} definitions indexed</span>
              </div>
            )}
            {indexStatus?.state === 'building' && (
              <span className="text-[10px] text-amber-300/80" title="Until it finishes, search matches words only">
                Building semantic index{indexStatus.total ? ` (${indexStatus.done ?? 0} of ${indexStatus.total})` : ''}…
              </span>
            )}
            {indexStatus?.state === 'none' && (
              <span className="text-[10px] text-slate-600" title="Semantic search needs the local embedding model; search matches words only">
                Keyword search only
              </span>
            )}
          </div>
        </div>

        {/* Suggested Queries or initial page state */}
        {messages.length <= 1 ? (
          <div className="flex-1 flex flex-col items-center justify-center p-8 max-w-2xl mx-auto space-y-6 text-center w-full">
            <div className="space-y-2">
              <h1 className="text-[40px] font-extrabold text-[#F5F5F5] font-[Syne] tracking-tight leading-none">
                Query Repository Memory
              </h1>
              <p className="text-[#A0A0A0] text-xs leading-relaxed max-w-md mx-auto">
                Ask questions about structures, endpoints, or data models in natural language.
              </p>
            </div>

            <div className="w-full space-y-4">
              <div className="flex items-center gap-3 rounded-2xl border border-[#222222] px-4 py-3.5 focus-within:border-[#FF6B1A]/40 transition-all bg-[#0E0E0E] shadow-2xl">
                <Search size={18} className="text-slate-500 flex-shrink-0" />
                <input
                  value={query}
                  onChange={e => setQuery(e.target.value)}
                  onKeyDown={e => e.key === 'Enter' && handleSearch(query)}
                  placeholder="Ask RepoMind about the codebase..."
                  className="flex-1 bg-transparent text-sm text-[#F5F5F5] placeholder-slate-600 focus:outline-none font-sans"
                />
                <button
                  onClick={() => handleSearch(query)}
                  disabled={!query.trim() || isLoading}
                  className="px-4 py-2 rounded-xl bg-[#FF6B1A] hover:bg-[#FFB347] disabled:opacity-40 text-white text-xs font-bold transition-all shadow-md flex items-center gap-1.5"
                >
                  {isLoading ? <Loader2 size={12} className="animate-spin" /> : <Send size={12} />} Search
                </button>
              </div>

              <div className="pt-2">
                <p className="text-[10px] text-slate-600 mb-3 uppercase tracking-widest font-mono font-bold">Suggested queries</p>
                <div className="flex flex-wrap justify-center gap-2">
                  {SUGGESTED_QUERIES.map(sq => (
                    <button
                      key={sq}
                      onClick={() => handleSearch(sq)}
                      className="text-xs px-3.5 py-2 rounded-xl border border-[#222222] bg-[#0E0E0E] text-[#A0A0A0] hover:text-[#F5F5F5] hover:border-[#FF6B1A]/40 transition-all font-medium active:scale-95"
                    >
                      {sq}
                    </button>
                  ))}
                </div>
              </div>
            </div>
          </div>
        ) : (
          /* Normal Chat Messages screen */
          <>
            <div className="flex-1 overflow-y-auto p-6 space-y-4">
              {messages.map((msg, idx) => {
                const isLatestAssistant = idx === messages.length - 1 && msg.role === 'assistant';
                return (
                  <MessageBubble
                    key={msg.id}
                    msg={msg}
                    isLatestAssistant={isLatestAssistant}
                    onFollowUpClick={handleSearch}
                  />
                );
              })}
              <div ref={chatEndRef} />
            </div>

            {/* Input */}
            <div className="px-6 py-4 border-t border-white/12 bg-white/[0.02]">
              <div className="flex items-center gap-3 glass rounded-2xl border border-[#222222] px-4 py-3 focus-within:border-[#FF6B1A]/40 transition-all bg-[#0E0E0E]">
                <Search size={16} className="text-slate-500 flex-shrink-0" />
                <input
                  ref={inputRef}
                  value={query}
                  onChange={e => setQuery(e.target.value)}
                  onKeyDown={e => e.key === 'Enter' && handleSearch(query)}
                  placeholder="Ask anything about the codebase..."
                  className="flex-1 bg-transparent text-sm text-slate-300 placeholder-slate-600 focus:outline-none font-sans"
                />
                <motion.button
                  onClick={() => handleSearch(query)}
                  disabled={!query.trim() || isLoading}
                  whileHover={{ scale: 1.05 }}
                  whileTap={{ scale: 0.95 }}
                  className="w-8 h-8 rounded-xl bg-[#FF6B1A] flex items-center justify-center disabled:opacity-40 disabled:cursor-not-allowed transition-all shadow-md"
                >
                  {isLoading ? <Loader2 size={14} className="text-white animate-spin" /> : <Send size={14} className="text-white" />}
                </motion.button>
              </div>
              <p className="text-[10px] text-slate-700 mt-2 text-center font-mono">
                Results are ranked by matching your words against the repository's names, paths, doc comments and code.
              </p>
            </div>
          </>
        )}
      </div>

      {/* Results Sidebar */}
      <motion.div
        initial={{ x: 360 }}
        animate={{ x: 0 }}
        className="w-80 glass border-l border-white/12 flex flex-col flex-shrink-0 overflow-hidden"
      >
        <div className="flex flex-col gap-2 px-4 py-4 border-b border-white/12 bg-white/[0.03]">
          <div className="flex items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <BookOpen size={14} className="text-[#DAA520] animate-pulse" />
              <span className="text-xs font-semibold text-slate-355 font-[Syne]">Matches</span>
            </div>
            <div className="flex items-center gap-2">
              <span className="badge badge-cyan text-[10px] font-semibold">{searchResults.length} results</span>
            </div>
          </div>
          {searchError && (
            <div className="text-[10px] text-slate-400 font-mono">
              {searchError}
            </div>
          )}
        </div>

        <div className="flex-1 overflow-y-auto p-3 space-y-2.5 bg-white/[0.02]">
          {searchResults.length === 0 && (
            <div className="flex flex-col items-center justify-center h-48 text-center p-4">
              <Search size={20} className="text-slate-750 mb-2" />
              <div className="text-xs text-slate-500 font-mono">No matching results loaded.</div>
              <div className="text-[10px] text-slate-600 font-mono mt-1">Enter a query to search.</div>
            </div>
          )}
          <AnimatePresence>
            {searchResults.map((result, i) => {
              const color = typeNodeColors[result.type] ?? '#818cf8';
              const isExpanded = expandedResultIdx === i;
              
              const relevanceLabel = result.score >= 0.70 ? 'High' : result.score >= 0.40 ? 'Medium' : 'Relevant';
              const relevanceBadgeClass = result.score >= 0.70 ? 'badge-yellow' : result.score >= 0.40 ? 'badge-cyan' : 'badge-slate';
              const lineRange = result.lineStart && result.lineEnd && result.lineStart !== result.lineEnd
                ? `L${result.lineStart}-${result.lineEnd}`
                : (result.lineNumber ?? result.lineStart ? `L${result.lineNumber ?? result.lineStart}` : 'File');

              return (
                <motion.div
                  key={result.id || i}
                  initial={{ opacity: 0, x: 12 }}
                  animate={{ opacity: 1, x: 0 }}
                  transition={{ delay: i * 0.05 }}
                  className="glass rounded-xl p-3.5 border border-white/12 hover:border-[#FF6B1A]/40 transition-all group bg-white/[0.01] space-y-2.5"
                >
                  {/* Symbol & Type Header */}
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2 min-w-0">
                      <div className="w-2 h-2 rounded-full flex-shrink-0" style={{ background: color }} />
                      <span className="text-xs font-mono font-bold text-slate-200 group-hover:text-[#FFB347] transition-colors truncate">
                        {result.name || result.filePath.split('/').pop()}
                      </span>
                    </div>
                    <div className="flex items-center gap-1.5 flex-shrink-0">
                      <span className="px-1.5 py-0.5 rounded text-[9px] font-mono uppercase tracking-wider bg-white/5 text-slate-400 border border-white/10 font-semibold">
                        {result.type}
                      </span>
                      <span className={`badge ${relevanceBadgeClass} text-[9px] font-semibold`}>
                        {relevanceLabel}
                      </span>
                    </div>
                  </div>

                  {/* File & Line Location */}
                  <div className="flex items-center justify-between text-[10px] font-mono text-slate-400 bg-black/40 px-2 py-1 rounded border border-white/5">
                    <span className="truncate max-w-[200px] text-slate-300" title={result.filePath}>
                      {result.filePath}
                    </span>
                    <span className="text-[#FFB347] font-bold flex-shrink-0 ml-1">
                      {lineRange}
                    </span>
                  </div>

                  {/* Why this matched (Evidence-based explanation) */}
                  <div className="text-[11px] leading-relaxed text-slate-300 bg-white/[0.02] p-2 rounded-lg border border-white/5">
                    <span className="text-[9px] uppercase tracking-wider text-[#FF6B1A] font-bold font-mono block mb-0.5">
                      Why this matched:
                    </span>
                    <p className="text-slate-300 font-normal">
                      {result.reason}
                    </p>
                  </div>

                  {/* Code Snippet Preview (Expandable) */}
                  {result.snippet && (
                    <div className="pt-1">
                      <button
                        type="button"
                        onClick={() => setExpandedResultIdx(isExpanded ? null : i)}
                        className="text-[9px] text-slate-400 hover:text-[#FFB347] font-mono flex items-center justify-between w-full uppercase tracking-wider font-semibold py-0.5 transition-colors"
                      >
                        <span>{isExpanded ? 'Hide Code Snippet' : 'View Code Snippet'}</span>
                        <span>{isExpanded ? '▲' : '▼'}</span>
                      </button>
                      {isExpanded && (
                        <motion.pre
                          initial={{ opacity: 0, height: 0 }}
                          animate={{ opacity: 1, height: 'auto' }}
                          className="mt-1.5 p-2 rounded-lg bg-black/70 border border-white/10 text-[10px] font-mono text-slate-300 overflow-x-auto leading-tight max-h-40"
                        >
                          {result.snippet}
                        </motion.pre>
                      )}
                    </div>
                  )}
                </motion.div>
              );
            })}
          </AnimatePresence>
        </div>
      </motion.div>
      </>)}
    </div>
  );
};

export default SemanticSearch;

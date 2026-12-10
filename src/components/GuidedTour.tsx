import React, { useCallback, useEffect, useLayoutEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { motion } from 'framer-motion';
import { ArrowLeft, ArrowRight, Sparkles, X } from 'lucide-react';

export interface TourStep {
  /** Value of the element's data-tour attribute. Omit for a centered step. */
  target?: string;
  title: string;
  body: string;
}

const APP_TOUR_STEPS: TourStep[] = [
  {
    title: 'Welcome to RepoMind',
    body: "Let's take a quick look around. In about a minute you'll know where everything lives. You can skip at any time and replay the tour from your avatar menu.",
  },
  {
    target: 'nav-dashboard',
    title: 'Start on the Dashboard',
    body: 'Paste a public GitHub URL here and click Analyze. RepoMind clones it, parses every file and builds a knowledge graph. Everything you analyze also shows up on your profile.',
  },
  {
    target: 'repo-presence',
    title: 'Your active repository',
    body: "Once you analyze a repository it appears here, with its size and recent activity. Every tool in the sidebar works on this repository, so they stay empty until you add your first one.",
  },
  {
    target: 'nav-graph',
    title: 'System Explorer',
    body: 'See the architecture as an interactive map of subsystems, files and dependencies. Click any node to inspect it.',
  },
  {
    target: 'nav-commits',
    title: 'Commit History',
    body: 'Browse recent commits and see which parts of the codebase change most often.',
  },
  {
    target: 'nav-search',
    title: 'Semantic Search',
    body: 'Ask in plain English, like "where is authentication handled?", and jump straight to the matching functions and files.',
  },
  {
    target: 'nav-impact',
    title: 'Impact Analysis',
    body: 'Pick a file or function to see everything that depends on it before you change it.',
  },
  {
    target: 'nav-onboard',
    title: 'AI Onboarding',
    body: 'Get a guided walkthrough of an unfamiliar codebase, grounded in the actual code.',
  },
  {
    target: 'command-palette',
    title: 'Jump anywhere with ⌘K',
    body: 'Press ⌘K (Ctrl+K on Windows) to open the command palette and move between pages and files quickly.',
  },
  {
    target: 'account-menu',
    title: 'Your profile',
    body: 'Open your profile to add an avatar and bio and see your repositories and activity. You can replay this tour from here too.',
  },
];

interface Rect { top: number; left: number; width: number; height: number }

const PAD = 6;
const CARD_W = 320;
const GAP = 14;

/** First visible element with the given data-tour value (the mobile sidebar duplicates some). */
const findTarget = (name: string): HTMLElement | null => {
  const els = document.querySelectorAll<HTMLElement>(`[data-tour="${name}"]`);
  for (const el of els) {
    const r = el.getBoundingClientRect();
    if (r.width > 0 && r.height > 0) return el;
  }
  return null;
};

const cardPosition = (rect: Rect | null, cardH: number): React.CSSProperties => {
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const width = Math.min(CARD_W, vw - 32);
  if (!rect) return { width, left: (vw - width) / 2, top: Math.max(16, (vh - cardH) / 2) };

  const clampTop = (t: number) => Math.min(Math.max(16, t), vh - cardH - 16);
  const clampLeft = (l: number) => Math.min(Math.max(16, l), vw - width - 16);

  // Room on the right (sidebar items): place beside the target.
  if (rect.left + rect.width + GAP + width + 16 <= vw && rect.left < vw / 2) {
    return { width, left: rect.left + rect.width + GAP, top: clampTop(rect.top + rect.height / 2 - cardH / 2) };
  }
  // Otherwise (header items): place below, right-aligned with the target.
  const below = rect.top + rect.height + GAP;
  if (below + cardH + 16 <= vh) {
    return { width, left: clampLeft(rect.left + rect.width - width), top: below };
  }
  return { width, left: clampLeft(rect.left + rect.width - width), top: clampTop(rect.top - GAP - cardH) };
};

interface GuidedTourProps {
  open: boolean;
  steps?: TourStep[];
  /** Called when the tour ends; `finished` is false when the user skipped. */
  onClose: (finished: boolean) => void;
}

const GuidedTour: React.FC<GuidedTourProps> = ({ open, steps = APP_TOUR_STEPS, onClose }) => {
  const [index, setIndex] = useState(0);
  const [rect, setRect] = useState<Rect | null>(null);
  const [cardH, setCardH] = useState(200);

  // Steps whose target is not on screen (e.g. sidebar hidden on phones) fall back to a centered card.
  const step = steps[index];
  const isLast = index === steps.length - 1;

  const measure = useCallback(() => {
    const el = step?.target ? findTarget(step.target) : null;
    if (!el) { setRect(null); return; }
    const r = el.getBoundingClientRect();
    setRect({ top: r.top - PAD, left: r.left - PAD, width: r.width + PAD * 2, height: r.height + PAD * 2 });
  }, [step]);

  useLayoutEffect(() => {
    if (!open) return;
    const raf = window.requestAnimationFrame(measure);
    // Re-measure after layout animations (sidebar width, page transitions) settle.
    const t = window.setTimeout(measure, 350);
    window.addEventListener('resize', measure);
    window.addEventListener('scroll', measure, true);
    return () => {
      window.cancelAnimationFrame(raf);
      window.clearTimeout(t);
      window.removeEventListener('resize', measure);
      window.removeEventListener('scroll', measure, true);
    };
  }, [open, measure]);

  const finish = useCallback((done: boolean) => {
    setIndex(0);
    onClose(done);
  }, [onClose]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') finish(false);
      else if (e.key === 'ArrowRight' || e.key === 'Enter') {
        e.preventDefault();
        if (isLast) finish(true); else setIndex(i => i + 1);
      } else if (e.key === 'ArrowLeft') setIndex(i => Math.max(0, i - 1));
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, isLast, finish]);

  if (!open || !step) return null;

  return createPortal(
    <div className="fixed inset-0 z-[100]" role="dialog" aria-modal="true" aria-labelledby="tour-title" data-testid="guided-tour">
      {/* Dim layer with a spotlight cut out around the target */}
      {rect ? (
        <motion.div
          className="absolute rounded-xl pointer-events-none"
          initial={false}
          animate={{ top: rect.top, left: rect.left, width: rect.width, height: rect.height }}
          transition={{ type: 'spring', stiffness: 260, damping: 30 }}
          style={{ boxShadow: '0 0 0 9999px rgba(2,3,8,0.72), 0 0 0 2px rgba(91,140,255,0.9), 0 0 30px 4px rgba(91,140,255,0.35)' }}
        />
      ) : (
        <div className="absolute inset-0" style={{ background: 'rgba(2,3,8,0.72)' }} />
      )}
      {/* Blocks clicks on the app while the tour is open */}
      <div className="absolute inset-0" onClick={e => e.stopPropagation()} />

        <motion.div
          key={index}
          ref={(el: HTMLDivElement | null) => { if (el) setCardH(el.offsetHeight); }}
          initial={{ opacity: 0, y: 6 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.18 }}
          className="absolute rounded-2xl border border-white/12 p-5 shadow-2xl"
          style={{ ...cardPosition(rect, cardH), background: 'rgba(10,12,22,0.97)', backdropFilter: 'blur(16px)' }}
        >
          <div className="flex items-start justify-between gap-3 mb-2">
            <h2 id="tour-title" className="flex items-center gap-2 text-[15px] font-semibold text-white">
              {!step.target && <Sparkles size={15} style={{ color: '#7DA3FF' }} />}
              {step.title}
            </h2>
            <button onClick={() => finish(false)} aria-label="Close tour" className="text-white/40 hover:text-white/80 -mr-1 -mt-0.5">
              <X size={15} />
            </button>
          </div>
          <p className="text-[13px] leading-relaxed text-white/70">{step.body}</p>

          <div className="flex items-center gap-1 mt-4">
            {steps.map((_, i) => (
              <span
                key={i}
                className="h-1 rounded-full transition-all"
                style={{ width: i === index ? 16 : 6, background: i <= index ? '#5B8CFF' : 'rgba(255,255,255,0.15)' }}
              />
            ))}
          </div>

          <div className="flex items-center justify-between mt-4">
            <button onClick={() => finish(false)} className="text-xs text-white/50 hover:text-white/80">
              {isLast ? '' : 'Skip tour'}
            </button>
            <div className="flex items-center gap-2">
              {index > 0 && (
                <button
                  onClick={() => setIndex(i => i - 1)}
                  className="flex items-center gap-1 px-3 py-1.5 rounded-lg text-xs border border-white/15 text-white/80 hover:bg-white/[0.06]"
                >
                  <ArrowLeft size={12} /> Back
                </button>
              )}
              <button
                onClick={() => (isLast ? finish(true) : setIndex(i => i + 1))}
                className="flex items-center gap-1 px-3.5 py-1.5 rounded-lg text-xs font-medium hover:brightness-110"
                style={{ background: '#5B8CFF', color: '#04050A' }}
                data-testid="tour-next"
              >
                {index === 0 ? "Let's go" : isLast ? 'Finish' : 'Next'} {!isLast && <ArrowRight size={12} />}
              </button>
            </div>
          </div>
        </motion.div>
    </div>,
    document.body,
  );
};

export default GuidedTour;

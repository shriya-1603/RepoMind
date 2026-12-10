import { useState, useEffect, useCallback, useRef } from 'react';
import { getGraphReal } from '../services/repoApi';
import type { RealGraphNode, RealGraphEdge } from '../services/repoApi';

export interface RealGraphDataState {
  nodes: RealGraphNode[];
  edges: RealGraphEdge[];
  source: 'neo4j' | null;
  loading: boolean;
  error: string | null;
}

const EMPTY: RealGraphDataState = { nodes: [], edges: [], source: null, loading: false, error: null };

const errorMessage = (err: unknown) =>
  err instanceof Error ? err.message : (err as { message?: string })?.message ?? 'Graph fetch failed';

/**
 * Fetch the analysed repository's graph from /graph-real/{analysisId}.
 * With no analysisId there is nothing to show, so the state stays empty.
 * Results are memoised per analysisId so tab switches don't refetch.
 */
export const useRealGraphData = (analysisId?: string | null) => {
  const id = analysisId || '';
  const [state, setState] = useState<RealGraphDataState>(() => (id ? { ...EMPTY, loading: true } : EMPTY));
  const cache = useRef<Map<string, RealGraphDataState>>(new Map());

  const load = useCallback(async (isCancelled: () => boolean = () => false) => {
    if (!id) { setState(EMPTY); return; }
    const cached = cache.current.get(id);
    if (cached) { setState(cached); return; }
    setState({ ...EMPTY, loading: true });
    try {
      const response = await getGraphReal(id);
      const next: RealGraphDataState = {
        nodes: response.nodes, edges: response.edges, source: 'neo4j', loading: false, error: null,
      };
      cache.current.set(id, next);
      if (!isCancelled()) setState(next);
    } catch (err: unknown) {
      if (!isCancelled()) setState({ ...EMPTY, error: errorMessage(err) });
    }
  }, [id]);

  useEffect(() => {
    let cancelled = false;
    load(() => cancelled);
    return () => { cancelled = true; };
  }, [load]);

  return { ...state, refetch: () => load() };
};

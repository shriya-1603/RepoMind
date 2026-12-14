import { apiFetch } from './api';

export interface AnalyzeRepoRequest {
  repo_url: string;
}

export interface AnalysisStatus {
  id: string;
  status: 'queued' | 'processing' | 'complete';
  progress: number;
  message: string;
}

export interface RepoSummary {
  repo_name: string;
  files: number;
  functions: number;
  classes: number;
  dependencies: number;
  risk_score: number;
}

export interface GraphNode {
  id: string;
  path: string;
  name: string;
  type: string;
  linesOfCode: number;
  exports: string[];
  importCount: number;
  exportCount: number;
  complexity: number;
  lastModified: string;
  description: string;
  sourcePreview: string;
  blastRadius: string[];
}

export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  importType: 'default' | 'named' | 'namespace' | 're-export';
  symbols: string[];
}

export interface GraphResponse {
  nodes: GraphNode[];
  edges: GraphEdge[];
}

// ── Real graph types (returned by /graph-real) ─────────────────────────────

export type RealNodeType =
  | 'repository'
  | 'file'
  | 'function'
  | 'class'
  | 'import'
  // fallback for mock data node types
  | 'component'
  | 'hook'
  | 'util'
  | 'type'
  | 'context'
  | 'api'
  | 'page'
  | 'config';

export interface RealNodeMetadata {
  analysis_id?: string;
  repo_name?: string;
  path?: string;
  rel_path?: string;
  file_path?: string;
  line_number?: number;
  params?: string[];
  decorators?: string[];
  bases?: string[];
  methods?: string[];
  module?: string;
  import_type?: string;
  names?: string[];
  functions_count?: number;
  classes_count?: number;
  imports_count?: number;
  exports_count?: number;
  complexity?: number;
  description?: string;
  exports?: string[];
  blastRadius?: string[];
  lastModified?: string;
  linesOfCode?: number;
  [key: string]: unknown;
}

export interface RealGraphNode {
  id: string;
  type: RealNodeType;
  label: string;
  metadata: RealNodeMetadata;
}

export interface RealGraphEdge {
  id: string;
  source: string;
  target: string;
  type: string;
  properties?: Record<string, any>;
}

export interface RealGraphResponse {
  source: 'neo4j' | 'mock';
  nodes: RealGraphNode[];
  edges: RealGraphEdge[];
}



export interface SemanticHit {
  file: string;
  path: string;
  relevance: number;
  snippet: string;
  type: string;
  explanation: string;
}

export interface LegacySemanticSearchResponse {
  query: string;
  answer: string;
  confidence: number;
  sources: string[];
  results: SemanticHit[];
}

export interface SemanticSearchResult {
  id?: string;
  type: 'function' | 'class' | 'file' | 'import' | string;
  name: string;
  filePath: string;
  lineNumber: number | null;
  lineStart?: number | null;
  lineEnd?: number | null;
  score: number;
  snippet?: string | null;
  reason: string;
  metadata?: Record<string, unknown>;
}

export interface SemanticSearchResponse {
  source: 'neo4j';
  query: string;
  analysis_id?: string;
  synthesis?: string;
  results: SemanticSearchResult[];
  latency_ms?: number;
  indexed?: number;
  route?: string;
  error?: string | null;
}









// ── Repository Architect types (returned by /repository-summary-real) ──────

export interface ArchitectureModule {
  name: string;
  path: string;
  fileCount: number;
  functionCount: number;
  classCount: number;
  importCount: number;
  description: string;
}

export interface Hotspot {
  name: string;
  type: 'file' | 'function' | 'class';
  path: string;
  dependencyCount: number;
  complexity: number;
  criticality: number;
}

export interface OnboardingPath {
  step: number;
  title: string;
  description: string;
  keyFiles: string[];
  rationale: string;
}

export interface RiskArea {
  type: 'excessive_dependencies' | 'inheritance_chain' | 'coupling' | 'circular_dependency';
  severity: 'low' | 'medium' | 'high' | 'critical';
  nodes: string[];
  description: string;
  recommendation: string;
}

// ── Repository Intelligence v2 Types ────────────────────────────────────────

/** A single insight with an optional confidence score and supporting evidence.
 *  Evidence is shown via a 'Why?' toggle — not always visible.
 *  Confidence is ONLY set for projectPurpose and domain. */
export interface IntelligenceItem {
  title: string;
  description: string;
  confidence?: number;   // 0–100; only set on purpose + domain
  evidence: string[];    // concrete signals; shown via 'Why?' collapsible
}

/** One step in the reconstructed execution flow. */
export interface FlowStep {
  step: string;
  evidence: string[];
}

/** One step in the 'Start Here' reading guide. */
export interface OnboardingStep {
  order: number;
  file: string;
  path: string;
  reason: string;
  callChain?: string[];  // e.g. ['get_camera()', 'preprocess()', 'detect_faces()']
}

/** A high fan-in file with impact metrics from the graph. */
export interface CriticalFile {
  name: string;
  path: string;
  fanIn: number;
  affectedFunctions: number;
  affectedModules: number;
  executionPct?: number;  // % of execution paths through this file
  reason?: string;
}

/** A conceptual architectural layer. */
export interface RepositoryLayer {
  name: string;
  description: string;
  components: string[];
}

/** Weighted domain classification. */
export interface DomainDetectionV2 {
  domain: string;
  confidence: number;          // 0–100
  language: 'definite' | 'tentative' | 'uncertain';
  evidence: string[];
}

/** The complete v2 evidence-driven technical briefing. */
export interface RepositoryIntelligence {
  projectPurpose: IntelligenceItem;       // carries confidence
  executionFlow: FlowStep[];
  workflowConfidence: number;             // 0–100
  workflowReconstructed: boolean;
  startHere: OnboardingStep[];
  estimatedOnboardingMinutes: number;
  estimatedUnderstandingPct?: number;
  repositoryLayers: RepositoryLayer[];
  architecture: IntelligenceItem[];       // no per-item confidence
  criticalFiles: CriticalFile[];
  integrations: IntelligenceItem[];       // no per-item confidence
  complexity: IntelligenceItem;           // no confidence
  domain: DomainDetectionV2;              // carries confidence
  observations: IntelligenceItem[];       // no per-item confidence
  closingSentence: string;
  healthScore?: number;
  healthBreakdown?: { label: string; penalty: number; color: string }[];
}

export interface AnalysisCoverage {
  totalFilesFound?: number;
  sourceFilesFound: number;
  filesAnalyzed: number;
  sourceFilesAnalyzed?: number;
  testFilesAnalyzed?: number;
  docsFilesAnalyzed?: number;
  failedFiles?: number;
  unsupportedCodeFiles?: Record<string, number>;
  excludedTestsAndDocs: number;
  skippedOverLimit: number;
  fileLimit: number;
  includeTestsAndDocs: boolean;
}

export interface RepositorySummaryRealData {
  source: 'neo4j' | 'mock';
  totalFiles: number;
  totalClasses: number;
  totalFunctions: number;
  totalImports: number;
  majorModules: ArchitectureModule[];
  highlyCoupled: string[];
  mostDependedOnFiles: Hotspot[];
  mostDependedOnFunctions: Hotspot[];
  mostDependedOnClasses: Hotspot[];
  onboardingPath: OnboardingPath[];
  riskAreas: RiskArea[];
  overallRiskScore: number;
  aiSummary: string;
  // v2 Repository Intelligence
  repositoryIntelligence?: RepositoryIntelligence;
  /** Share of the repository's source files the analysis covered (absent for older analyses). */
  coverage?: AnalysisCoverage | null;
  changeHotspots?: { path: string; commits: number; linesChanged: number; linesOfCode: number }[];
  changeWindowCommits?: number;
}



export interface AnalysisMetrics {
  cloneTimeMs: number;
  parseTimeMs: number;
  graphStoreTimeMs: number;
  gitActivityTimeMs: number;
  totalAnalysisTimeMs: number;
  filesScanned: number;
  filesParsed: number;
  filesSkipped: number;
}

export interface AnalyzeRepoResponse {
  id: string;
  status: string;
  message: string;
  metrics?: AnalysisMetrics;
}

export const analyzeRepo = async (repoUrl: string) => {
  return apiFetch<AnalyzeRepoResponse>('/analyze-repo', {
    method: 'POST',
    body: JSON.stringify({ repo_url: repoUrl }),
  });
};

export const getAnalysisStatus = async (analysisId: string) => {
  return apiFetch<AnalysisStatus>(`/analysis-status/${analysisId}`);
};



// The sidebar, dashboard and explorer all ask for the same graph, which can be
// tens of MB on large repositories. Share one request per analysis, and keep
// the last few results so switching pages does not download it again.
const GRAPH_CACHE_LIMIT = 3;
const graphRequests = new Map<string, Promise<RealGraphResponse>>();

export const getGraphReal = (analysisId: string): Promise<RealGraphResponse> => {
  const cached = graphRequests.get(analysisId);
  if (cached) {
    // Refresh recency
    graphRequests.delete(analysisId);
    graphRequests.set(analysisId, cached);
    return cached;
  }
  const request = apiFetch<RealGraphResponse>(`/graph-real/${analysisId}`).catch(err => {
    graphRequests.delete(analysisId); // let a later call retry
    throw err;
  });
  graphRequests.set(analysisId, request);
  while (graphRequests.size > GRAPH_CACHE_LIMIT) {
    const oldest = graphRequests.keys().next().value as string;
    graphRequests.delete(oldest);
  }
  return request;
};

/** Forget a cached graph, e.g. after re-analyzing. */
export const invalidateGraphReal = (analysisId?: string) => {
  if (analysisId) graphRequests.delete(analysisId);
  else graphRequests.clear();
};






export const getSemanticSearchReal = async (analysisId: string, query: string) => {
  return apiFetch<SemanticSearchResponse>(`/semantic-search-real/${analysisId}?query=${encodeURIComponent(query)}`);
};

export const getRepositorySummaryReal = async (analysisId: string) => {
  return apiFetch<RepositorySummaryRealData>(`/repository-summary-real/${analysisId}`);
};

export interface RepositoryMetadata {
  repo_id: string;
  owner: string;
  name: string;
  full_name: string;
  branch: string;
  local_path: string;
  imported_at: string;
  primary_language: string;
  file_count: number;
  total_lines: number;
}




// ── Repository Activity types (returned by /repository-activity) ────────────

export interface FileTouched {
  path: string;
  commitCount: number;
  lastTouched: string;
  ownershipScore: number; // 0–1: this contributor's commits / total commits on file
}

export interface Contributor {
  name: string;
  email: string;
  commitCount: number;
  lastActiveDate: string;
  filesTouched: FileTouched[];
  primaryAreas: string[];
}

export interface RecentCommit {
  sha: string;
  message: string;
  authorName: string;
  authorEmail: string;
  date: string;
  filesChanged: string[];
}

export interface RepositoryOverview {
  defaultBranch: string;
  lastCommitDate: string;
  totalCommits: number;
  activeContributors: number;
}

export interface RepositoryActivityData {
  source: 'git' | 'unavailable';
  overview: RepositoryOverview | null;
  recentCommits: RecentCommit[];
  contributors: Contributor[];
}

export const getRepositoryActivity = async (analysisId: string) => {
  return apiFetch<RepositoryActivityData>(`/repository-activity/${analysisId}`);
};

export interface ChangedFileInfo {
  path: string;
  change_type: 'added' | 'modified' | 'deleted' | 'renamed' | 'copied';
  insertions: number;
  deletions: number;
  exists?: boolean;          // still present in the analysed snapshot
}

export interface CommitHistoryItem {
  hash: string;
  short_hash: string;
  message: string;
  author_name: string;
  author_email: string;
  timestamp: string;
  insertions: number;
  deletions: number;
  changed_files: ChangedFileInfo[];
  is_merge?: boolean;
  stats_recorded?: boolean;  // per-file changes are stored for the newest commits only
}

export interface CommitHistoryResponse {
  commits: CommitHistoryItem[];
  total: number;
  has_more?: boolean;
}

export const getCommitHistory = async (
  analysisId: string,
  params: {
    q?: string;
    author?: string;
    hash?: string;
    limit?: number;
    offset?: number;
  }
) => {
  const queryParts = [];
  if (params.q) queryParts.push(`q=${encodeURIComponent(params.q)}`);
  if (params.author) queryParts.push(`author=${encodeURIComponent(params.author)}`);
  if (params.hash) queryParts.push(`hash=${encodeURIComponent(params.hash)}`);
  if (params.limit !== undefined) queryParts.push(`limit=${params.limit}`);
  if (params.offset !== undefined) queryParts.push(`offset=${params.offset}`);
  
  const queryStr = queryParts.length > 0 ? `?${queryParts.join('&')}` : '';
  return apiFetch<CommitHistoryResponse>(`/repositories/${analysisId}/commits${queryStr}`);
};

// ── Impact analysis ────────────────────────────────────────────────────────

export type ImpactNodeType = 'function' | 'class' | 'file';

export interface ImpactNode {
  id: string;
  type: ImpactNodeType;
  label: string;          // Class.method, function name, or file path
  name: string;
  filePath: string;
  line?: number | null;
  category: 'source' | 'test' | 'docs' | string;
  language?: string;
}

export interface ImpactCaller extends ImpactNode {
  hop: number;            // 1 = calls the target directly
  via?: string | null;    // id of the node it calls
  confidence?: 'HIGH' | 'MEDIUM' | 'LOW' | string;
}

export interface ImpactDependentFile {
  path: string;
  hop: number;
  reason: 'calls' | 'imports';
  category: string;
}

export interface ImpactResult {
  source: 'neo4j';
  targetNode: ImpactNode & { alternatives?: ImpactNode[] };
  callers: ImpactCaller[];
  subclasses: ImpactCaller[];
  dependentFiles: ImpactDependentFile[];
  counts: {
    directCallers: number;
    indirectCallers: number;
    subclasses: number;
    dependentFiles: number;
    dependentSourceFiles: number;
    testFiles: number;
  };
  maxHops: number;
  isLowerBound: boolean;
  language: string;
}

export const getImpact = (analysisId: string, target: string) =>
  apiFetch<ImpactResult>(`/impact-analysis-real/${analysisId}?target=${encodeURIComponent(target)}`);

export const searchImpactTargets = (analysisId: string, q: string) =>
  apiFetch<{ results: ImpactNode[] }>(`/impact-targets/${analysisId}?limit=12&q=${encodeURIComponent(q)}`);

// ── Onboarding chat ("Ask RepoMind") ───────────────────────────────────────

export interface OnboardingChatSource { file: string; line?: number | null; name?: string }

export interface OnboardingChatResponse {
  configured: boolean;
  message?: string;               // set when configured is false
  answer?: string;
  sources?: OnboardingChatSource[];
  unverifiedPaths?: string[];
  model?: string;
  refused?: boolean;
}

export const askOnboardingChat = (
  analysisId: string,
  question: string,
  repoName: string,
  history: { role: 'user' | 'assistant'; content: string }[],
) =>
  apiFetch<OnboardingChatResponse>(`/onboarding-chat/${analysisId}`, {
    method: 'POST',
    body: JSON.stringify({ question, repoName, history }),
  });

/** Delete an analysis you ran: graph, embeddings, cached source and activity. */
export const deleteAnalysis = (analysisId: string) =>
  apiFetch<{ deleted: boolean; nodes_deleted: number; snapshot_deleted?: boolean }>(
    `/analyses/${encodeURIComponent(analysisId)}`, { method: 'DELETE' });

export interface SemanticIndexStatus { state: 'building' | 'ready' | 'none' | string; done?: number; total?: number; units?: number }

export const getSemanticIndexStatus = (analysisId: string) =>
  apiFetch<SemanticIndexStatus>(`/semantic-index/${analysisId}`);

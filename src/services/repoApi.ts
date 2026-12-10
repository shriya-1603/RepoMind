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

export interface ImpactScenario {
  id: string;
  title: string;
  summary: string;
  affectedFiles: string[];
  outcome: string;
}

export interface ImpactAnalysis {
  id: string;
  targetFile: string;
  riskLevel: 'low' | 'medium' | 'high' | 'critical';
  directDependents: string[];
  transitiveDependents: string[];
  impactScore: number;
  recommendations: string[];
  scenarios: ImpactScenario[];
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
  source: 'neo4j' | 'mock';
  query: string;
  analysis_id?: string;
  intent?: string;
  synthesis?: string;
  results: SemanticSearchResult[];
  latency_ms?: number;
  error?: string | null;
}

export interface ImpactDependencyNode {
  id: string;
  type: 'file' | 'function' | 'class' | 'import' | 'repository';
  label: string;
  metadata: Record<string, unknown>;
}

export interface ImpactDependencyCounts {
  upstream: number;
  downstream: number;
  total: number;
}

export interface ImpactAnalysisRealData {
  source: 'neo4j' | 'mock';
  targetNode: ImpactDependencyNode;
  upstreamDependencies: ImpactDependencyNode[];
  downstreamDependencies: ImpactDependencyNode[];
  affectedFiles: string[];
  affectedFunctions: string[];
  affectedClasses: string[];
  dependencyCounts: ImpactDependencyCounts;
  riskScore: number;
  explanation: string;
}

export interface ChangeSimulationResponse {
  source: 'neo4j' | 'mock';
  target: string;
  directFiles: string[];
  directFunctions: string[];
  indirectFunctions: string[];
  affectedClasses: string[];
  blastRadius: number;
  riskScore: number;
  explanation: string;
}

export interface BlastRadiusDetail {
  direct: number;
  indirect: number;
  total: number;
}

export interface ChangeSimulationRealResponse {
  source: 'neo4j' | 'mock';
  target: {
    id: string;
    type: string;
    label: string;
    metadata: Record<string, unknown>;
  };
  directlyAffectedFiles: string[];
  directlyAffectedFunctions: string[];
  indirectlyAffectedFunctions: string[];
  affectedClasses: string[];
  blastRadius: BlastRadiusDetail;
  riskScore: number;
  explanation: string;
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


export const getImpactAnalysisReal = async (analysisId: string, target: string) => {
  return apiFetch<ImpactAnalysisRealData>(
    `/impact-analysis-real/${analysisId}?target=${encodeURIComponent(target)}`
  );
};


export const runChangeSimulationReal = async (analysisId: string, target: string) => {
  return apiFetch<ChangeSimulationRealResponse>(`/change-simulation-real/${analysisId}`, {
    method: 'POST',
    body: JSON.stringify({ target }),
  });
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
  change_type: 'added' | 'modified' | 'deleted' | 'renamed';
  insertions: number;
  deletions: number;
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
}

export interface CommitHistoryResponse {
  commits: CommitHistoryItem[];
  total: number;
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


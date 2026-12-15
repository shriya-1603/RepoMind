# RepoMind — Repository Intelligence Platform

**Understanding a large, unfamiliar codebase is one of the biggest challenges for software engineers. Paste a GitHub URL and RepoMind turns the repository into an interactive dependency graph, an architecture overview, impact analysis ("what breaks if I change this?"), code search and a commit history — every number computed from the code and the git history, and measured against independent ground truth (see [Measured accuracy](#-measured-accuracy)).**

RepoMind parses source code with tree-sitter (Python, JavaScript/TypeScript, Java, plus Go, Rust, C#, Ruby, PHP, Kotlin and C/C++), resolves imports and calls into a Neo4j graph, and runs a dependency-sorted pipeline of generators that turn graph facts into the dashboard. Code search adds a small embedding model that runs locally (no API calls), and the onboarding chat uses Claude to answer questions from code that RepoMind retrieves, citing the files it used.

### 🚀 Recent highlights

* **Code Search: 78% → 98% top-3** on 60 held-out questions that were frozen before any tuning (keyword-only baseline vs. the hybrid keyword + local-embedding search with a query router).
* **"What calls X?" questions: 54% → 96% top-3**, by answering them straight from the call graph instead of from text matching.
* **System Explorer fixes** — a whole-repository folder map, exact file → symbol links (no more name-based guessing), "+N more" instead of hard caps, tests and config hidden by default, and the current view kept in the URL so Back/Forward and shared links work.
* **Sign up / log in** — email + password accounts; each account keeps its analysed repositories and active repo across devices.

---

## 🖥️ Screen Previews

<table width="100%">
  <tr>
    <td width="50%" align="center">
      <b>Landing Page</b><br/>
      <video src=https://github.com/user-attachments/assets/fac2ff5e-d077-49ae-9ff2-220ebb1b3390
alt="Landing Page Preview" width="100%"/>
    </td>
    <td width="50%" align="center">
      <b>Interactive Dashboard</b><br/>
      <video src=https://github.com/user-attachments/assets/e729f92d-aada-4642-96fe-57882dc1f32f
 alt="Dashboard Preview" width="100%"/>
    </td>
  </tr>
  <tr>
    <td width="100%" align="center" colspan="2">
      <b>System Explorer (Interactive Code Call & Import Graph)</b><br/>
      <video src=https://github.com/user-attachments/assets/b5d1fdfd-9f36-4fbc-9427-d435b313a327
 alt="System Explorer Preview" width="100%"/>
    </td>
  </tr>
</table>

---

## ✨ Features

* **System Explorer** — a zoomable map of the whole repository: folders → files → classes and functions, with real import and call links between them. Folders are laid out from the code that uses them to the code they share, tests and tool config can be shown or hidden, and the view you are on is saved in the URL.
* **Impact Analysis** — pick a function, class or file and see its direct and indirect callers (up to 3 hops), importers, subclasses, the source files to review and the tests to run.
* **Code Search** — describe what you are looking for ("how is the session cookie signed?") and get the matching functions and files. Keyword ranking (BM25 over identifier words, paths, doc comments and code) is fused with local code embeddings (Qwen3-Embedding, on your machine), and "what calls X?" questions are answered from the call graph.
* **Dashboard** — project purpose and domain (from the README and manifests), entry point and call path, reading order, most depended-on files, change hotspots, import cycles and a health score whose every deduction is listed.
* **Commit History** — every commit in `git log` order with per-file changes for recent commits (merges diffed against their first parent), contributors, and links to the diff and to Impact Analysis.
* **Onboarding** — a guided "start here" path, plus **Ask RepoMind**: questions answered by Claude from the retrieved code, with file citations (needs an Anthropic API key).
* **Accounts** — sign up / log in with email and password (bcrypt-hashed, JWT sessions); each account keeps its analysed repositories and its active repository, and a short guided tour runs on first login. The app also works signed out as a guest.

---

## 📏 Measured accuracy

Measured on pallets/flask (Python), expressjs/express (JavaScript), pmndrs/zustand (TypeScript) and google/gson (Java) against independent ground truth. Scripts and method: [`benchmarks/`](benchmarks/README.md).

| Feature | What is measured | Result |
| :--- | :--- | :--- |
| Import graph | Python file→file import links vs. Python's `ast` (flask, requests, click) | **100% precision, 100% recall** (flask was 89.7% / 98.3% before the Python 3 import fixes) |
| Impact Analysis | Direct callers of 37 functions vs. a tree-sitter call graph | **94% recall, 100% precision**; affected files: **100% precision, 88% recall** |
| Code Search | Right file in the top 3, 168 questions in 4 categories (exact symbol, conceptual, "what calls X", cross-file) | **96.4%** (keyword-only: 88.1%); MRR 0.90; "what calls X": **95.8%** (keyword-only: 54.2%) |
| Code Search (held out) | 60 questions on click, javapoet and axios, frozen before any experiment and never used for tuning | **98.3%** (keyword-only: 78.3%) |
| Commit History | All 15,443 commits of the 4 repos vs. `git log` | **100%** exact order, author, date and message; newest 100 per repo: exact files and line counts |

Static analysis has limits: calls made through values whose type is only known at runtime (callbacks, dynamic properties, reflection) are not traced, so Impact Analysis labels its results "at least these callers" for dynamic languages.

How the semantic layer was chosen (vector-only, fusion, reranker, graph expansion, router; two embedding models) is in [benchmarks/results/phase1.md](benchmarks/results/phase1.md).

**Speed** (MacBook, local Neo4j): flask analyses in ~6 s, gson in ~14 s; a 9,415-file TypeScript repository (morluto/rea) in ~99 s (clone 24 s, parse 33 s, graph write 41 s), after which its dashboard loads in under 6 s.

---

## 🏗️ System Architecture Flowchart

The following diagram illustrates the complete runtime request-response lifecycle. It details how the frontend React client communicates with the FastAPI routes, how the service layer resolves facts caching, and how the pipeline engine uses topological sorting to execute single-purpose reasoning generators.

```mermaid
flowchart TD
    %% Styling Classes
    classDef startEnd fill:#d4edda,stroke:#28a745,stroke-width:2px,color:#155724;
    classDef decision fill:#fff3cd,stroke:#ffc107,stroke-width:2px,color:#856404;
    classDef step fill:#e8f4fd,stroke:#2b8a3e,stroke-width:1px,color:#0b7285;
    classDef database fill:#f8f9fa,stroke:#6c757d,stroke-width:2px,color:#343a40;

    subgraph ClientLayer ["1. Frontend React Dashboard"]
        UI[User visits Dashboard page] -->|Request summary metrics| Axios[Axios API Client makes REST call]
    end

    subgraph APIOrchestration ["2. FastAPI API Router"]
        Axios -->|Ingest GET Request| Router[routes.py Endpoint Router]
        Router -->|Delegate orchestration| Service[RepositoryArchitectService Controller]
    end

    subgraph FactsLayer ["3. Facts Compiler & Caching Layer"]
        Service -->|Check cache registry| CacheProxy[CachedFactsProvider Proxy]
        
        CacheProxy -->|Cache Hit| CacheHit{Is analysis cached?}:::decision
        CacheHit -->|Yes| ReadCache[Read compiled facts.json from disk]:::step
        CacheHit -->|No / Cache Miss| BuildFacts[Invoke FactsBuilder Compiler]:::step
        
        BuildFacts -->|DIP Protocol| GraphRepo[GraphRepositoryProtocol Interface]
        GraphRepo -->|Cypher Queries| Neo4jRepo[Neo4jGraphRepository concrete implementation]
        Neo4jRepo -->|Fetch AST nodes| Neo4j[(Neo4j Graph Database)]:::database
        
        Neo4j -->|Return raw nodes & edges| Neo4jRepo
        Neo4jRepo -->|Translate Cypher records| GraphRepo
        GraphRepo -->|Compile facts model| BuildFacts
        BuildFacts -->|Save to disk cache| SaveCache[Write facts.json cache file]:::step
        SaveCache --> ReadCache
    end

    subgraph PipelineLayer ["4. Dependency Intelligence Pipeline"]
        ReadCache --> PipelineEngine[Instantiate RepositoryIntelligencePipeline]
        PipelineEngine -->|Order steps| Resolver[Topological Sort Step Resolver]
        Resolver -->|Execute sequential queue| PipelineRegistry[Generator Sequence Queue]
        
        PipelineRegistry -->|1. Detect Archetype| Dom[DomainGenerator]:::step
        PipelineRegistry -->|2. Detect Frameworks| Tech[TechnologyGenerator]:::step
        PipelineRegistry -->|3. Onboarding Guide| RG[ReadingGuideGenerator]:::step
        PipelineRegistry -->|4. Code Health| Heal[HealthGenerator]:::step
        PipelineRegistry -->|5. Observations| Obs[ObservationsGenerator]:::step
        
        Dom -.->|Update context| Purpose[PurposeGenerator]:::step
    end

    PipelineRegistry -->|Collect all outputs| Collate[Collate context variables]:::step
    Collate -->|Return JSON| Router
    Router -->|200 OK REST JSON Payload| UI

    %% Assign classes
    class UI,Axios step;
    class Router,Service step;
    class CacheProxy,ReadCache,BuildFacts,GraphRepo,Neo4jRepo,SaveCache step;
    class Resolver,PipelineRegistry,Dom,Tech,RG,Heal,Obs,Purpose,Collate step;
    class Neo4j database;
    class CacheHit decision;
```

---

## ⚙️ Topological Sort & Cycle Detection Flowchart

The following flowchart outlines the recursive DFS three-state (`0 = unvisited`, `1 = visiting`, `2 = visited`) topological sort algorithm used by the pipeline engine to dynamically resolve execution orders and prevent circular dependencies:

```mermaid
flowchart TD
    %% Styling Classes
    classDef startEnd fill:#d4edda,stroke:#28a745,stroke-width:2px,color:#155724;
    classDef decision fill:#fff3cd,stroke:#ffc107,stroke-width:2px,color:#856404;
    classDef step fill:#e8f4fd,stroke:#2b8a3e,stroke-width:1px,color:#0b7285;
    classDef error fill:#f8d7da,stroke:#dc3545,stroke-width:2px,color:#721c24;

    Start([1. Begin resolve_order]):::startEnd --> InitStates[Set all generator states to 0 / unvisited]:::step
    InitStates --> CheckLoop{More generators in registry?}:::decision
    
    CheckLoop -->|Yes| SelectGen[Select next generator class]:::step
    SelectGen --> CallVisit[Call visit generator]:::step
    CheckLoop -->|No| End([Return resolved order list]):::startEnd
    
    CallVisit --> GetState{Check state of current generator}:::decision
    GetState -->|State = 2 / visited| ReturnVisit[Return to caller]:::step
    GetState -->|State = 1 / visiting| RaiseCycle[Raise PipelineDependencyError Circular Loop!]:::error
    GetState -->|State = 0 / unvisited| TransitionVisiting[Set state to 1 / visiting]:::step
    
    TransitionVisiting --> PushStack[Push key to path stack]:::step
    PushStack --> CheckDeps{Has required dependencies?}:::decision
    
    CheckDeps -->|Yes| LoopDeps[For each required key in requires list]:::step
    LoopDeps --> FindDepCls[Look up dependency generator class]:::step
    FindDepCls --> CallVisitRecurse[Recursively call visit]:::step
    CallVisitRecurse --> LoopDeps
    
    CheckDeps -->|No| PopStack[Pop key from path stack]:::step
    LoopDeps -->|Finished all deps| PopStack
    
    PopStack --> TransitionVisited[Set state to 2 / visited]:::step
    TransitionVisited --> AppendOrder[Append generator to order list]:::step
    AppendOrder --> ReturnVisit
```

---

## 🛠 Directory Structure

```text
backend/
├── app/
│   ├── api/
│   │   ├── routes.py                 # REST Endpoints mapping web clients to controllers
│   │   └── auth_routes.py            # Sign up, log in, profile and per-account repositories
│   ├── core/                         # Config, password hashing + JWT, rate limiting, URL policy
│   ├── models/
│   │   └── schemas.py                # Pydantic Schemas validating requests/responses
│   ├── parsers/                      # tree-sitter parsers (Python, JS/TS, Java, + multi_lang_parser)
│   ├── services/
│   │   ├── parser_service.py         # Walks the repo, picks a parser per file, tags source/test/docs
│   │   ├── import_resolver.py        # Resolves imports to files (Python 3 rules, tsconfig paths, Java packages…)
│   │   ├── graph_service.py          # Writes files, symbols, import/call edges and commits to Neo4j
│   │   ├── impact_service.py         # Impact Analysis: callers, importers, subclasses with hop counts
│   │   ├── code_search_service.py    # Code Search: BM25F index over names, paths, docs and code
│   │   ├── embedding_service.py      # Local code embeddings (Qwen3-Embedding-0.6B) and the vector index
│   │   ├── hybrid_retriever.py       # Rank fusion of keyword + vector results and the query router
│   │   ├── reranker_service.py       # Optional cross-encoder reranker (off by default)
│   │   ├── source_cache.py           # Commit-pinned copy of each analysed repository's source
│   │   ├── analysis_cleanup.py       # Deletes an analysis and everything stored for it
│   │   ├── user_store.py             # SQLite store for accounts and their repositories
│   │   ├── onboarding_chat_service.py # "Ask RepoMind": retrieval + Claude, with citations
│   │   ├── git_history_service.py    # Commits and per-file changes from git
│   │   ├── repository_architect.py   # Dashboard summary orchestrator
│   │   └── repository_intelligence/  # Decoupled intelligence pipeline folder
│   │       ├── engine/
│   │       │   ├── pipeline.py       # Dependency resolution, sorting, and cycle checks
│   │       │   ├── context.py        # Execution state maps
│   │       │   └── models.py         # Response schemas
│   │       ├── facts/
│   │       │   ├── facts_builder.py  # Compiles all AST and graph parameters into facts dict
│   │       │   ├── graph_repository.py # Interface protocols and concrete Neo4j operations
│   │       │   ├── cache_provider.py # Cache resolution provider proxy
│   │       │   ├── cache.py          # Local facts cache manager
│   │       │   └── graph_analyzer.py # Graph metric calculations (centrality, PageRank)
│   │       └── generators/           # Decoupled pipeline steps
│   │           ├── base_generator.py # Base step class with output_key & requires fields
│   │           ├── domain_generator.py
│   │           ├── technology_generator.py
│   │           ├── purpose_generator.py
│   │           ├── execution_flow_generator.py
│   │           ├── reading_guide_generator.py
│   │           ├── layers_generator.py
│   │           ├── architecture_generator.py
│   │           ├── critical_files_generator.py
│   │           ├── complexity_generator.py
│   │           ├── health_generator.py
│   │           └── observations_generator.py
│   └── main.py                       # FastAPI application entry point
│   └── graph/
│       └── neo4j_client.py           # Database connection and Cypher transactions
├── tests/                            # pytest suite (search, impact, imports, git history, URL policy and rate limits…)
└── requirements.txt
src/                                  # React + TypeScript frontend (Vite, Tailwind, React Flow)
benchmarks/                           # Accuracy evaluators and ground truth (see benchmarks/README.md)
```

---

## 🧠 Challenges & Engineering Decisions

### 1. Dynamic Prerequisite Scheduling & Cycle Prevention
**The Challenge:** Different codebase analysis tasks (e.g. assessing cohesion, identifying tech stack, building a reading guide) require different subsets of data. Forcing a linear sequence wastes processing time and fails if steps are reordered.
**The Solution:** Implemented a Directed Acyclic Graph (DAG) scheduling engine. Each generator declares its prerequisites via `requires: List[str]`. The execution engine resolves these dependencies at runtime using a recursive Depth-First Search (DFS) topological sort. To guarantee system stability, the scheduler implements a three-state cycle detection algorithm, raising a `PipelineDependencyError` before execution if a circular dependency is detected.

### 2. Database Decoupling & Caching Proxy
**The Challenge:** Connecting directly to Neo4j during every stage of the intelligence pipeline introduces massive database transaction overhead and makes unit testing generators difficult.
**The Solution:** Built a clean facts compiler abstraction (`FactsBuilder`) which translates Neo4j graph schemas into a single, canonical JSON facts dictionary. Caching is handled at the proxy layer (`CachedFactsProvider`). If a repository has been scanned, the pipeline executes completely database-free directly off local files, speeding up execution from seconds to milliseconds.

### 3. Protocol-Based Interface Segregation
**The Challenge:** Hardcoding database query clients directly into business services violates the Dependency Inversion Principle (DIP), locking the platform into a single database technology.
**The Solution:** Abstracted all Neo4j query operations into the `GraphRepositoryProtocol` interface. The service layer interacts only with this abstract interface, making it possible to drop in an in-memory graph repository or an alternative document store without rewriting a single line of the main analysis logic.

---

## ⚙️ Setup and Installation

### Backend Setup
1. Configure a Python virtual environment and install dependencies:
   ```bash
   cd backend
   python3.11 -m venv venv311      # Python 3.10+ required (3.11 recommended)
   source venv311/bin/activate
   pip install -r requirements.txt
   ```
2. Start Neo4j (and optionally Redis) and point the backend at it:
   ```bash
   docker compose up -d neo4j redis   # Neo4j on :7687 (neo4j/password), Redis on :6379
   export NEO4J_URI="bolt://localhost:7687"
   export NEO4J_USER="neo4j"
   export NEO4J_PASSWORD="password"
   ```
3. The first analysis downloads the local embedding model (~1.2 GB, into `backend/storage/hf_cache`) and builds the semantic index in the background; search uses keywords until it is ready. Set `REPOMIND_SEMANTIC_INDEX=0` to skip it.
4. Optional, for the **Ask RepoMind** onboarding chat: copy `backend/.env.example` to `backend/.env` and set `ANTHROPIC_API_KEY`. Everything else works without it.
5. Run the FastAPI development server:
   ```bash
   uvicorn app.main:app --reload --port 8000
   ```

### Frontend Setup
1. Install node dependencies:
   ```bash
   npm install
   ```
2. Start the local Vite development server:
   ```bash
   npm run dev
   ```
   Open [http://localhost:5174](http://localhost:5174) in your browser.

### Reproducing the accuracy numbers
With the backend running: `./benchmarks/run_all.sh` (see [`benchmarks/README.md`](benchmarks/README.md)).

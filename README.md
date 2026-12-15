<div align="center">

# RepoMind

### Repository intelligence for engineers joining an unfamiliar codebase

Paste a GitHub URL. RepoMind reads the code and its git history, builds a graph of every file, class, function, import and call, and turns it into an architecture map, impact analysis, code search, a commit history and an onboarding assistant.

![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-backend-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)
![TypeScript](https://img.shields.io/badge/TypeScript-frontend-3178C6?logo=typescript&logoColor=white)
![Neo4j](https://img.shields.io/badge/Neo4j-graph-4581C3?logo=neo4j&logoColor=white)
![tree-sitter](https://img.shields.io/badge/tree--sitter-11%20languages-4B8BBE)
![Claude](https://img.shields.io/badge/Claude-onboarding%20chat-D97757)

**[How it works](#-how-it-works)** · **[Features](#-features)** · **[Measured accuracy](#-measured-accuracy)** · **[Getting started](#-getting-started)**

</div>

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

## 📊 At a glance

Every number below is measured against independent ground truth on real open-source repositories, and every script that produces it is in [`benchmarks/`](benchmarks/README.md).

| | Before | Now |
| :--- | :---: | :---: |
| Code Search, right file in the top 3 (60 held-out questions, frozen before tuning) | 78.3% | **98.3%** |
| "What calls X?" questions, right file in the top 3 | 54.2% | **95.8%** |
| Python import links vs. Python's own `ast` (flask, requests, click) | 89.7% precision | **100% precision, 100% recall** |
| Impact Analysis, direct callers found (37 functions) | ~40% | **94% recall, 100% precision** |
| Commit History vs. `git log` (15,443 commits) | — | **100% exact** |

A 9,415-file TypeScript repository is analysed end to end in about 99 seconds on a MacBook.

---

## 📚 Contents

1. [Why RepoMind](#-why-repomind)
2. [Features](#-features)
3. [How it works](#-how-it-works)
   - [The big picture](#the-big-picture)
   - [Stage 1: Analysing a repository](#stage-1-analysing-a-repository)
   - [Stage 2: Answering questions](#stage-2-answering-questions)
   - [The graph model](#the-graph-model)
4. [Measured accuracy](#-measured-accuracy)
5. [Engineering decisions](#-engineering-decisions)
6. [Tech stack](#-tech-stack)
7. [Project structure](#-project-structure)
8. [Getting started](#-getting-started)
9. [Configuration](#-configuration)
10. [Limitations](#-limitations)

---

## 💡 Why RepoMind

Understanding a large, unfamiliar codebase is one of the hardest parts of software engineering. New team members spend their first weeks asking the same questions: *where does a request start, which files matter most, what breaks if I change this, and who calls this function?*

RepoMind answers those questions from **facts it computes from the code**, not from guesses. It parses source code with tree-sitter, resolves imports and calls with each language's own rules, and stores the result in a Neo4j graph. Every dashboard number, dependency link and caller list can be traced back to a line of code or a commit.

---

## ✨ Features

| Feature | What it gives you |
| :--- | :--- |
| 🗺️ **System Explorer** | A zoomable map of the whole repository: folders → files → classes and functions, with real import and call links between them. Folders are laid out from the code that uses them to the code they share. Tests and tool config can be shown or hidden, and the current view is kept in the URL so Back/Forward and shared links work. |
| 💥 **Impact Analysis** | Pick a function, class or file and see its direct and indirect callers (up to 3 hops), importers and subclasses, plus the source files to review and the tests to run. |
| 🔎 **Code Search** | Ask in plain English ("how is the session cookie signed?") and get the matching functions and files. Keyword ranking and local code embeddings are combined, and "what calls X?" questions are answered from the call graph. |
| 📈 **Dashboard** | Project purpose and domain (from the README and manifests), entry point and call path, reading order, most depended-on files, change hotspots, import cycles and a health score whose every deduction is listed. |
| 🕒 **Commit History** | Every commit in `git log` order, with per-file changes for recent commits (merges diffed against their first parent), contributors, and links to the diff and to Impact Analysis. |
| 🧭 **Onboarding** | A guided "start here" path, plus **Ask RepoMind**: questions answered by Claude from the code RepoMind retrieves, with file citations. |
| 👤 **Accounts** | Sign up and log in with email and password (bcrypt-hashed, JWT sessions). Each account keeps its analysed repositories and active repository across devices, and a short guided tour runs on first login. Guests can use the app signed out. |

**Languages:** Python, JavaScript, TypeScript and Java, plus Go, Rust, C#, Ruby, PHP, Kotlin and C/C++.

---

## 🔄 How it works

RepoMind works in two stages. **Analysis** happens once per repository: it turns source code and history into a graph and a set of search indexes. **Querying** happens every time you open a page: each feature reads from what analysis produced, so pages load in milliseconds to a few seconds even for very large repositories.

### The big picture

```mermaid
flowchart LR
    URL([GitHub URL]) --> CLONE[Clone<br/>code + full history]
    CLONE --> PARSE[Parse<br/>tree-sitter, 11 languages]
    PARSE --> RESOLVE[Resolve<br/>imports and calls]
    RESOLVE --> GRAPH[(Neo4j graph)]
    CLONE --> GIT[Read git history]
    GIT --> GRAPH
    CLONE --> SNAP[Source snapshot<br/>pinned to the commit]
    GRAPH --> IDX[Search indexes<br/>keyword + local embeddings]
    SNAP --> IDX

    GRAPH --> EXP[System Explorer]
    GRAPH --> IMP[Impact Analysis]
    GRAPH --> DASH[Dashboard]
    GRAPH --> HIST[Commit History]
    IDX --> SEARCH[Code Search]
    IDX --> CHAT[Ask RepoMind]

    classDef store fill:#eef2ff,stroke:#4f46e5,color:#1e1b4b;
    classDef feature fill:#ecfdf5,stroke:#059669,color:#064e3b;
    class GRAPH,IDX,SNAP store;
    class EXP,IMP,DASH,HIST,SEARCH,CHAT feature;
```

### Stage 1: Analysing a repository

When you submit a URL, the backend (`POST /analyze-repo`) runs these steps in order:

```mermaid
sequenceDiagram
    autonumber
    actor U as You
    participant FE as React app
    participant API as FastAPI
    participant P as Parser + resolver
    participant DB as Neo4j
    participant BG as Background indexer

    U->>FE: Paste a GitHub URL
    FE->>API: POST /analyze-repo
    API->>API: Check the URL and rate limit
    API->>API: git clone (recent commits with contents, older history without)
    API->>P: Scan every file
    P->>P: Parse symbols, imports and call sites
    P->>P: Resolve imports to files and calls to functions
    P-->>API: Files, classes, functions, edges
    API->>DB: Write the graph in batches
    API->>DB: Write commits and the files each one changed
    API-->>FE: analysis id + timings
    API-)BG: Build the semantic index
    BG->>DB: Read functions and classes
    BG->>BG: Embed code locally (Qwen3-Embedding)
    FE->>U: Dashboard, Explorer and Search are ready
```

1. **Validate and clone.** The URL must be https on an allow-listed public git host (which blocks requests to internal hosts) and a per-user rate limit. RepoMind clones the latest 101 commits with file contents, then fetches the rest of the history without contents, so commit counts and contributors are complete without downloading every old version of every file.
2. **Scan and classify files.** Every file is visited (no file cap by default). Build output, dependencies and editor folders are skipped, and each file is tagged as `source`, `test` or `docs` so dashboards measure the real code while tests stay searchable.
3. **Parse with tree-sitter.** Each file goes to a language parser that extracts classes, functions and methods (with line ranges), imports, every call site with its receiver, and doc comments. JavaScript files that use Flow types are retried with the TypeScript grammar so they parse cleanly.
4. **Resolve imports and calls.** `import_resolver.py` maps every import to the file it really refers to, using each language's rules: Python 3 package and relative-import semantics (stdlib names never shadow local files), `tsconfig` path aliases and workspace packages for JS/TS, and package paths for Java, Go, Rust and the rest. Calls are then credited to the enclosing function and linked to their target through `self`/`this`, typed receivers and same-package lookups.
5. **Read manifests and the README.** `package.json`, `pyproject.toml`, `pom.xml`, `Cargo.toml` and friends (including those in monorepo sub-folders) feed the project's purpose, domain, frameworks and entry points.
6. **Pin the source.** The analysis is pinned to the exact commit SHA, and a filtered copy of the source is cached so search and the assistant always quote the code that was analysed.
7. **Write the graph.** Files, classes, functions and their edges are written to Neo4j in batches, scoped to the analysis id so many repositories can live side by side.
8. **Read the history.** `git log` gives every commit, author and date; recent commits also get per-file added and removed lines.
9. **Index for search (in the background).** Functions and classes are embedded on your machine with a small open model. Until the index is ready, search falls back to keywords, so nothing waits on it.

### Stage 2: Answering questions

Each page reads from the graph and the indexes built above.

#### 🗺️ System Explorer

`GET /graph-real/{id}` returns the graph once, gzipped and cached on disk. The frontend builds an index of it (files to symbols, importers, callers and callees) and renders the level you are on with React Flow: the folder map, a single file, or a single function or class. Clicking a node drills in and updates the URL.

#### 💥 Impact Analysis

You pick a target from `/impact-targets/{id}`. `impact_service.py` walks the graph outward from it: callers through `FUNCTION_CALLS_FUNCTION` up to 3 hops, files that import it through `FILE_IMPORTS_FILE`, and subclasses through `CLASS_INHERITS_CLASS`. Every result keeps its hop count, and the affected files are split into source files to review and tests to run.

#### 🔎 Code Search

Every question goes through a small, rule-based router (no model call) that decides how to answer it:

```mermaid
flowchart TD
    Q([Your question]) --> R{Router:<br/>what kind of question?}
    R -->|"what calls X? / who uses X?"| DEP[Call graph lookup<br/>callers and importers of X]
    R -->|exact symbol, conceptual,<br/>or cross-file flow| FUSE
    subgraph FUSE [Hybrid retrieval]
        KW[Keyword ranking<br/>BM25F over names, paths,<br/>doc comments and code]
        VEC[Vector ranking<br/>local Qwen3 embeddings]
        KW --> RRF[Reciprocal rank fusion]
        VEC --> RRF
    end
    DEP --> OUT([Ranked functions and files])
    RRF --> W[Down-weight tests and docs] --> OUT
```

- **Dependency questions** ("what calls `dispatch_request`?") are answered straight from the call graph. Text matching found the right file 54% of the time; the graph finds it 96% of the time.
- **Everything else** is answered by fusing two rankings. Keyword search (BM25F) is precise on names; embeddings understand meaning ("where are passwords hashed?"). Reciprocal rank fusion combines them, and tests and docs are ranked below source code.
- A typical query takes about 40 ms once the index is warm. Embeddings run on your machine, so no code leaves it.

#### 📈 Dashboard

`GET /repository-summary-real/{id}` compiles the graph into a single **facts** document (cached on disk), then runs a pipeline of small generators over it: domain, technology, purpose, execution flow, reading guide, layers, architecture, critical files, complexity, health and observations. Each generator declares what it needs, and the engine orders them with a topological sort (see [Engineering decisions](#-engineering-decisions)).

#### 🧭 Ask RepoMind

```mermaid
sequenceDiagram
    actor U as You
    participant API as FastAPI
    participant S as Code Search
    participant C as Claude

    U->>API: "How does routing work?"
    API->>S: Retrieve the top 10 matching symbols
    S-->>API: Functions and files
    API->>API: Add their code + repository facts
    API->>C: Answer only from this context and cite files
    C-->>API: Answer with file paths
    API->>API: Check every cited path exists in the repo
    API-->>U: Answer, sources, and any unverified paths flagged
```

The assistant never sees the whole repository, only the code RepoMind retrieved for the question, and every file it cites is checked against the analysed repository.

#### 🕒 Commit History

`GET /repositories/{id}/commits` pages through the commits stored for the analysis, in `git log` order, with the files each recent commit `CHANGED`.

### The graph model

| Nodes | Relationships |
| :--- | :--- |
| `Repository` | `REPOSITORY_CONTAINS_FILE` → `File` |
| `File` (path, language, category, lines of code) | `FILE_CONTAINS_CLASS`, `FILE_CONTAINS_FUNCTION`, `FILE_IMPORTS_FILE`, `FILE_IMPORTS_MODULE`, `FILE_CALLS_FUNCTION` |
| `Class` | `CLASS_INHERITS_CLASS` |
| `Function` (including methods, with line ranges) | `FUNCTION_CALLS_FUNCTION` |
| `Commit` (hash, author, date, message) | `HAS_COMMIT` (from `Repository`), `CHANGED` → `File` (lines added and removed) |

Every node carries the analysis id, so analyses of different repositories (or different commits of one repository) never mix.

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

How the semantic layer was chosen (vector-only, fusion, reranker, graph expansion, router; two embedding models) is written up in [benchmarks/results/phase1.md](benchmarks/results/phase1.md).

**Speed** (MacBook, local Neo4j): flask analyses in ~6 s, gson in ~14 s; a 9,415-file TypeScript repository (morluto/rea) in ~99 s (clone 24 s, parse 33 s, graph write 41 s), after which its dashboard loads in under 6 s.

---

## 🧠 Engineering decisions

### 1. Resolve imports with each language's real rules
**Problem:** Matching imports by file name links `import typing` to a local `typing.py` and misses `tsconfig` aliases, which quietly corrupts every downstream feature.
**Decision:** A dedicated resolver that follows each language's semantics (Python 3 packages and relative imports, stdlib precedence, `tsconfig` paths, workspace packages, Java packages). Python import links now match Python's own `ast` exactly.

### 2. Route questions instead of using one search for everything
**Problem:** Text search is poor at "what calls X?" (54%), and embeddings alone lose to keywords on exact names.
**Decision:** A rule-based router sends dependency questions to the call graph and everything else to keyword + vector fusion. Five retrieval designs were compared on a frozen question set before choosing; a cross-encoder reranker was measured but left off by default because it added 1.4 to 2.8 s per query for a small gain.

### 3. Dependency-ordered generator pipeline with cycle detection
**Problem:** Dashboard insights (purpose, reading guide, health…) depend on each other, and a hard-coded order breaks whenever a step is added.
**Decision:** Each generator declares `requires: List[str]`. The engine resolves the order at runtime with a depth-first topological sort and three-state cycle detection, raising `PipelineDependencyError` before anything runs if a cycle exists.

```mermaid
flowchart TD
    classDef startEnd fill:#d4edda,stroke:#28a745,stroke-width:2px,color:#155724;
    classDef decision fill:#fff3cd,stroke:#ffc107,stroke-width:2px,color:#856404;
    classDef step fill:#e8f4fd,stroke:#2b8a3e,stroke-width:1px,color:#0b7285;
    classDef error fill:#f8d7da,stroke:#dc3545,stroke-width:2px,color:#721c24;

    Start([Begin resolve_order]):::startEnd --> InitStates[Mark every generator unvisited]:::step
    InitStates --> CheckLoop{More generators?}:::decision
    CheckLoop -->|Yes| CallVisit[visit generator]:::step
    CheckLoop -->|No| End([Return the resolved order]):::startEnd
    CallVisit --> GetState{State?}:::decision
    GetState -->|visited| ReturnVisit[Return]:::step
    GetState -->|visiting| RaiseCycle[Raise PipelineDependencyError]:::error
    GetState -->|unvisited| Visiting[Mark visiting]:::step
    Visiting --> Deps[visit each required generator]:::step
    Deps --> Visited[Mark visited and append to order]:::step
    Visited --> ReturnVisit
    ReturnVisit --> CheckLoop
```

### 4. Facts compiler with a caching proxy
**Problem:** Querying Neo4j from every generator multiplies database work and makes generators hard to test.
**Decision:** `FactsBuilder` compiles the graph into one canonical facts document, and `CachedFactsProvider` serves it from disk on repeat visits, so the pipeline runs database-free in milliseconds.

### 5. Program to a graph interface, not to Neo4j
**Problem:** Hard-coding Cypher into business logic locks the platform to one database.
**Decision:** All graph reads go through the `GraphRepositoryProtocol` interface, so an in-memory graph or another store can be dropped in without touching analysis logic.

### 6. Measure before claiming
**Problem:** Early versions showed placeholder numbers that looked plausible but were not computed.
**Decision:** All mock data was removed, and each feature has an evaluator that compares it with independent ground truth (Python's `ast`, a separate tree-sitter call graph, `git log`). Questions for search tuning were frozen up front, and a held-out set was never used for tuning.

---

## 🧰 Tech stack

| Layer | Technology |
| :--- | :--- |
| Frontend | React 19, TypeScript, Vite, Tailwind CSS, React Flow (`@xyflow/react`) |
| Backend | Python 3.11, FastAPI, Pydantic |
| Parsing | tree-sitter grammars for 11 languages |
| Graph | Neo4j (Cypher) |
| Search | BM25F keyword index, Qwen3-Embedding-0.6B (local), reciprocal rank fusion |
| Assistant | Claude (Anthropic API), grounded in retrieved code |
| Accounts | SQLite, bcrypt, JWT |
| Infra | Docker Compose (Neo4j, Redis) |

---

## 🛠 Project structure

```text
backend/
├── app/
│   ├── main.py                       # FastAPI application entry point
│   ├── api/
│   │   ├── routes.py                 # Analysis, graph, search, impact, dashboard and history endpoints
│   │   └── auth_routes.py            # Sign up, log in, profile and per-account repositories
│   ├── core/                         # Config, password hashing + JWT, rate limiting, URL policy
│   ├── graph/
│   │   └── neo4j_client.py           # Database connection and Cypher transactions
│   ├── models/
│   │   └── schemas.py                # Pydantic request/response schemas
│   ├── parsers/                      # tree-sitter parsers (Python, JS/TS, Java, + multi_lang_parser)
│   └── services/
│       ├── parser_service.py         # Walks the repo, picks a parser per file, tags source/test/docs
│       ├── import_resolver.py        # Resolves imports to files (Python 3 rules, tsconfig paths, Java packages…)
│       ├── graph_service.py          # Writes files, symbols, import/call edges and commits to Neo4j
│       ├── git_history_service.py    # Commits and per-file changes from git
│       ├── source_cache.py           # Commit-pinned copy of each analysed repository's source
│       ├── impact_service.py         # Impact Analysis: callers, importers, subclasses with hop counts
│       ├── code_search_service.py    # Code Search: BM25F index over names, paths, docs and code
│       ├── embedding_service.py      # Local code embeddings (Qwen3-Embedding-0.6B) and the vector index
│       ├── hybrid_retriever.py       # Rank fusion of keyword + vector results and the query router
│       ├── reranker_service.py       # Optional cross-encoder reranker (off by default)
│       ├── onboarding_chat_service.py # "Ask RepoMind": retrieval + Claude, with citations
│       ├── analysis_cleanup.py       # Deletes an analysis and everything stored for it
│       ├── user_store.py             # SQLite store for accounts and their repositories
│       ├── repository_architect.py   # Dashboard summary orchestrator
│       └── repository_intelligence/
│           ├── engine/               # Pipeline: dependency resolution, topological sort, cycle checks
│           ├── facts/                # Facts compiler, graph repository interface, caching proxy
│           └── generators/           # Domain, technology, purpose, flow, reading guide, health…
├── tests/                            # pytest suite (search, impact, imports, git history, URL policy and rate limits…)
└── requirements.txt
src/                                  # React + TypeScript frontend (Vite, Tailwind, React Flow)
benchmarks/                           # Accuracy evaluators, frozen questions and results (see benchmarks/README.md)
```

---

## 🚀 Getting started

### Prerequisites

- Python 3.10+ (3.11 recommended)
- Node.js 20+
- Docker (for Neo4j and Redis)

### 1. Start the databases

```bash
cd backend
docker compose up -d neo4j redis   # Neo4j on :7687 (neo4j/password), Redis on :6379
```

### 2. Run the backend

```bash
cd backend
python3.11 -m venv venv311
source venv311/bin/activate
pip install -r requirements.txt
export NEO4J_URI="bolt://localhost:7687" NEO4J_USERNAME="neo4j" NEO4J_PASSWORD="password"
uvicorn app.main:app --reload --port 8000
```

The first analysis downloads the local embedding model (~1.2 GB, into `backend/storage/hf_cache`) and builds the semantic index in the background; search uses keywords until it is ready.

**Optional, for Ask RepoMind:** copy `backend/.env.example` to `backend/.env` and set `ANTHROPIC_API_KEY`. Everything else works without it. `backend/.env` is git-ignored.

### 3. Run the frontend

```bash
npm install
npm run dev
```

Open [http://localhost:5174](http://localhost:5174), paste a GitHub URL and start exploring.

### 4. Reproduce the accuracy numbers

With the backend running:

```bash
./benchmarks/run_all.sh
```

---

## ⚙️ Configuration

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD` | `bolt://localhost:7687`, `neo4j`, `password` | Graph database connection |
| `ANTHROPIC_API_KEY` | unset | Enables the Ask RepoMind assistant |
| `REPOMIND_SEMANTIC_INDEX` | `1` | Set to `0` to skip building the embedding index |
| `REPOMIND_SEARCH_MODE` | `auto` | Search strategy (`auto` uses the router) |
| `REPOMIND_MAX_FILES` | `0` (no limit) | Cap the number of files parsed |
| `REPOMIND_SKIP_TESTS_AND_DOCS` | `0` | Set to `1` to leave tests and docs out of the analysis |
| `REPOMIND_RATE_LIMIT_ANON`, `REPOMIND_RATE_LIMIT_USER` | `5`, `30` per hour | Analyses allowed per guest / signed-in user |
| `JWT_SECRET` | generated on first run | Signing key for login sessions |
| `CORS_ORIGINS` | `http://localhost:5173` | Allowed frontend origins |

---

## ⚠️ Limitations

- Static analysis cannot see calls made through values whose type is only known at runtime (callbacks, dynamic properties, reflection). For dynamic languages Impact Analysis labels its results "at least these callers".
- Analysis runs in the request today; very large repositories take a minute or two before the dashboard appears.
- The first load of the System Explorer on a very large repository (for example facebook/react) takes a few seconds, because the whole graph is fetched up front. Repeat loads are served from cache.

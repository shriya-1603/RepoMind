from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from typing import Any, Optional
from app.models.schemas import (
    AnalyzeRepoRequest,
    AnalyzeRepoResponse,
    AnalysisStatusResponse,
    RepositorySummaryReal,
    RepositoryActivityResponse,
    AnalysisMetrics,
)
from app.services.git_metadata_service import extract_git_metadata, store_git_metadata, get_git_metadata
import logging
import subprocess
import tempfile
import uuid
import os
from app.services.parser_service import ParserService
from app.graph.neo4j_client import Neo4jClient
from app.services.graph_service import GraphService
from app.services.repository_architect import RepositoryArchitectService
from app.api.auth_routes import get_current_user, get_optional_user
from app.services import user_store
from app.core.config import settings
from app.core.rate_limit import analysis_rate_limiter
from app.core.url_policy import RepoUrlError, validate_repo_url

logger = logging.getLogger(__name__)
router = APIRouter()


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else 'unknown'


def _enforce_analysis_limits(request: Request, user: Optional[dict]) -> None:
    """Gate the endpoints that clone and parse a repository.

    Optionally requires sign-in, then applies a per-user (or, when signed
    out, a stricter per-IP) rate limit shared across API processes.
    """
    if user is None and settings.require_auth_for_analysis:
        raise HTTPException(status_code=401, detail='Sign in to analyze a repository.')
    if user is not None:
        key, limit = f"user:{user['id']}", settings.rate_limit_user
    else:
        key, limit = f'ip:{_client_ip(request)}', settings.rate_limit_anonymous
    allowed, retry_after = analysis_rate_limiter.hit(key, limit, settings.rate_limit_window_s)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail='Too many analyses started. Please try again later.'
                   + ('' if user else ' Signing in raises the limit.'),
            headers={'Retry-After': str(retry_after)},
        )


def _record_for_user(user: dict, **kwargs: Any) -> None:
    """Attach a repository to the signed-in user's profile. Never fails the request."""
    try:
        user_store.record_repo(user['id'], **kwargs)
    except Exception:
        logger.exception('Failed to record repository for user %s', user.get('id'))


@router.post('/analyze-local', response_model=AnalyzeRepoResponse)
def analyze_local(payload: dict, request: Request, user: Optional[dict] = Depends(get_optional_user)) -> AnalyzeRepoResponse:
    """Analyze a local repository by absolute filesystem path.
    Input: { "path": "/absolute/path/to/repo", "name": "optional-name" }

    Reads the server's own disk, so it is off unless REPOMIND_ALLOW_LOCAL=1
    (local development only).
    """
    if not settings.allow_local_analysis:
        raise HTTPException(status_code=404, detail='Not found')
    _enforce_analysis_limits(request, user)
    repo_path = payload.get('path', '').strip()
    if not repo_path or not os.path.isdir(repo_path):
        raise HTTPException(status_code=400, detail=f'Directory not found: {repo_path}')

    analysis_id = f'analysis-{uuid.uuid4().hex[:8]}'
    repo_name = payload.get('name') or os.path.basename(repo_path.rstrip('/')) or 'local_repo'

    logger.info(f'[analyze-local] started for {repo_path} -> {analysis_id}')

    parser_svc = ParserService()
    parsed_output = parser_svc.scan_repository(repo_path)
    logger.info(f'[analyze-local] parsed {len(parsed_output)} items')

    try:
        client = Neo4jClient()
        if client.test_connection():
            graph_svc = GraphService(client=client)
            graph_svc.store_graph(analysis_id, repo_name, parsed_output)
            logger.info(f'[analyze-local] stored in Neo4j analysis_id={analysis_id}')
        client.close()
    except Exception as e:
        logger.error(f'[analyze-local] Neo4j error: {e}')

    if user:
        _record_for_user(user, name=repo_name, url=repo_path, analysis_id=analysis_id)

    return AnalyzeRepoResponse(
        id=analysis_id,
        status='complete',
        message=f'Local repository analysis completed: {repo_name}',
    )


@router.post('/analyze-repo', response_model=AnalyzeRepoResponse)
def analyze_repo(request: AnalyzeRepoRequest, http_request: Request, user: Optional[dict] = Depends(get_optional_user)) -> Any:
    import time
    try:
        repo_url_str = validate_repo_url(str(request.repo_url))
    except RepoUrlError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    _enforce_analysis_limits(http_request, user)
    analysis_id = f'analysis-{uuid.uuid4().hex[:8]}'
    
    logger.info(f"[ANALYZE] stage=clone_started repo={repo_url_str}")
    print(f"[ANALYZE] stage=clone_started repo={repo_url_str}")
    
    total_start = time.time()
    clone_duration = 0
    parse_duration = 0
    store_duration = 0
    activity_duration = 0
    
    is_remote = repo_url_str.startswith("http://") or repo_url_str.startswith("https://")
    
    with tempfile.TemporaryDirectory() as temp_dir:
        repo_path = repo_url_str
        if is_remote:
            repo_path = os.path.join(temp_dir, "repo")
            start_clone = time.time()
            try:
                # Recent commits with their file contents (needed for per-commit
                # line stats), then the rest of the history without file contents.
                # Commit and contributor counts need every commit: a plain
                # 100-commit clone showed 100 commits / 10 contributors for repos
                # with thousands of each.
                clone_result = subprocess.run(
                    ["git", "clone", "--depth", "101", "--single-branch", repo_url_str, repo_path],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=600,
                )
                if clone_result.returncode == 0:
                    unshallow = subprocess.run(
                        ["git", "fetch", "--quiet", "--filter=blob:none", "--unshallow"],
                        cwd=repo_path,
                        check=False,
                        capture_output=True,
                        text=True,
                        timeout=600,
                    )
                    if unshallow.returncode != 0:
                        logger.warning(
                            "[ANALYZE] full history unavailable, using last 100 commits: %s",
                            unshallow.stderr.strip()[:200],
                        )
                clone_duration = int((time.time() - start_clone) * 1000)
                logger.info(f"[ANALYZE] stage=clone_completed duration={clone_duration}ms")
                print(f"[ANALYZE] stage=clone_completed duration={clone_duration}ms")
                
                if clone_result.returncode != 0:
                    logger.error(f"[ANALYZE] clone failed: {clone_result.stderr}")
                    return JSONResponse(
                        status_code=400,
                        content={
                            "status": "failed",
                            "stage": "clone",
                            "message": f"Repository clone failed: {clone_result.stderr.strip()}"
                        }
                    )
            except subprocess.TimeoutExpired as exc:
                clone_duration = int((time.time() - start_clone) * 1000)
                logger.error(f"[ANALYZE] clone timed out: {exc}")
                return JSONResponse(
                    status_code=408,
                    content={
                        "status": "failed",
                        "stage": "clone",
                        "message": "Repository clone timed out. Try a smaller repo or retry later."
                    }
                )
        
        # Calculate size metrics (for filesScanned estimation)
        total_files = 0
        for root, dirs, files in os.walk(repo_path):
            dirs[:] = [
                d for d in dirs
                if not d.startswith(".")
                and d not in {
                    "node_modules", "dist", "build", ".git", "coverage", 
                    "vendor", "tmp", "__pycache__", ".pytest_cache", 
                    ".tox", ".mypy_cache", ".next", ".nuxt", "target", 
                    ".gradle", ".mvn", ".idea", ".vscode", ".venv", "venv", "env"
                }
            ]
            total_files += len(files)

        # Parse files
        logger.info(f"[ANALYZE] stage=parse_started files={total_files}")
        print(f"[ANALYZE] stage=parse_started files={total_files}")
        start_parse = time.time()
        parser_svc = ParserService()
        parsed_output = parser_svc.scan_repository(repo_path)
        parse_duration = int((time.time() - start_parse) * 1000)
        logger.info(f"[ANALYZE] stage=parse_completed duration={parse_duration}ms")
        print(f"[ANALYZE] stage=parse_completed duration={parse_duration}ms")

        # ── Read README and manifest files before temp dir is deleted ────────
        readme_content = ""
        manifest_content = {}
        try:
            for readme_name in ("README.md", "README.rst", "README.txt", "README"):
                readme_path = os.path.join(repo_path, readme_name)
                if os.path.isfile(readme_path):
                    with open(readme_path, "r", encoding="utf-8", errors="ignore") as fh:
                        readme_content = fh.read()[:8000]  # cap at 8 KB
                    break
        except Exception as exc:
            logger.warning(f"[ANALYZE] could not read README: {exc}")

        for manifest_name in ("requirements.txt", "pyproject.toml", "setup.py",
                              "package.json", "Cargo.toml", "pom.xml", "build.gradle"):
            try:
                mp = os.path.join(repo_path, manifest_name)
                if os.path.isfile(mp):
                    with open(mp, "r", encoding="utf-8", errors="ignore") as fh:
                        text = fh.read()
                    if manifest_name == "package.json":
                        # Keep only what describes the project; large "scripts"
                        # sections used to push dependencies past the size cap.
                        try:
                            import json as _json
                            pkg = _json.loads(text)
                            keep = ("name", "description", "dependencies", "peerDependencies",
                                    "devDependencies", "bin", "keywords", "main", "workspaces")
                            text = _json.dumps({k: pkg[k] for k in keep if k in pkg})
                        except Exception:
                            pass
                    manifest_content[manifest_name] = text[:40000]
            except Exception:
                pass

        # Pin the analysis to its commit and keep a filtered copy of that source
        from app.services.source_cache import default_cache, head_commit
        commit_sha = head_commit(repo_path)
        parsed_output["commit_sha"] = commit_sha
        if commit_sha:
            try:
                snap = default_cache().store(repo_path, repo_url_str, commit_sha, analysis_id)
                parsed_output["source_snapshot"] = snap["key"]
            except Exception as exc:  # the cache helps search and the assistant; analysis still succeeds
                logger.warning("[ANALYZE] source cache failed: %s", exc)

        parsed_output["readme_content"] = readme_content
        # Every manifest found during the scan (monorepos keep them in sub-folders)
        for _rel, _text in (parsed_output.get("manifests") or {}).items():
            manifest_content.setdefault(_rel, _text)
        parsed_output["manifest_content"] = manifest_content

        # Store graph in Neo4j
        start_store = time.time()
        try:
            client = Neo4jClient()
            if client.test_connection():
                graph_svc = GraphService(client=client)
                repo_name = os.path.basename(repo_url_str.rstrip("/"))
                if not repo_name:
                    repo_name = "unknown_repo"
                
                # Pass timing metrics in parsed_output to store in the Repository node
                parsed_output["timing_metrics"] = {
                    "cloneTimeMs": clone_duration,
                    "parseTimeMs": parse_duration,
                    "graphStoreTimeMs": 0,
                    "gitActivityTimeMs": 0,
                    "totalAnalysisTimeMs": 0
                }
                
                graph_svc.store_graph(analysis_id, repo_name, parsed_output)
                store_duration = int((time.time() - start_store) * 1000)
                logger.info(f"[ANALYZE] stage=graph_store_completed duration={store_duration}ms")
                print(f"[ANALYZE] stage=graph_store_completed duration={store_duration}ms")
            client.close()
        except Exception as e:
            store_duration = int((time.time() - start_store) * 1000)
            logger.error(f"Neo4j storage error: {e}")
            print(f"Neo4j storage error: {e}")

        # Extract git metadata using canonical extract_activity
        start_activity = time.time()
        from app.services.git_metadata_service import extract_activity
        git_meta = extract_activity(repo_path, analysis_id, repo_url_str)
        activity_duration = int((time.time() - start_activity) * 1000)
        logger.info(f"[ANALYZE] stage=activity_completed duration={activity_duration}ms")
        print(f"[ANALYZE] stage=activity_completed duration={activity_duration}ms")

    total_duration = int((time.time() - total_start) * 1000)
    logger.info(f"[ANALYZE] stage=complete analysis_id={analysis_id}")
    print(f"[ANALYZE] stage=complete analysis_id={analysis_id}")

    if settings.semantic_index_enabled:
        _index_in_background(analysis_id)

    metrics = AnalysisMetrics(
        cloneTimeMs=clone_duration,
        parseTimeMs=parse_duration,
        graphStoreTimeMs=store_duration,
        gitActivityTimeMs=activity_duration,
        totalAnalysisTimeMs=total_duration,
        filesScanned=parsed_output["summary"].get("files_scanned", total_files),
        filesParsed=parsed_output["summary"].get("files_parsed", 0),
        filesSkipped=parsed_output["summary"].get("files_skipped", 0),
        nodesWritten=parsed_output.get("nodes_written"),
        relationshipsWritten=parsed_output.get("relationships_written"),
        duplicatesRemoved=parsed_output.get("duplicates_removed")
    )

    if user:
        repo_display = repo_url_str.rstrip('/').removesuffix('.git')
        _record_for_user(user, name='/'.join(repo_display.split('/')[-2:]) if is_remote else os.path.basename(repo_display),
                         url=repo_url_str, analysis_id=analysis_id,
                         file_count=parsed_output["summary"].get("files_parsed"))

    return AnalyzeRepoResponse(
        id=analysis_id,
        status='complete',
        message='Repository analysis completed successfully.',
        metrics=metrics,
    )


@router.get('/analysis-status/{analysis_id}', response_model=AnalysisStatusResponse)
def analysis_status(analysis_id: str) -> AnalysisStatusResponse:
    """Analyses run synchronously, so one is complete once its graph exists."""
    client = None
    try:
        client = Neo4jClient()
        if not client.test_connection():
            raise HTTPException(status_code=503, detail='Graph database unavailable')
        if not _analysis_exists(client, analysis_id):
            raise HTTPException(status_code=404, detail='Analysis not found')
    finally:
        if client is not None:
            client.close()
    return AnalysisStatusResponse(id=analysis_id, status='complete', progress=100, message='Analysis complete.')


def _analysis_exists(client: Neo4jClient, analysis_id: str) -> bool:
    """True when the graph database holds any node for this analysis."""
    rows = client.run_query(
        "MATCH (n {analysis_id: $analysis_id}) RETURN n.analysis_id AS id LIMIT 1",
        {"analysis_id": analysis_id},
    )
    return bool(rows)


_GRAPH_CACHE_DIR = settings.storage_dir / 'graph_cache'
_GRAPH_ID_RE = __import__('re').compile(r'^[A-Za-z0-9_-]{1,64}$')


def _graph_cache_path(analysis_id: str, include_imports: bool, include_history: bool):
    if not _GRAPH_ID_RE.match(analysis_id):
        return None
    return _GRAPH_CACHE_DIR / f"{analysis_id}-{int(include_imports)}{int(include_history)}.json.gz"


def _gzip_graph_response(body_gz: bytes, request: Request):
    """Serve a cached, already-gzipped graph. An analysis never changes after it
    finishes, so the browser may keep it too."""
    from fastapi.responses import Response
    headers = {'Cache-Control': 'private, max-age=86400', 'Vary': 'Accept-Encoding'}
    if 'gzip' in (request.headers.get('accept-encoding') or ''):
        headers['Content-Encoding'] = 'gzip'
        return Response(content=body_gz, media_type='application/json', headers=headers)
    import gzip
    return Response(content=gzip.decompress(body_gz), media_type='application/json', headers=headers)


@router.get('/graph-real/{analysis_id}')
def graph_real(
    analysis_id: str,
    request: Request,
    include_imports: bool = Query(False, description="Also return external module Import nodes"),
    include_history: bool = Query(False, description="Also return files known only from git history"),
) -> Any:
    """
    Return graph data from Neo4j for the given analysis_id.
    Unknown analyses return 404 and an unreachable database 503.

    Response shape:
      {
        "source": "neo4j",
        "nodes": [{"id", "type", "label", "metadata"}, ...],
        "edges": [{"id", "source", "target", "type"}, ...]
      }
    """
    # Reading a large graph from Neo4j takes seconds; a finished analysis never
    # changes, so the serialised result is kept on disk and reused.
    cache_path = _graph_cache_path(analysis_id, include_imports, include_history)
    if cache_path is not None and cache_path.exists():
        try:
            return _gzip_graph_response(cache_path.read_bytes(), request)
        except OSError:
            pass
    client = None
    try:
        client = Neo4jClient()
        if not client.test_connection():
            raise HTTPException(status_code=503, detail='Graph database unavailable')

        svc = GraphService(client=client)
        data = svc.get_graph_for_analysis(analysis_id, include_imports=include_imports, include_history=include_history)

        if data and data.get('nodes'):
            logger.info("graph retrieved")
            import gzip
            import json as _json
            body_gz = gzip.compress(_json.dumps({**data, 'source': 'neo4j'}, separators=(',', ':')).encode('utf-8'), compresslevel=5)
            if cache_path is not None:
                try:
                    _GRAPH_CACHE_DIR.mkdir(parents=True, exist_ok=True)
                    tmp = cache_path.with_suffix('.tmp')
                    tmp.write_bytes(body_gz)
                    tmp.replace(cache_path)
                except OSError as exc:
                    logger.warning('graph cache write failed: %s', exc)
            return _gzip_graph_response(body_gz, request)
    except HTTPException:
        raise
    except Exception as exc:
        logger.error('graph-real failed for %s: %s', analysis_id, exc)
        raise HTTPException(status_code=503, detail='Graph database unavailable')
    finally:
        if client is not None:
            client.close()
    raise HTTPException(status_code=404, detail='Analysis not found')



def _impact_service_call(fn):
    client = None
    try:
        client = Neo4jClient()
        if not client.test_connection():
            raise HTTPException(status_code=503, detail='Graph database unavailable')
        from app.services.impact_service import ImpactService
        return fn(ImpactService(client))
    except HTTPException:
        raise
    except Exception as exc:
        logger.error('impact analysis failed: %s', exc)
        raise HTTPException(status_code=503, detail='Graph database unavailable')
    finally:
        if client is not None:
            client.close()


@router.get('/impact-analysis-real/{analysis_id}')
def impact_analysis_real(analysis_id: str, target: str = Query(..., min_length=1)) -> Any:
    """What depends on a file, class or function (callers, importers, subclasses).

    `target` is a node id from /impact-targets, or an exact file path or symbol
    name. 404 when nothing in this analysis matches exactly.
    """
    result = _impact_service_call(lambda svc: svc.analyze(analysis_id, target))
    if not result:
        raise HTTPException(status_code=404, detail='Target not found in this analysis')
    return result


@router.get('/impact-targets/{analysis_id}')
def impact_targets(analysis_id: str, q: str = Query(..., min_length=1), limit: int = Query(20, ge=1, le=50)) -> Any:
    """Type-ahead for Impact Analysis: files, classes and functions matching `q`."""
    return {'results': _impact_service_call(lambda svc: svc.search_targets(analysis_id, q, limit))}


@router.get('/semantic-search-real/{analysis_id}')
def semantic_search_real(
    analysis_id: str,
    query: str = Query(..., min_length=1),
    top_k: int = Query(10, ge=1, le=50),
    mode: Optional[str] = Query(None, description="A | B | C | D | E | auto (default: REPOMIND_SEARCH_MODE)"),
    model: Optional[str] = Query(None, description="embedding model key (experiments)"),
):
    """Search the analysed repository's functions, classes and files.

    BM25F ranking over identifier words, paths, documentation comments and
    code (see code_search_service.py).

    Returns 503 when Neo4j is unavailable.

    Query parameters
    ----------------
    query : str          Natural-language or keyword query (required, min 1 char)
    top_k : int          Number of results to return (1–50, default 10)

    Response shape
    --------------
    {
      "source": "neo4j",
      "query": str,
      "analysis_id": str,
      "results": [
        {
          "id": str,
          "name": str,
          "type": "function" | "class" | "file" | "import",
          "filePath": str,
          "lineStart": int | null,
          "lineEnd": int | null,
          "lineNumber": int | null,   # alias of lineStart (frontend compat)
          "score": float,             # 0.0 – 1.0
          "snippet": str | null,
          "reason": str,
          "metadata": {}
        },
        ...
      ],
      "latency_ms": int,
      "error": null | str
    }
    """
    # Sanitise whitespace-only queries
    query_clean = (query or "").strip()
    if not query_clean:
        return {
            "source": "neo4j",
            "query": query,
            "analysis_id": analysis_id,
            "results": [],
            "latency_ms": 0,
            "error": None,
        }

    try:
        from app.services.hybrid_retriever import MODES, HybridRetriever
        client = Neo4jClient()
        if not client.test_connection():
            raise RuntimeError('Neo4j unreachable')
        mode = (mode or settings.search_mode)
        if mode not in MODES:
            raise HTTPException(status_code=400, detail=f'mode must be one of {", ".join(MODES)}')
        result = HybridRetriever(client).search(analysis_id, query_clean, top_k=top_k, mode=mode, model=model)
        client.close()

        logger.info(
            '[semantic-search-real] analysis_id=%s query=%r top_k=%d results=%d latency=%dms',
            analysis_id, query_clean, top_k,
            len(result.get('results', [])), result.get('latency_ms', 0),
        )
        return {**result, 'source': 'neo4j'}

    except HTTPException:
        raise
    except Exception as exc:
        logger.warning('[semantic-search-real] search failed: %s', exc)
        raise HTTPException(status_code=503, detail='Search unavailable')


def _index_in_background(analysis_id: str, model: Optional[str] = None) -> None:
    import threading

    def work():
        client = Neo4jClient()
        try:
            from app.services import embedding_service
            embedding_service.index_analysis(client, analysis_id, model)
        except Exception as exc:
            logger.warning('[semantic-index] %s failed: %s', analysis_id, exc)
        finally:
            client.close()
    threading.Thread(target=work, name=f'semantic-index-{analysis_id}', daemon=True).start()


@router.post('/semantic-index/{analysis_id}')
def build_semantic_index(analysis_id: str, model: Optional[str] = None) -> Any:
    """(Re)build the local embedding index of an analysis in the background."""
    _index_in_background(analysis_id, model)
    return {'started': True}


@router.get('/semantic-index/{analysis_id}')
def semantic_index_status(analysis_id: str, model: Optional[str] = None) -> Any:
    """{state: building | ready | none, done, total}"""
    from app.services import embedding_service
    client = Neo4jClient()
    try:
        return embedding_service.index_status(analysis_id, model or embedding_service.default_model(), client)
    finally:
        client.close()


@router.post('/onboarding-chat/{analysis_id}')
def onboarding_chat(analysis_id: str, payload: dict, request: Request,
                    user: Optional[dict] = Depends(get_optional_user)) -> Any:
    """Answer a question about the repository with Claude, grounded in its code.

    Body: {"question": str, "repoName": str?, "history": [{"role", "content"}]?}
    Returns {"configured": false, ...} when no Anthropic API key is set.
    """
    from app.services.onboarding_chat_service import OnboardingChatService, api_configured
    question = (payload.get('question') or '').strip()
    if not question:
        raise HTTPException(status_code=400, detail='Ask a question.')
    if len(question) > 2000:
        raise HTTPException(status_code=400, detail='Question is too long (2,000 characters max).')
    if not api_configured():
        return {'configured': False,
                'message': 'The onboarding chat needs an Anthropic API key. Add ANTHROPIC_API_KEY to backend/.env '
                           '(see backend/.env.example) and restart the backend.'}
    # Each question is a paid model call: same per-user / per-IP limits as analyses, scaled up.
    key = f"chat:user:{user['id']}" if user else f"chat:ip:{_client_ip(request)}"
    allowed, retry_after = analysis_rate_limiter.hit(key, settings.chat_rate_limit, settings.rate_limit_window_s)
    if not allowed:
        raise HTTPException(status_code=429, detail='Too many questions. Please try again later.',
                            headers={'Retry-After': str(retry_after)})

    import anthropic
    client = None
    try:
        client = Neo4jClient()
        if not client.test_connection():
            raise HTTPException(status_code=503, detail='Graph database unavailable')
        if not _analysis_exists(client, analysis_id):
            raise HTTPException(status_code=404, detail='Analysis not found')
        svc = OnboardingChatService(client, anthropic.Anthropic())
        history = payload.get('history') if isinstance(payload.get('history'), list) else []
        result = svc.answer(analysis_id, str(payload.get('repoName') or 'this repository'), question, history)
        return {'configured': True, **result}
    except HTTPException:
        raise
    except anthropic.AuthenticationError:
        return {'configured': False,
                'message': 'The Anthropic API key in backend/.env was rejected. Check it and restart the backend.'}
    except anthropic.RateLimitError:
        raise HTTPException(status_code=429, detail='The AI service is busy. Try again in a minute.')
    except anthropic.APIStatusError as exc:
        logger.error('onboarding chat: Anthropic API error %s', exc.status_code)
        raise HTTPException(status_code=502, detail='The AI service returned an error. Try again.')
    except anthropic.APIConnectionError:
        raise HTTPException(status_code=503, detail='Could not reach the AI service.')
    finally:
        if client is not None:
            client.close()


@router.get('/repository-summary-real/{analysis_id}', response_model=RepositorySummaryReal)
def repository_summary_real(analysis_id: str) -> RepositorySummaryReal:
    """Return comprehensive repository architecture analysis using Neo4j.

    An unknown analysis returns 404 and an unreachable graph database 503.
    """
    client = None
    try:
        client = Neo4jClient()
        if not client.test_connection():
            raise HTTPException(status_code=503, detail='Graph database unavailable')

        svc = RepositoryArchitectService(client=client)
        result = svc.analyze_repository(analysis_id)
        if result:
            return RepositorySummaryReal(**result)
        if not _analysis_exists(client, analysis_id):
            raise HTTPException(status_code=404, detail='Analysis not found')
        raise HTTPException(status_code=500, detail='Could not build a summary for this analysis')
    except HTTPException:
        raise
    except Exception as exc:
        logger.error('repository summary real failed: %s', exc)
        raise HTTPException(status_code=503, detail='Graph database unavailable')
    finally:
        if client is not None:
            client.close()


@router.delete('/analyses/{analysis_id}')
def delete_analysis(analysis_id: str, user: dict = Depends(get_current_user)) -> Any:
    """Delete an analysis and everything stored for it (graph, embeddings,
    cached source, activity). Only the account that ran the analysis may delete it."""
    if not user_store.owns_analysis(user['id'], analysis_id):
        raise HTTPException(status_code=404, detail='Analysis not found in your repositories')
    from app.services.analysis_cleanup import delete_analysis as _delete
    client = None
    try:
        client = Neo4jClient()
        if not client.test_connection():
            raise HTTPException(status_code=503, detail='Graph database unavailable')
        report = _delete(client, analysis_id)
    finally:
        if client is not None:
            client.close()
    user_store.remove_analysis(user['id'], analysis_id)
    return {'deleted': True, **report}


@router.get('/repositories/{analysis_id}/commits')
def get_repository_commits(
    analysis_id: str,
    q: Optional[str] = None,
    author: Optional[str] = None,
    commit_hash: Optional[str] = Query(None, alias="hash"),
    limit: int = 50,
    offset: int = 0
):
    from fastapi.params import Query as QueryParam
    if isinstance(commit_hash, QueryParam):
        commit_hash = None

    try:
        client = Neo4jClient()
        if not client.test_connection():
            raise HTTPException(status_code=503, detail="Neo4j connection unavailable")
        
        graph_svc = GraphService(client=client)
        commits_data = graph_svc.get_commits_for_analysis(
            analysis_id=analysis_id,
            q=q,
            author=author,
            commit_hash=commit_hash,
            limit=limit,
            offset=offset
        )
        client.close()
        return commits_data
    except Exception as e:
        logger.error(f"Error fetching commits for analysis {analysis_id}: {e}")
        return {"source": "unavailable", "commits": [], "total": 0, "has_more": False}


@router.get('/repository-activity/{analysis_id}', response_model=RepositoryActivityResponse)
def repository_activity(analysis_id: str) -> RepositoryActivityResponse:
    """
    Return Git metadata (commits, contributors, file ownership) for a given analysis.

    Data is populated when the repo is analysed via POST /analyze-repo.
    Returns source='unavailable' if no git metadata was captured (e.g. shallow clone
    or the analysisId pre-dates this feature).
    """
    from app.services.git_metadata_service import get_git_metadata_debug_info
    debug_info = get_git_metadata_debug_info(analysis_id)
    
    meta = get_git_metadata(analysis_id)
    source = meta.get('source') if meta else 'unavailable'
    
    logger.info(
        "[DEBUG-ACTIVITY] requested_id=%s, in_memory=%s, on_disk=%s, path_checked=%s, source_returned=%s",
        analysis_id, debug_info["in_memory"], debug_info["on_disk"], debug_info["file_path"], source
    )

    if not meta or meta.get('source') == 'unavailable':
        return RepositoryActivityResponse(
            source='unavailable',
            overview=None,
            recentCommits=[],
            contributors=[],
        )

    try:
        overview_raw = meta.get('overview', {})
        overview = None
        if overview_raw:
            from app.models.schemas import RepositoryOverview
            overview = RepositoryOverview(**overview_raw)

        from app.models.schemas import RecentCommit, Contributor, FileTouched
        recent_commits = [
            RecentCommit(**c) for c in meta.get('recentCommits', [])
        ]
        contributors = []
        for c in meta.get('contributors', []):
            files_touched = [
                FileTouched(**f) for f in c.get('filesTouched', [])
            ]
            contributors.append(
                Contributor(
                    name=c['name'],
                    email=c['email'],
                    commitCount=c['commitCount'],
                    lastActiveDate=c['lastActiveDate'],
                    filesTouched=files_touched,
                    primaryAreas=c.get('primaryAreas', []),
                )
            )

        return RepositoryActivityResponse(
            source='git',
            overview=overview,
            recentCommits=recent_commits,
            contributors=contributors,
        )
    except Exception as exc:
        logger.error('[repository-activity] serialisation error: %s', exc)
        raise HTTPException(status_code=500, detail=str(exc))

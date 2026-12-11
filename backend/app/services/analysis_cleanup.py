"""Delete everything RepoMind stored for one analysis.

Removes the graph (files, symbols, commits, code units with their
embeddings, the repository node), the cached explorer graph, the git activity
file, in-memory search indexes, and this analysis's reference to the source
snapshot (the snapshot itself is deleted when no other analysis uses it).
"""
from __future__ import annotations

import logging
from typing import Any, Dict

logger = logging.getLogger(__name__)

_LABELS = ("CodeUnit", "Function", "Class", "Import", "Commit", "File", "Repository")
_BATCH = 10_000


def delete_analysis(client, analysis_id: str) -> Dict[str, Any]:
    from app.core.config import settings
    from app.services.source_cache import default_cache

    report: Dict[str, Any] = {"analysis_id": analysis_id, "nodes_deleted": 0}
    rows = client.run_query(
        "MATCH (r:Repository {id: $rid}) RETURN r.source_snapshot AS snap",
        {"rid": f"repo:{analysis_id}"},
    )
    snapshot = rows[0]["snap"] if rows else None

    # Graph, label by label and in batches so large repositories don't need one huge transaction
    for label in _LABELS:
        while True:
            res = client.run_write_query(
                f"MATCH (n:{label} {{analysis_id: $aid}}) WITH n LIMIT $batch DETACH DELETE n RETURN count(*) AS n",
                {"aid": analysis_id, "batch": _BATCH},
            )
            n = res[0]["n"] if res else 0
            report["nodes_deleted"] += n
            if n < _BATCH:
                break

    # Cached explorer graph
    for cached in (settings.storage_dir / "graph_cache").glob(f"{analysis_id}-*.json.gz"):
        cached.unlink(missing_ok=True)

    # Git activity (memory + disk)
    try:
        from app.services import git_metadata_service as gm
        gm._GIT_METADATA_STORE.pop(analysis_id, None)
        (gm.ACTIVITY_DIR / f"{analysis_id}.json").unlink(missing_ok=True)
    except Exception as exc:
        logger.warning("activity cleanup failed for %s: %s", analysis_id, exc)

    # In-memory search indexes
    try:
        from app.services.code_search_service import CodeSearchService
        with CodeSearchService._lock:
            CodeSearchService._cache.pop(analysis_id, None)
    except Exception:
        pass
    try:
        from app.services import embedding_service
        embedding_service.forget_analysis(analysis_id)
    except Exception:
        pass

    # Source snapshot reference
    if snapshot:
        report["snapshot"] = snapshot
        report["snapshot_deleted"] = default_cache().release(snapshot, analysis_id)
    logger.info("[delete-analysis] %s", report)
    return report

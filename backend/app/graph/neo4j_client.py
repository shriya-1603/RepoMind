"""Neo4j client – thin wrapper around the official neo4j Python driver."""

import logging
import os
import threading
import time
from typing import Any, Dict, List, Optional

from neo4j import GraphDatabase, Driver, Query, exceptions as neo4j_exc

from app.core.config import settings

logger = logging.getLogger(__name__)


class Neo4jClient:
    """
    Manages a connection to a Neo4j instance.

    Configuration is read from the following environment variables:
        NEO4J_URI       – bolt / neo4j URI  (default: bolt://localhost:7687)
        NEO4J_USERNAME  – database username (default: neo4j)
        NEO4J_PASSWORD  – database password (default: password)
    """

    # One driver (and its connection pool) is shared by every Neo4jClient in
    # the process. Creating a driver per request costs a TCP + auth handshake
    # and churns connections under load; the driver is thread-safe and meant
    # to be long-lived.
    _shared_driver: Optional[Driver] = None
    _driver_lock = threading.Lock()
    _healthy_until: float = 0.0

    def __init__(self) -> None:
        self._driver: Driver = self._get_shared_driver()

    @classmethod
    def _get_shared_driver(cls) -> Driver:
        if cls._shared_driver is not None:
            return cls._shared_driver
        with cls._driver_lock:
            if cls._shared_driver is None:
                uri = os.getenv("NEO4J_URI", "bolt://localhost:7687")
                username = os.getenv("NEO4J_USERNAME", "neo4j")
                password = os.getenv("NEO4J_PASSWORD", "password")
                try:
                    cls._shared_driver = GraphDatabase.driver(
                        uri,
                        auth=(username, password),
                        max_connection_pool_size=settings.neo4j_max_pool_size,
                    )
                    logger.info("Neo4j driver created for URI: %s", uri)
                except neo4j_exc.ConfigurationError as exc:
                    logger.error("Invalid Neo4j configuration: %s", exc)
                    raise
                except Exception as exc:
                    logger.error("Failed to create Neo4j driver: %s", exc)
                    raise
            return cls._shared_driver

    @classmethod
    def shutdown(cls) -> None:
        """Close the shared driver. Call once, when the process exits."""
        with cls._driver_lock:
            if cls._shared_driver is not None:
                try:
                    cls._shared_driver.close()
                    logger.info("Neo4j driver closed.")
                except Exception as exc:
                    logger.warning("Error while closing Neo4j driver: %s", exc)
                cls._shared_driver = None
                cls._healthy_until = 0.0

    # ------------------------------------------------------------------
    # Public helpers
    # ------------------------------------------------------------------

    def test_connection(self) -> bool:
        """
        Verify that the database is reachable.

        A success is trusted for ``NEO4J_HEALTH_TTL_S`` seconds so that normal
        requests do not pay an extra round trip; a failure is never cached.

        Returns:
            True if the server responds, False otherwise.
        """
        if time.monotonic() < Neo4jClient._healthy_until:
            return True
        try:
            self._driver.verify_connectivity()
            Neo4jClient._healthy_until = time.monotonic() + settings.neo4j_health_ttl_s
            return True
        except neo4j_exc.ServiceUnavailable as exc:
            logger.error("Neo4j is unavailable: %s", exc)
        except neo4j_exc.AuthError as exc:
            logger.error("Neo4j authentication failed: %s", exc)
        except Exception as exc:
            logger.error("Neo4j connection test failed: %s", exc)
        Neo4jClient._healthy_until = 0.0
        return False

    def close(self) -> None:
        """
        Release this client. The driver is shared by the whole process, so
        this does not close it; ``Neo4jClient.shutdown()`` does, at exit.
        """
        return None

    # ------------------------------------------------------------------
    # Query execution helpers
    # ------------------------------------------------------------------

    def run_query(
        self,
        query: str,
        parameters: Optional[Dict[str, Any]] = None,
        database: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> List[Dict[str, Any]]:
        """
        Execute a Cypher query and return the results as a list of dicts.

        ``timeout`` (seconds), when given, makes Neo4j abort the transaction
        if it runs longer, so one runaway query cannot hang a request.

        Args:
            query:      Cypher query string.
            parameters: Optional dict of query parameters.
            database:   Target database name (None → driver default).

        Returns:
            List of records represented as plain dicts.

        Raises:
            RuntimeError: On any Neo4j or driver error.
        """
        params = parameters or {}
        try:
            with self._driver.session(database=database) as session:
                q = Query(query, timeout=timeout) if timeout else query
                result = session.run(q, params)
                return [record.data() for record in result]
        except (
            neo4j_exc.CypherSyntaxError,
            neo4j_exc.CypherTypeError,
        ) as exc:
            logger.error("Cypher error – %s\nQuery: %s", exc, query)
            raise RuntimeError(f"Cypher error: {exc}") from exc
        except neo4j_exc.ServiceUnavailable as exc:
            logger.error("Neo4j service unavailable: %s", exc)
            raise RuntimeError(f"Neo4j service unavailable: {exc}") from exc
        except Exception as exc:
            logger.error("Unexpected Neo4j error: %s", exc)
            raise RuntimeError(f"Neo4j error: {exc}") from exc

    def run_write_query(
        self,
        query: str,
        parameters: Optional[Dict[str, Any]] = None,
        database: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Execute a Cypher write query inside an explicit write transaction.

        Prefer this over run_query for all CREATE / MERGE / DELETE statements
        so that the driver can handle retries correctly on clustered setups.
        """
        params = parameters or {}
        try:
            with self._driver.session(database=database) as session:
                result = session.execute_write(
                    lambda tx: list(tx.run(query, params))
                )
                return [record.data() for record in result]
        except (
            neo4j_exc.CypherSyntaxError,
            neo4j_exc.CypherTypeError,
        ) as exc:
            logger.error("Cypher write error – %s\nQuery: %s", exc, query)
            raise RuntimeError(f"Cypher write error: {exc}") from exc
        except neo4j_exc.ServiceUnavailable as exc:
            logger.error("Neo4j service unavailable during write: %s", exc)
            raise RuntimeError(f"Neo4j service unavailable: {exc}") from exc
        except Exception as exc:
            logger.error("Unexpected Neo4j write error: %s", exc)
            raise RuntimeError(f"Neo4j write error: {exc}") from exc


# ---------------------------------------------------------------------------
# Module-level singleton (lazy initialised)
# ---------------------------------------------------------------------------

_client: Optional[Neo4jClient] = None


def get_neo4j_client() -> Neo4jClient:
    """Return the module-level Neo4j client, creating it on first call."""
    global _client
    if _client is None:
        _client = Neo4jClient()
    return _client


def close_neo4j_client() -> None:
    """Close and discard the module-level Neo4j client."""
    global _client
    if _client is not None:
        _client = None
    Neo4jClient.shutdown()

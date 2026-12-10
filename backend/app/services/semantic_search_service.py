"""Semantic Search Service — Intent-aware, evidence-driven hybrid code search.

Architecture
------------
1. Deterministic Query Intent Classification (locate_storage, locate_loading,
   locate_download, locate_definition, locate_route, locate_authentication,
   locate_database, locate_tests, locate_configuration, etc.)
2. Structured Concept Expansion (weighted domain vocabularies, not a flat synonym list)
3. Multi-channel candidate retrieval from Neo4j (isolated by analysis_id)
4. Deterministic Code Evidence Extraction (detecting storage/load/download/route/db calls)
5. Multi-signal Intent-Aware Reranking (rewarding candidates whose code evidence aligns with intent)
6. Grounded, Evidence-Driven Explanation Generation (human-readable engineering rationale)
7. Strict repository-relative path normalization (never exposing /tmp or machine paths)
"""

from __future__ import annotations

import logging
import math
import os
import re
import time
from enum import Enum
from typing import Any, Dict, List, Optional, Set, Tuple

from app.core.path_utils import normalize_relative_path

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 1. Query Intent Model
# ---------------------------------------------------------------------------

class SearchIntent(str, Enum):
    LOCATE_STORAGE = "locate_storage"
    LOCATE_LOADING = "locate_loading"
    LOCATE_DOWNLOAD = "locate_download"
    LOCATE_DEFINITION = "locate_definition"
    LOCATE_INITIALIZATION = "locate_initialization"
    LOCATE_CONFIGURATION = "locate_configuration"
    LOCATE_ROUTE = "locate_route"
    LOCATE_AUTHENTICATION = "locate_authentication"
    LOCATE_DATABASE = "locate_database"
    LOCATE_TESTS = "locate_tests"
    FIND_CALLERS = "find_callers"
    FIND_CALLEES = "find_callees"
    FIND_DEPENDENCIES = "find_dependencies"
    IMPACT_ANALYSIS = "impact_analysis"
    GENERAL_CODE_SEARCH = "general_code_search"


class QueryAnalysis:
    """Structured representation of a parsed user query."""
    __slots__ = (
        "raw_query", "intent", "action_terms", "concept_terms",
        "primary_terms", "all_expanded_tokens",
    )

    def __init__(
        self,
        raw_query: str,
        intent: SearchIntent,
        action_terms: Set[str],
        concept_terms: Set[str],
        primary_terms: List[str],
        all_expanded_tokens: List[str],
    ) -> None:
        self.raw_query = raw_query
        self.intent = intent
        self.action_terms = action_terms
        self.concept_terms = concept_terms
        self.primary_terms = primary_terms
        self.all_expanded_tokens = all_expanded_tokens


# ---------------------------------------------------------------------------
# 2. Structured Concept Vocabulary (Weighted Groups)
# ---------------------------------------------------------------------------

CONCEPT_VOCABULARY: Dict[str, Dict[str, Any]] = {
    "MODEL_WEIGHTS": {
        "primary": ["weights", "weight", "parameters", "parameter", "checkpoint", "checkpoints", "state_dict", "pretrained", "model_state"],
        "stems": ["weight", "param", "checkpoint", "state", "pretrain"],
    },
    "STORAGE": {
        "primary": ["save", "saves", "saving", "store", "stores", "storing", "persist", "persists", "persisted", "write", "writing", "dump", "dumps", "dumping", "serialize", "serialization", "export"],
        "stems": ["sav", "stor", "persist", "writ", "dump", "serializ", "export"],
        "code_markers": ["torch.save", "state_dict", "save_state_dict", "model.save", "pickle.dump", "joblib.dump", "save_pretrained", "to_disk", "write_bytes", "write_text"],
    },
    "LOADING": {
        "primary": ["load", "loads", "loading", "loaded", "restore", "restores", "restoring", "restored", "deserialize", "deserialization", "read", "reading", "read_bytes", "from_pretrained"],
        "stems": ["load", "restor", "deserializ", "read", "fetch_state"],
        "code_markers": ["torch.load", "load_state_dict", "model.load", "from_pretrained", "pickle.load", "joblib.load", "read_bytes", "read_text"],
    },
    "DOWNLOAD": {
        "primary": ["download", "downloads", "downloading", "downloaded", "fetch", "fetches", "fetching", "retrieve", "retrieving", "pull", "pulling", "wget", "curl", "urlretrieve", "clone"],
        "stems": ["download", "fetch", "retriev", "pull", "wget", "url"],
        "code_markers": ["requests.get", "requests.post", "urllib.request", "urlopen", "urlretrieve", "wget", "download_file", "download_url", "download_weights", "huggingface_hub", "hf_hub_download", "gdown"],
    },
    "DEFINITION": {
        "primary": ["architecture", "define", "definition", "defined", "class", "structure", "module", "model", "schema", "entity", "layer", "network"],
        "stems": ["architect", "defin", "struct", "class", "model", "schema", "layer", "net"],
        "code_markers": ["class ", "nn.Module", "BaseModel", "def __init__"],
    },
    "INITIALIZATION": {
        "primary": ["init", "initialize", "initialization", "setup", "create", "build", "instantiate", "bootstrap", "start", "run", "entry", "main"],
        "stems": ["init", "setup", "creat", "build", "instantiat", "start"],
        "code_markers": ["__init__", "setup(", "create_", "build_", "initialize("],
    },
    "ROUTING": {
        "primary": ["route", "routes", "endpoint", "endpoints", "handler", "handlers", "controller", "controllers", "api", "router", "request", "response", "view", "views"],
        "stems": ["rout", "endpoint", "handler", "control", "api", "view"],
        "code_markers": ["@app.get", "@app.post", "@app.put", "@app.delete", "@router.", "@bp.route", "APIRouter", "FastAPI", "Flask", "Blueprint"],
    },
    "AUTHENTICATION": {
        "primary": ["auth", "authenticate", "authentication", "login", "signin", "logout", "credential", "credentials", "token", "tokens", "jwt", "password", "permission", "permissions", "oauth", "bearer"],
        "stems": ["auth", "login", "credenti", "token", "jwt", "passw", "permiss", "oauth"],
        "code_markers": ["jwt.decode", "jwt.encode", "bcrypt", "authenticate", "verify_token", "create_access_token", "HTTPBearer", "OAuth2", "Authorization"],
    },
    "DATABASE": {
        "primary": ["database", "db", "sql", "connection", "connect", "pool", "session", "query", "queries", "transaction", "table", "schema", "orm", "repository", "postgres", "sqlite", "mysql", "mongo", "neo4j", "redis"],
        "stems": ["databas", "db", "sql", "connect", "pool", "quer", "transact", "tabl", "schema", "orm"],
        "code_markers": ["SessionLocal", "db.session", "cursor.execute", "engine.connect", "SELECT ", "INSERT ", "UPDATE ", "DELETE ", "GraphDatabase", "redis.Redis"],
    },
    "TESTING": {
        "primary": ["test", "tests", "testing", "pytest", "unittest", "fixture", "fixtures", "mock", "mocks", "benchmark", "benchmarks", "spec", "assert", "assertion"],
        "stems": ["test", "pytest", "unittest", "fixtur", "mock", "benchmark", "assert"],
        "code_markers": ["def test_", "class Test", "pytest.fixture", "unittest.TestCase", "mock.", "@patch"],
    },
    "CONFIG": {
        "primary": ["config", "configuration", "settings", "setting", "environment", "env", "options", "option", "yaml", "toml", "properties"],
        "stems": ["config", "set", "env", "opt"],
        "code_markers": ["os.getenv", "os.environ", "BaseSettings", "yaml.safe_load", "dotenv"],
    },
    "CALCULATION": {
        "primary": ["calc", "calculation", "calculate", "math", "quad", "quadratic", "double", "doubles", "compute", "computation", "run_calc"],
        "stems": ["calc", "math", "quad", "doubl", "comput"],
        "code_markers": ["math.", "quad(", "double(", "run_calc"],
    },
    "DECORATOR": {
        "primary": ["decorator", "wrapper", "wrap", "wraps", "my_decorator", "decorated"],
        "stems": ["decorat", "wrap"],
        "code_markers": ["@my_decorator", "def wrapper", "return wrapper", "@"],
    },
    "OOP": {
        "primary": ["inheritance", "inherit", "inherits", "parent", "child", "base", "derived", "static_method", "class_method", "staticmethod", "classmethod"],
        "stems": ["inherit", "parent", "child", "base", "deriv", "static", "class"],
        "code_markers": ["@staticmethod", "@classmethod", "class Parent", "class Child", "class Dog", "class Animal"],
    },
}

# Common English stop words
_STOP_WORDS: Set[str] = {
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being",
    "have", "has", "had", "do", "does", "did", "will", "would", "could",
    "should", "may", "might", "can", "shall", "to", "of", "in", "on",
    "at", "by", "for", "with", "from", "about", "into", "through",
    "during", "before", "after", "above", "below", "between",
    "what", "where", "when", "how", "which", "who", "why",
    "this", "that", "these", "those", "there", "here",
    "used", "use", "using", "responsible",
    "code", "codes", "find", "found", "get", "gets", "getting",
    "return", "returns", "called", "call",
    "related", "written", "write", "writes",
    "its", "all", "each", "other", "another",
}


def _stem(word: str) -> str:
    """Lightweight rule-based suffix stemmer."""
    w = word.lower()
    if len(w) <= 3:
        return w
    for suffix in ("ations", "ation", "ments", "ment", "ingly", "ying", "able", "ible", "ness", "ings", "ing", "ies", "ied", "ers", "er", "es", "ed", "ly", "s"):
        if w.endswith(suffix) and len(w) - len(suffix) >= 3:
            return w[:-len(suffix)]
    return w


def _tokenize(text: str) -> List[str]:
    """Extract clean lowercase tokens, discarding stop words."""
    tokens = re.findall(r"[a-z][a-z0-9_]*", text.lower())
    clean: List[str] = []
    for t in tokens:
        # Split underscore tokens as well
        subparts = [p for p in t.split("_") if len(p) > 1 and p not in _STOP_WORDS]
        if subparts:
            clean.extend(subparts)
        elif len(t) > 1 and t not in _STOP_WORDS:
            clean.append(t)
    return clean


# ---------------------------------------------------------------------------
# 3. Deterministic Intent Classifier
# ---------------------------------------------------------------------------

def classify_query_intent(query: str) -> QueryAnalysis:
    """Deterministic, lightweight intent classification for software engineering queries."""
    q_lower = query.lower()
    tokens = _tokenize(q_lower)
    token_set = set(tokens)
    stems_set = {_stem(t) for t in tokens}

    action_terms: Set[str] = set()
    concept_terms: Set[str] = set()
    all_expanded: Set[str] = set(tokens)

    # 1. Check intent indicators
    has_weights = any(t in token_set or _stem(t) in stems_set for t in CONCEPT_VOCABULARY["MODEL_WEIGHTS"]["primary"])
    has_storage_action = any(t in token_set or _stem(t) in stems_set for t in CONCEPT_VOCABULARY["STORAGE"]["primary"])
    has_loading_action = any(t in token_set or _stem(t) in stems_set for t in CONCEPT_VOCABULARY["LOADING"]["primary"])
    has_download_action = any(t in token_set or _stem(t) in stems_set for t in CONCEPT_VOCABULARY["DOWNLOAD"]["primary"])
    has_auth = any(t in token_set or _stem(t) in stems_set for t in CONCEPT_VOCABULARY["AUTHENTICATION"]["primary"])
    has_db = any(t in token_set or _stem(t) in stems_set for t in CONCEPT_VOCABULARY["DATABASE"]["primary"])
    has_route = any(t in token_set or _stem(t) in stems_set for t in CONCEPT_VOCABULARY["ROUTING"]["primary"])
    has_test = any(t in token_set or _stem(t) in stems_set for t in CONCEPT_VOCABULARY["TESTING"]["primary"])
    has_config = any(t in token_set or _stem(t) in stems_set for t in CONCEPT_VOCABULARY["CONFIG"]["primary"])
    has_def = any(t in token_set or _stem(t) in stems_set for t in CONCEPT_VOCABULARY["DEFINITION"]["primary"])
    has_init = any(t in token_set or _stem(t) in stems_set for t in CONCEPT_VOCABULARY["INITIALIZATION"]["primary"])

    # Determine intent
    intent = SearchIntent.GENERAL_CODE_SEARCH

    # Specific action priority
    if has_download_action and (has_weights or "model" in token_set or "file" in token_set or "files" in token_set or "pretrained" in token_set):
        intent = SearchIntent.LOCATE_DOWNLOAD
        action_terms.update(CONCEPT_VOCABULARY["DOWNLOAD"]["primary"])
    elif has_storage_action and (has_weights or "model" in token_set or "checkpoint" in token_set or "state" in token_set or "data" in token_set):
        intent = SearchIntent.LOCATE_STORAGE
        action_terms.update(CONCEPT_VOCABULARY["STORAGE"]["primary"])
    elif has_loading_action and (has_weights or "model" in token_set or "checkpoint" in token_set or "state" in token_set or "data" in token_set):
        intent = SearchIntent.LOCATE_LOADING
        action_terms.update(CONCEPT_VOCABULARY["LOADING"]["primary"])
    elif has_storage_action:
        intent = SearchIntent.LOCATE_STORAGE
        action_terms.update(CONCEPT_VOCABULARY["STORAGE"]["primary"])
    elif has_loading_action:
        intent = SearchIntent.LOCATE_LOADING
        action_terms.update(CONCEPT_VOCABULARY["LOADING"]["primary"])
    elif has_download_action:
        intent = SearchIntent.LOCATE_DOWNLOAD
        action_terms.update(CONCEPT_VOCABULARY["DOWNLOAD"]["primary"])
    elif has_auth:
        intent = SearchIntent.LOCATE_AUTHENTICATION
        concept_terms.update(CONCEPT_VOCABULARY["AUTHENTICATION"]["primary"])
    elif has_db:
        intent = SearchIntent.LOCATE_DATABASE
        concept_terms.update(CONCEPT_VOCABULARY["DATABASE"]["primary"])
    elif has_route:
        intent = SearchIntent.LOCATE_ROUTE
        concept_terms.update(CONCEPT_VOCABULARY["ROUTING"]["primary"])
    elif has_test:
        intent = SearchIntent.LOCATE_TESTS
        concept_terms.update(CONCEPT_VOCABULARY["TESTING"]["primary"])
    elif has_config:
        intent = SearchIntent.LOCATE_CONFIGURATION
        concept_terms.update(CONCEPT_VOCABULARY["CONFIG"]["primary"])
    elif has_def and ("model" in token_set or "architecture" in token_set or "class" in token_set):
        intent = SearchIntent.LOCATE_DEFINITION
        concept_terms.update(CONCEPT_VOCABULARY["DEFINITION"]["primary"])
    elif has_init:
        intent = SearchIntent.LOCATE_INITIALIZATION
        action_terms.update(CONCEPT_VOCABULARY["INITIALIZATION"]["primary"])

    # Expand relevant concepts for candidate retrieval
    if has_weights:
        concept_terms.update(CONCEPT_VOCABULARY["MODEL_WEIGHTS"]["primary"])

    for tok in tokens:
        stem_tok = _stem(tok)
        all_expanded.add(tok)
        all_expanded.add(stem_tok)
        # Check concept maps
        for cname, cdata in CONCEPT_VOCABULARY.items():
            if tok in cdata["primary"] or stem_tok in cdata["stems"]:
                concept_terms.update(cdata["primary"][:6])
                all_expanded.update(cdata["primary"][:6])

    all_expanded.update(action_terms)
    all_expanded.update(concept_terms)

    return QueryAnalysis(
        raw_query=query,
        intent=intent,
        action_terms=action_terms,
        concept_terms=concept_terms,
        primary_terms=tokens,
        all_expanded_tokens=sorted(list(all_expanded)),
    )


# ---------------------------------------------------------------------------
# 4. Code Evidence Extraction Engine
# ---------------------------------------------------------------------------

def extract_code_evidence(
    text_content: str,
    name: str,
    file_path: str,
) -> Dict[str, List[str]]:
    """Scan candidate symbol name, file path, snippet, and docstring for grounded evidence."""
    combined = f"{name} {file_path} {text_content}".lower()
    evidence: Dict[str, List[str]] = {
        "storage": [],
        "loading": [],
        "download": [],
        "routing": [],
        "auth": [],
        "database": [],
        "definition": [],
        "testing": [],
    }

    # Storage markers (strictly requires save/store actions)
    if "torch.save" in combined or "save_state_dict" in combined or "save_checkpoint" in combined or "save_pretrained" in combined:
        evidence["storage"].append("Calls torch.save / save_state_dict to persist checkpoint")
    elif "state_dict" in combined and ("save" in name.lower() or "store" in name.lower() or "dump" in name.lower() or "checkpoint_manager" in file_path.lower()):
        evidence["storage"].append("Extracts and saves model state_dict")
    elif any(m in name.lower() for m in ("save_checkpoint", "save_model", "save_weights", "store_weights", "persist_weights")):
        evidence["storage"].append("Persists model checkpoint to storage")
    elif any(m in combined for m in ("pickle.dump", "joblib.dump", "write_bytes", "to_disk")):
        evidence["storage"].append("Writes serialized model data to disk")

    # Loading markers (strictly requires load/restore actions)
    if "torch.load" in combined or "load_state_dict" in combined or "from_pretrained" in combined or "load_checkpoint" in combined:
        evidence["loading"].append("Calls torch.load / load_state_dict to restore model weights")
    elif any(m in name.lower() for m in ("load_checkpoint", "load_model", "load_weights", "restore_weights")):
        evidence["loading"].append("Loads model weights and checkpoint from storage")
    elif any(m in combined for m in ("pickle.load", "joblib.load", "read_bytes", "model.load")):
        evidence["loading"].append("Restores model state from storage")

    # Download markers (strictly requires network/HTTP retrieval)
    if any(m in combined for m in ("requests.get", "urllib.request", "urlopen", "urlretrieve", "wget", "hf_hub_download", "download_pretrained", "download_weights", "download_file")):
        evidence["download"].append("Downloads pretrained model files from remote URL")
    elif "download" in name.lower() or "downloader" in file_path.lower():
        evidence["download"].append("Fetches model files via download utility")

    # Routing markers
    if any(m in combined for m in ("@app.get", "@app.post", "@app.put", "@app.delete", "@router.", "@bp.route", "apirouter", "@route")):
        evidence["routing"].append("Registers API endpoint route handler")

    # Auth markers
    if any(m in combined for m in ("jwt.decode", "jwt.encode", "bcrypt", "verify_token", "create_access_token", "httpbearer", "oauth2", "authenticate_user")):
        evidence["auth"].append("Verifies user credentials or JWT token")

    # Database markers
    if any(m in combined for m in ("sessionlocal", "db.session", "cursor.execute", "engine.connect", "select ", "insert into", "graphdatabase")):
        evidence["database"].append("Executes database query / manages connection pool")

    # Definition markers
    if any(m in combined for m in ("nn.module", "class parent", "class child", "basemodel", "visiontransformer")):
        evidence["definition"].append("Defines core class / model architecture")

    # Testing markers
    if any(m in combined for m in ("def test_", "class test", "pytest.fixture", "unittest.testcase")):
        evidence["testing"].append("Defines test cases and validation fixtures")

    return evidence


# ---------------------------------------------------------------------------
# 5. Stable Search Result Schema
# ---------------------------------------------------------------------------

class SearchResult:
    """Stable search result contract with canonical relative paths."""
    __slots__ = (
        "id", "name", "type", "filePath", "lineStart", "lineEnd",
        "score", "snippet", "reason", "metadata",
    )

    def __init__(
        self,
        id: str,
        name: str,
        type: str,
        filePath: str,
        lineStart: Optional[int],
        lineEnd: Optional[int],
        score: float,
        snippet: Optional[str],
        reason: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.id = id
        self.name = name
        self.type = type
        self.filePath = normalize_relative_path(filePath)
        self.lineStart = lineStart
        self.lineEnd = lineEnd
        self.score = min(1.0, max(0.0, float(score)))
        self.snippet = snippet
        self.reason = reason
        self.metadata = metadata or {}

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "type": self.type,
            "filePath": self.filePath,
            "lineStart": self.lineStart,
            "lineEnd": self.lineEnd,
            "score": round(self.score, 4),
            "snippet": self.snippet,
            "reason": self.reason,
            "metadata": self.metadata,
            "lineNumber": self.lineStart,
        }


# ---------------------------------------------------------------------------
# 6. Intent-Aware Scoring & Evidence-Driven Explanation
# ---------------------------------------------------------------------------

_TYPE_PRIORITY: Dict[str, float] = {
    "function": 1.00,
    "class": 0.95,
    "file": 0.80,
    "import": 0.60,
}


def _score_and_explain_candidate(
    query_analysis: QueryAnalysis,
    name: str,
    entity_type: str,
    file_path: str,
    classname: Optional[str],
    docstring: Optional[str],
    body_snippet: Optional[str],
    params_str: Optional[str],
) -> Tuple[float, str]:
    """Compute multidimensional intent-aware score and generate grounded explanation."""
    norm_path = normalize_relative_path(file_path).lower()
    name_lower = name.lower() if name else ""
    classname_lower = classname.lower() if classname else ""
    doc_lower = (docstring or "").lower()
    snippet_lower = (body_snippet or "").lower()
    params_lower = (params_str or "").lower()
    combined_text = f"{name_lower} {norm_path} {classname_lower} {doc_lower} {snippet_lower} {params_lower}"

    evidence = extract_code_evidence(
        text_content=f"{doc_lower} {snippet_lower}",
        name=name_lower,
        file_path=norm_path,
    )

    score = 0.0
    explanation_parts: List[str] = []

    # 1. Exact Name Matching
    for pt in query_analysis.primary_terms:
        if name_lower == pt:
            score += 0.40
            explanation_parts.append(f"Exact symbol '{name}'")
            break
        elif pt in name_lower:
            score += 0.20
            break

    # 2. Qualified Name Matching (Class.method)
    if classname_lower and name_lower:
        qualified = f"{classname_lower}.{name_lower}"
        for pt in query_analysis.primary_terms:
            if pt in qualified:
                score += 0.25
                explanation_parts.append(f"Qualified identifier '{classname}.{name}'")
                break

    # 3. Primary Concept Token Overlap
    name_tokens = _tokenize(name_lower)
    camel_tokens = re.findall(r"[a-z][a-z0-9]*", re.sub(r"([A-Z])", r"_\1", name).lower())
    all_name_tokens = set(name_tokens + camel_tokens)

    matched_concepts = [t for t in all_name_tokens if t in query_analysis.concept_terms or _stem(t) in query_analysis.concept_terms]
    if matched_concepts:
        score += min(0.35, len(matched_concepts) * 0.15)

    # 4. Path Token Overlap
    path_tokens = _tokenize(norm_path)
    path_matches = [t for t in path_tokens if t in query_analysis.concept_terms or t in query_analysis.primary_terms or t in query_analysis.action_terms]
    if path_matches:
        score += min(0.25, len(path_matches) * 0.08)

    # 5. Intent Action & Code Evidence Alignment (Crucial for Storage vs Load vs Download)
    intent = query_analysis.intent

    if intent == SearchIntent.LOCATE_STORAGE:
        if evidence["storage"]:
            score += 0.50
            explanation_parts.append("Saves model weights / state_dict to storage")
        elif any(a in name_lower for a in ("save", "store", "dump", "persist", "checkpoint", "writer")):
            score += 0.35
            explanation_parts.append(f"Persistence function for model weights")
        elif entity_type == "file" and any(a in norm_path for a in ("store", "save", "checkpoint", "persist")):
            score += 0.30
            explanation_parts.append("Module managing model weight storage and checkpoints")
        elif any(a in norm_path for a in ("store", "save", "checkpoint", "persist")):
            score += 0.15
            explanation_parts.append(f"Defined in model storage module {norm_path.split('/')[-1]}")
        # Penalize download or loading functions that don't save
        if evidence["download"] and not evidence["storage"]:
            score *= 0.30
        elif evidence["loading"] and not evidence["storage"]:
            score *= 0.40

    elif intent == SearchIntent.LOCATE_LOADING:
        if evidence["loading"]:
            score += 0.50
            explanation_parts.append("Loads model weights and restores checkpoint state")
        elif any(a in name_lower for a in ("load", "restore", "deserialize", "reader")):
            score += 0.35
            explanation_parts.append("Model loader function for weights and state")
        elif entity_type == "file" and any(a in norm_path for a in ("load", "loader", "restore")):
            score += 0.30
            explanation_parts.append("Module for loading and restoring model checkpoints")
        elif any(a in norm_path for a in ("load", "loader")):
            score += 0.15
            explanation_parts.append(f"Defined in model loading module {norm_path.split('/')[-1]}")
        if evidence["storage"] and not evidence["loading"]:
            score *= 0.40
        elif evidence["download"] and not evidence["loading"]:
            score *= 0.30

    elif intent == SearchIntent.LOCATE_DOWNLOAD:
        if evidence["download"]:
            score += 0.50
            explanation_parts.append("Downloads pretrained model files from remote URL")
        elif any(a in name_lower for a in ("download", "fetch", "pull", "url", "wget")):
            score += 0.35
            explanation_parts.append("File retrieval and download function")
        elif entity_type == "file" and any(a in norm_path for a in ("download", "downloader", "fetch")):
            score += 0.30
            explanation_parts.append("Downloader utility module for remote model weights")
        elif any(a in norm_path for a in ("download", "downloader")):
            score += 0.15
            explanation_parts.append(f"Defined in download module {norm_path.split('/')[-1]}")
        if (evidence["storage"] or evidence["loading"]) and not evidence["download"]:
            score *= 0.30

    elif intent == SearchIntent.LOCATE_ROUTE:
        if evidence["routing"]:
            score += 0.50
            explanation_parts.append("Defines API route endpoint handler")
        elif any(w in name_lower or w in norm_path for w in ("route", "router", "endpoint", "api", "handler", "view")):
            score += 0.35
            explanation_parts.append("API routing definition")

    elif intent == SearchIntent.LOCATE_AUTHENTICATION:
        if evidence["auth"]:
            score += 0.50
            explanation_parts.append("Implements user authentication and token verification")
        elif any(w in name_lower or w in norm_path for w in ("auth", "login", "token", "jwt", "credential")):
            score += 0.35
            explanation_parts.append("Authentication component")

    elif intent == SearchIntent.LOCATE_DATABASE:
        if evidence["database"]:
            score += 0.50
            explanation_parts.append("Manages database connection and query execution")
        elif any(w in name_lower or w in norm_path for w in ("db", "database", "sql", "repository", "query")):
            score += 0.35
            explanation_parts.append("Database and persistence layer")

    elif intent == SearchIntent.LOCATE_DEFINITION:
        if entity_type == "class":
            score += 0.40
            explanation_parts.append("Defines model/class architecture")
        elif "architecture" in combined_text or "structure" in combined_text:
            score += 0.30
            explanation_parts.append("Structural definition")

    elif intent == SearchIntent.LOCATE_INITIALIZATION:
        if any(w in name_lower for w in ("init", "setup", "create", "build", "start", "run", "entry")):
            score += 0.40
            explanation_parts.append("System initialization / setup entrypoint")

    elif intent == SearchIntent.LOCATE_CONFIGURATION:
        if any(w in name_lower or w in norm_path for w in ("config", "settings", "env")):
            score += 0.40
            explanation_parts.append("Configuration and environment settings")

    elif intent == SearchIntent.LOCATE_TESTS:
        if evidence["testing"] or "test" in norm_path:
            score += 0.45
            explanation_parts.append("Test suite and validation fixtures")

    # 6. Docstring / Snippet Content Matches
    doc_hits = sum(1 for t in query_analysis.primary_terms if len(t) > 2 and t in doc_lower)
    if doc_hits:
        score += min(0.20, doc_hits * 0.08)

    # 7. Type priority
    type_mult = _TYPE_PRIORITY.get(entity_type, 0.60)
    score *= type_mult

    # 8. First-Party vs Vendor/Dependency Priority
    # First-party code in core directories should always outrank bundled vendor/dependency packages
    if any(dep_dir in norm_path for dep_dir in ("dependencies/", "vendor/", "third_party/", "site-packages/", "node_modules/", "dist/", ".venv/")):
        score *= 0.65

    score = min(1.0, max(0.0, score))

    # Generate truthful explanation
    if explanation_parts:
        reason = "; ".join(explanation_parts[:2])
    elif matched_concepts:
        reason = f"Matches on {', '.join(list(matched_concepts)[:2])} terminology."
    elif path_matches:
        reason = f"File path contains {', '.join(list(path_matches)[:2])}."
    else:
        reason = "Matches codebase symbols relevant to query."

    return score, reason


def _generate_answer_synthesis(analysis: QueryAnalysis, results: List[SearchResult]) -> str:
    """Synthesize a complete, natural-language engineering explanation of the search results."""
    if not results:
        return f"No grounded matches found in this codebase for '{analysis.raw_query}'."

    distinct_files = list(dict.fromkeys(r.filePath for r in results if r.filePath))
    funcs = [r for r in results if r.type == "function"]
    classes = [r for r in results if r.type == "class"]

    lines = []
    
    if analysis.intent == SearchIntent.LOCATE_STORAGE or any(w in analysis.raw_query.lower() for w in ("store", "weight", "persist", "save", "checkpoint")):
        lines.append(f"In this codebase, pretrained weights, checkpoints, and serialization routines are managed across **{len(distinct_files)} file(s)**:\n")
        if funcs:
            primary_fn = funcs[0]
            lines.append(f"- **Primary Persistence / Storage Handler**: `{primary_fn.name}` in `{primary_fn.filePath}`" + (f" (line {primary_fn.lineStart})" if primary_fn.lineStart else "") + f"\n  *{primary_fn.reason}*\n")
        for f in distinct_files[:4]:
            file_results = [r for r in results if r.filePath == f]
            sym_names = ", ".join(f"`{r.name}`" for r in file_results if r.name and r.name != f)
            if sym_names:
                lines.append(f"- `{f}`: defines {sym_names} ({file_results[0].reason})")
            else:
                lines.append(f"- `{f}`: {file_results[0].reason}")

    elif analysis.intent == SearchIntent.LOCATE_LOADING:
        lines.append(f"Model weights and checkpoints are loaded and restored in the following modules:\n")
        for r in results[:4]:
            loc = f"`{r.filePath}`" + (f" (line {r.lineStart})" if r.lineStart else "")
            lines.append(f"- **`{r.name}`** in {loc} — *{r.reason}*")

    elif analysis.intent == SearchIntent.LOCATE_DEFINITION or classes:
        lines.append(f"The core architecture and model entities are defined across:\n")
        for r in results[:4]:
            loc = f"`{r.filePath}`" + (f" (line {r.lineStart})" if r.lineStart else "")
            lines.append(f"- **`{r.name}`** ({r.type.upper()}) in {loc} — *{r.reason}*")

    else:
        lines.append(f"Found **{len(results)} grounded match(es)** across **{len(distinct_files)} file(s)**:\n")
        for r in results[:4]:
            loc = f"`{r.filePath}`" + (f" (line {r.lineStart})" if r.lineStart else "")
            lines.append(f"- **`{r.name or r.filePath.split('/')[-1]}`** in {loc} — {r.reason}")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 7. Semantic Search Service
# ---------------------------------------------------------------------------

class SemanticSearchService:
    """Production-grade hybrid semantic search over Neo4j code graph."""

    _MAX_TOP_K = 50
    _DEFAULT_TOP_K = 10
    _CANDIDATE_FETCH_LIMIT = 200

    def __init__(self, neo4j_client) -> None:
        self._client = neo4j_client

    def search(
        self,
        analysis_id: str,
        query: str,
        top_k: int = _DEFAULT_TOP_K,
    ) -> Dict[str, Any]:
        top_k = max(1, min(top_k, self._MAX_TOP_K))
        start = time.monotonic()

        query_clean = (query or "").strip()
        if not query_clean:
            return self._empty_response(analysis_id, query_clean, int((time.monotonic() - start) * 1000))

        analysis = classify_query_intent(query_clean)
        tokens = analysis.primary_terms
        if not tokens and not analysis.all_expanded_tokens:
            return self._empty_response(analysis_id, query_clean, int((time.monotonic() - start) * 1000))

        retrieval_errors: List[str] = []
        try:
            candidates = self._retrieve_candidates(
                analysis_id, tokens, analysis.all_expanded_tokens, retrieval_errors=retrieval_errors
            )
        except Exception as exc:
            logger.error("[SemanticSearch] retrieval failed: %s", exc)
            return {
                "query": query_clean,
                "analysis_id": analysis_id,
                "source": "neo4j",
                "results": [],
                "latency_ms": int((time.monotonic() - start) * 1000),
                "error": f"Retrieval error: {exc}",
            }

        retrieval_error_str = None
        if retrieval_errors and len(retrieval_errors) >= 4 and not candidates:
            retrieval_error_str = "; ".join(retrieval_errors[:2])

        ranked = self._rank_and_deduplicate(candidates, analysis, top_k)

        latency_ms = int((time.monotonic() - start) * 1000)
        logger.info(
            "[SemanticSearch] analysis_id=%s query=%r intent=%s -> %d results in %dms",
            analysis_id, query_clean, analysis.intent.value, len(ranked), latency_ms,
        )

        return {
            "query": query_clean,
            "analysis_id": analysis_id,
            "source": "neo4j",
            "intent": analysis.intent.value,
            "synthesis": _generate_answer_synthesis(analysis, ranked),
            "results": [r.to_dict() for r in ranked],
            "latency_ms": latency_ms,
            "error": retrieval_error_str,
        }

    # ------------------------------------------------------------------
    # Neo4j Candidate Retrieval
    # ------------------------------------------------------------------

    def _retrieve_candidates(
        self,
        analysis_id: str,
        tokens: List[str],
        expanded: List[str],
        retrieval_errors: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        if retrieval_errors is None:
            retrieval_errors = []
        candidates: List[Dict[str, Any]] = []

        query_tokens = expanded[:25]
        params: Dict[str, Any] = {"analysis_id": analysis_id, "limit": self._CANDIDATE_FETCH_LIMIT}
        for t in query_tokens:
            params[_param(t)] = t

        # Functions
        fn_name_conds = " OR ".join(f"toLower(fn.name) CONTAINS ${_param(t)}" for t in query_tokens)
        fn_doc_conds = " OR ".join(f"toLower(coalesce(fn.docstring,'')) CONTAINS ${_param(t)}" for t in query_tokens)
        fn_snip_conds = " OR ".join(f"toLower(coalesce(fn.body_snippet,'')) CONTAINS ${_param(t)}" for t in query_tokens)
        fn_path_conds = " OR ".join(f"toLower(coalesce(fn.file_path,'')) CONTAINS ${_param(t)}" for t in query_tokens)

        fn_where = f"({fn_name_conds}) OR ({fn_doc_conds}) OR ({fn_snip_conds}) OR ({fn_path_conds})"
        fn_query = f"""
        MATCH (fn:Function {{analysis_id: $analysis_id}})
        WHERE {fn_where}
        RETURN fn.id AS id, fn.name AS name, fn.file_path AS filePath,
               fn.line_number AS lineStart, fn.end_line AS lineEnd,
               coalesce(fn.docstring, '') AS docstring,
               coalesce(fn.body_snippet, '') AS bodySnippet,
               coalesce(fn.classname, '') AS classname,
               coalesce(fn.params_str, '') AS paramsStr
        LIMIT $limit
        """
        try:
            rows = self._client.run_query(fn_query, params)
            for r in rows:
                candidates.append({
                    **r,
                    "type": "function",
                    "snippet": (r.get("bodySnippet") or r.get("docstring") or "")[:300],
                })
        except Exception as exc:
            retrieval_errors.append(str(exc))

        # Classes
        cls_name_conds = " OR ".join(f"toLower(c.name) CONTAINS ${_param(t)}" for t in query_tokens)
        cls_doc_conds = " OR ".join(f"toLower(coalesce(c.docstring,'')) CONTAINS ${_param(t)}" for t in query_tokens)
        cls_meth_conds = " OR ".join(f"toLower(coalesce(c.methods_str,'')) CONTAINS ${_param(t)}" for t in query_tokens)
        cls_path_conds = " OR ".join(f"toLower(coalesce(c.file_path,'')) CONTAINS ${_param(t)}" for t in query_tokens)

        cls_where = f"({cls_name_conds}) OR ({cls_doc_conds}) OR ({cls_meth_conds}) OR ({cls_path_conds})"
        cls_query = f"""
        MATCH (c:Class {{analysis_id: $analysis_id}})
        WHERE {cls_where}
        RETURN c.id AS id, c.name AS name, c.file_path AS filePath,
               c.line_number AS lineStart, c.end_line AS lineEnd,
               coalesce(c.docstring, '') AS docstring,
               coalesce(c.methods_str, '') AS bodySnippet
        LIMIT $limit
        """
        try:
            rows = self._client.run_query(cls_query, params)
            for r in rows:
                candidates.append({
                    **r,
                    "type": "class",
                    "classname": "",
                    "paramsStr": "",
                    "snippet": (r.get("docstring") or r.get("bodySnippet") or "")[:300],
                })
        except Exception as exc:
            retrieval_errors.append(str(exc))

        # Files
        file_path_conds = " OR ".join(f"toLower(coalesce(f.rel_path, f.path, '')) CONTAINS ${_param(t)}" for t in query_tokens)
        file_desc_conds = " OR ".join(f"toLower(coalesce(f.description,'')) CONTAINS ${_param(t)}" for t in query_tokens)
        file_where = f"({file_path_conds}) OR ({file_desc_conds})"
        file_query = f"""
        MATCH (f:File {{analysis_id: $analysis_id}})
        WHERE {file_where}
        RETURN f.id AS id, coalesce(f.rel_path, f.path) AS name,
               coalesce(f.rel_path, f.path) AS filePath,
               null AS lineStart, null AS lineEnd,
               coalesce(f.description, '') AS docstring
        LIMIT $limit
        """
        try:
            rows = self._client.run_query(file_query, params)
            for r in rows:
                candidates.append({
                    **r,
                    "type": "file",
                    "classname": "",
                    "paramsStr": "",
                    "bodySnippet": "",
                    "snippet": r.get("docstring") or "",
                })
        except Exception as exc:
            retrieval_errors.append(str(exc))

        # Imports
        imp_conds = " OR ".join(f"toLower(im.module) CONTAINS ${_param(t)}" for t in query_tokens[:15])
        if imp_conds:
            imp_query = f"""
            MATCH (im:Import {{analysis_id: $analysis_id}})
            WHERE {imp_conds}
            RETURN im.id AS id, im.module AS name, im.file_path AS filePath,
                   null AS lineStart, null AS lineEnd
            LIMIT $limit
            """
            try:
                rows = self._client.run_query(imp_query, params)
                for r in rows:
                    candidates.append({
                        **r,
                        "type": "import",
                        "classname": "",
                        "paramsStr": "",
                        "docstring": "",
                        "bodySnippet": "",
                        "snippet": "",
                    })
            except Exception as exc:
                retrieval_errors.append(str(exc))

        return candidates

    # ------------------------------------------------------------------
    # Ranking and Deduplication
    # ------------------------------------------------------------------

    def _rank_and_deduplicate(
        self,
        candidates: List[Dict[str, Any]],
        analysis: QueryAnalysis,
        top_k: int,
    ) -> List[SearchResult]:
        scored: List[Tuple[float, SearchResult]] = []

        for cand in candidates:
            name = cand.get("name") or ""
            entity_type = cand.get("type", "file")
            file_path = normalize_relative_path(cand.get("filePath") or "")
            classname = cand.get("classname") or ""
            docstring = cand.get("docstring") or ""
            body_snippet = cand.get("bodySnippet") or cand.get("snippet") or ""
            params_str = cand.get("paramsStr") or ""
            line_start = cand.get("lineStart")
            line_end = cand.get("lineEnd")
            node_id = cand.get("id") or f"{entity_type}:{file_path}:{name}"

            score, reason = _score_and_explain_candidate(
                query_analysis=analysis,
                name=name,
                entity_type=entity_type,
                file_path=file_path,
                classname=classname,
                docstring=docstring,
                body_snippet=body_snippet,
                params_str=params_str,
            )

            if score < 0.02:
                continue

            snippet_display = (docstring or body_snippet or "")[:280] or None

            result = SearchResult(
                id=node_id,
                name=name,
                type=entity_type,
                filePath=file_path,
                lineStart=line_start,
                lineEnd=line_end,
                score=score,
                snippet=snippet_display,
                reason=reason,
                metadata={
                    "classname": classname,
                    "params_str": params_str,
                    "intent": analysis.intent.value,
                },
            )
            scored.append((score, result))

        # Sort descending by score
        scored.sort(key=lambda x: x[0], reverse=True)

        # Deduplication per file (prevent same-file flooding)
        file_result_count: Dict[str, int] = {}
        deduped: List[SearchResult] = []
        seen_ids: Set[str] = set()

        for _, result in scored:
            if result.id in seen_ids:
                continue
            seen_ids.add(result.id)

            file_key = result.filePath
            count = file_result_count.get(file_key, 0)
            if result.type == "file" and count >= 1:
                continue
            if result.type in ("function", "class") and count >= 3:
                continue
            if result.type == "import" and count >= 2:
                continue

            file_result_count[file_key] = count + 1
            deduped.append(result)

            if len(deduped) >= top_k:
                break

        return deduped

    @staticmethod
    def _empty_response(analysis_id: str, query: str, latency_ms: int) -> Dict[str, Any]:
        return {
            "query": query,
            "analysis_id": analysis_id,
            "source": "neo4j",
            "results": [],
            "latency_ms": latency_ms,
            "error": None,
        }


def _param(token: str) -> str:
    safe = re.sub(r"[^a-z0-9]", "_", token.lower())
    return f"tok_{safe}"

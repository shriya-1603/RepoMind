"""Graph service – stores parsed Python repository data in Neo4j."""

import bisect
import json
import logging
import uuid
import os
from typing import Any, Dict, List, Optional, Set, Tuple

from app.graph.neo4j_client import Neo4jClient, get_neo4j_client
from app.services.import_resolver import ImportResolver

logger = logging.getLogger(__name__)


# Receivers that are language/runtime APIs, never repository code.
_GLOBAL_RECEIVERS = frozenset({
    "JSON", "Object", "Array", "Math", "Promise", "console", "process", "Buffer", "Reflect", "Number",
    "String", "Date", "Symbol", "Map", "Set", "Error", "path", "fs", "url", "util", "os", "crypto", "qs",
    "querystring", "assert", "http", "https", "events", "zlib", "net", "window", "document", "React",
    "System", "Objects", "Arrays", "Collections", "Integer", "Long", "Double", "Boolean", "Character",
    "Float", "Short", "Byte", "Thread", "Class", "Optional", "Stream", "Files", "Paths",
    "os.path", "sys", "re", "json", "logging", "typing", "t", "functools", "itertools", "collections",
    "subprocess", "shutil", "time", "datetime", "inspect", "warnings", "importlib", "asyncio",
})

# Methods that built-in types also have; a call to one of these with an unknown
# receiver is far more likely to hit the built-in than a repository function.
_COMMON_METHOD_NAMES = frozenset({
    "append", "extend", "insert", "remove", "pop", "clear", "copy", "count", "index", "sort", "reverse",
    "get", "set", "add", "update", "keys", "values", "items", "setdefault", "discard", "has", "delete",
    "join", "split", "strip", "lstrip", "rstrip", "replace", "format", "lower", "upper", "startswith",
    "endswith", "encode", "decode", "find", "match", "search", "test", "exec", "slice", "splice", "concat",
    "push", "shift", "unshift", "map", "filter", "reduce", "forEach", "some", "every", "includes",
    "indexOf", "then", "catch", "finally", "resolve", "reject", "call", "apply", "bind", "toString",
    "valueOf", "toJSON", "equals", "hashCode", "length", "size", "isEmpty", "contains", "put", "close",
    "read", "write", "open", "flush", "send", "emit", "on", "once", "off", "next", "iter", "parse",
    "stringify", "log", "error", "warn", "info", "debug", "trace", "run", "start", "stop", "wait",
    "load", "save", "init", "render", "create", "build", "handle", "process", "execute", "apply",
    "getName", "getValue", "setValue", "getType", "toArray", "iterator", "hasNext", "stream", "of",
    "charAt", "substring", "trim", "getClass", "compareTo", "intValue", "longValue", "doubleValue",
    "toLowerCase", "toUpperCase", "isPresent", "orElse", "getKey", "entrySet", "keySet", "addAll",
    "removeAll", "containsKey", "containsValue", "getOrDefault", "putAll", "subList", "asList",
    "assign", "freeze", "entries", "fill", "flat", "flatMap", "findIndex", "lastIndexOf", "localeCompare",
})


class GraphService:
    """
    Translates the output of ``ParserService.scan_repository()`` into a
    property-graph stored in Neo4j, and provides retrieval helpers that
    return data shaped for frontend visualisation.

    Node labels
    -----------
    - Repository
    - File
    - Function
    - Class
    - Import

    Relationships
    -------------
    - REPOSITORY_CONTAINS_FILE
    - FILE_CONTAINS_FUNCTION
    - FILE_CONTAINS_CLASS
    - FILE_IMPORTS_MODULE
    - CLASS_INHERITS_CLASS
    - FUNCTION_CALLS_FUNCTION
    """

    def __init__(self, client: Optional[Neo4jClient] = None) -> None:
        self._client = client or get_neo4j_client()

    # ------------------------------------------------------------------
    # Public write API
    # ------------------------------------------------------------------

    def _create_constraints_and_indexes(self) -> None:
        statements = [
            "CREATE CONSTRAINT repo_id IF NOT EXISTS FOR (r:Repository) REQUIRE r.id IS UNIQUE",
            "CREATE CONSTRAINT file_id IF NOT EXISTS FOR (f:File) REQUIRE f.id IS UNIQUE",
            "CREATE CONSTRAINT function_id IF NOT EXISTS FOR (fn:Function) REQUIRE fn.id IS UNIQUE",
            "CREATE CONSTRAINT class_id IF NOT EXISTS FOR (c:Class) REQUIRE c.id IS UNIQUE",
            "CREATE CONSTRAINT import_id IF NOT EXISTS FOR (i:Import) REQUIRE i.id IS UNIQUE",
            "CREATE INDEX file_analysis_id IF NOT EXISTS FOR (f:File) ON (f.analysis_id)",
            "CREATE INDEX function_analysis_id IF NOT EXISTS FOR (fn:Function) ON (fn.analysis_id)",
            "CREATE INDEX class_analysis_id IF NOT EXISTS FOR (c:Class) ON (c.analysis_id)",
            "CREATE INDEX import_analysis_id IF NOT EXISTS FOR (i:Import) ON (i.analysis_id)",
            "CREATE INDEX file_rel_path IF NOT EXISTS FOR (f:File) ON (f.rel_path)"
        ]
        for stmt in statements:
            try:
                self._client.run_write_query(stmt)
            except Exception as e:
                logger.warning("Failed to run Cypher schema statement: %s. Error: %s", stmt, e)

        # Attempt to create fulltext indexes (Neo4j 4.x+; silently skip if unsupported)
        fulltext_stmts = [
            """CREATE FULLTEXT INDEX function_text IF NOT EXISTS
               FOR (fn:Function) ON EACH [fn.name, fn.docstring, fn.body_snippet, fn.params_str]""",
            """CREATE FULLTEXT INDEX class_text IF NOT EXISTS
               FOR (c:Class) ON EACH [c.name, c.docstring, c.methods_str]""",
            """CREATE FULLTEXT INDEX file_text IF NOT EXISTS
               FOR (f:File) ON EACH [f.rel_path, f.description]""",
        ]
        for stmt in fulltext_stmts:
            try:
                self._client.run_write_query(stmt)
            except Exception as e:
                logger.debug("Fulltext index creation skipped (may be unsupported): %s", e)

    def _batch_merge_relationships(self, analysis_id: str, label_a: str, label_b: str, rel_type: str, batch: List[Dict[str, str]]) -> None:
        if not batch:
            return
        query = f"""
        UNWIND $batch AS rel
        MATCH (a:{label_a} {{id: rel.source, analysis_id: $analysis_id}})
        MATCH (b:{label_b} {{id: rel.target, analysis_id: $analysis_id}})
        MERGE (a)-[r:{rel_type}]->(b)
        SET r += rel
        """
        self._client.run_write_query(query, {"batch": batch, "analysis_id": analysis_id})

    def store_graph(
        self,
        analysis_id: str,
        repo_name: str,
        parsed_output: Dict[str, Any],
    ) -> None:
        """
        Persist all nodes and relationships for a parsed repository.

        Args:
            analysis_id:   Unique identifier for this analysis run.
            repo_name:     Human-readable repository name / path.
            parsed_output: Dict returned by ParserService.scan_repository().
        """
        logger.info(
            "Storing graph for analysis_id=%s repo=%s", analysis_id, repo_name
        )

        # Ensure constraints and indexes are created
        self._create_constraints_and_indexes()

        # 1. Repository node (merge single repository node)
        self._merge_repository(analysis_id, repo_name, parsed_output)

        files_list = parsed_output.get("files", [])
        funcs_list = parsed_output.get("functions", [])
        classes_list = parsed_output.get("classes", [])
        imports_list = parsed_output.get("imports", [])

        node_counts = len(files_list) + len(funcs_list) + len(classes_list) + len(imports_list)

        # 2. Batch write File nodes
        files_batch = []
        file_node_ids: Dict[str, str] = {}  # file_path → neo4j node id (our id)
        for file_info in files_list:
            file_id = f"file:{analysis_id}:{file_info['path']}"
            file_node_ids[file_info["path"]] = file_id
            files_batch.append({
                "id": file_id,
                "analysis_id": analysis_id,
                "repo_name": repo_name,
                "path": file_info.get("path", ""),
                "rel_path": file_info.get("rel_path", ""),
                "functions_count": file_info.get("functions_count", 0),
                "classes_count": file_info.get("classes_count", 0),
                "imports_count": file_info.get("imports_count", 0),
                "category": file_info.get("category", "source"),
                "language": file_info.get("language", ""),
                "package": file_info.get("package", ""),
                "lines_of_code": file_info.get("lines_of_code", 0),
            })
        if files_batch:
            query = """
            UNWIND $batch AS item
            MERGE (f:File {id: item.id})
            SET f.analysis_id      = item.analysis_id,
                f.repo_name        = item.repo_name,
                f.path             = item.path,
                f.rel_path         = item.rel_path,
                f.functions_count  = item.functions_count,
                f.classes_count    = item.classes_count,
                f.imports_count    = item.imports_count,
                f.category         = item.category,
                f.language         = item.language,
                f.package          = item.package,
                f.lines_of_code    = item.lines_of_code,
                f.exists_in_current_snapshot = true
            """
            self._client.run_write_query(query, {"batch": files_batch})

        rel_by_path: Dict[str, str] = {f["path"]: f.get("rel_path", "") for f in files_list}
        path_by_file_id: Dict[str, str] = {fid: fp for fp, fid in file_node_ids.items()}

        # 3. Batch write Function nodes
        funcs_batch = []
        func_node_ids: Dict[str, str] = {}  # qualified name → node id
        # Unique id per definition: Class.method, and a #line suffix when the same
        # qualified name is defined twice in one file (overloads, redefinitions).
        # Previously functions were keyed by file + name only and merged.
        _qual_seen: Dict[tuple, int] = {}
        for func in funcs_list:
            qual = (f"{func['classname']}." if func.get("classname") else "") + func.get("name", "")
            k = (func.get("file", ""), qual)
            _qual_seen[k] = _qual_seen.get(k, 0) + 1
            func["_uid"] = qual if _qual_seen[k] == 1 else f"{qual}#{func.get('line', 0)}"
        for func in funcs_list:
            func_id = f"func:{analysis_id}:{func.get('file','')}:{func['_uid']}"
            func_node_ids[self._func_key(func)] = func_id
            params_str = " ".join(func.get("params", []) or [])
            funcs_batch.append({
                "id": func_id,
                "analysis_id": analysis_id,
                "name": func.get("name", ""),
                "file_path": func.get("file", ""),
                "line_number": func.get("line", 0),
                "end_line": func.get("end_line") or 0,
                "params": func.get("params", []),
                "params_str": params_str,
                "decorators": func.get("decorators", []),
                "classname": func.get("classname", "") or "",
                "docstring": (func.get("docstring") or "")[:1000],
                "body_snippet": (func.get("body_snippet") or "")[:400],
            })
        if funcs_batch:
            query = """
            UNWIND $batch AS item
            MERGE (fn:Function {id: item.id})
            SET fn.analysis_id  = item.analysis_id,
                fn.name         = item.name,
                fn.file_path    = item.file_path,
                fn.line_number  = item.line_number,
                fn.end_line     = item.end_line,
                fn.params       = item.params,
                fn.params_str   = item.params_str,
                fn.decorators   = item.decorators,
                fn.classname    = item.classname,
                fn.docstring    = item.docstring,
                fn.body_snippet = item.body_snippet
            """
            self._client.run_write_query(query, {"batch": funcs_batch})

        # 4. Batch write Class nodes
        classes_batch = []
        class_node_ids: Dict[str, str] = {}  # qualified name → node id
        for cls in classes_list:
            cls_id = f"class:{analysis_id}:{cls.get('file','')}:{cls.get('name','')}"
            class_node_ids[self._class_key(cls)] = cls_id
            methods = cls.get("methods", []) or []
            methods_str = " ".join(methods)
            classes_batch.append({
                "id": cls_id,
                "analysis_id": analysis_id,
                "name": cls.get("name", ""),
                "file_path": cls.get("file", ""),
                "line_number": cls.get("line", 0),
                "end_line": cls.get("end_line") or 0,
                "bases": cls.get("bases", []),
                "methods": methods,
                "methods_str": methods_str,
                "docstring": (cls.get("docstring") or "")[:1000],
            })
        if classes_batch:
            query = """
            UNWIND $batch AS item
            MERGE (c:Class {id: item.id})
            SET c.analysis_id = item.analysis_id,
                c.name        = item.name,
                c.file_path   = item.file_path,
                c.line_number = item.line_number,
                c.end_line    = item.end_line,
                c.bases       = item.bases,
                c.methods     = item.methods,
                c.methods_str = item.methods_str,
                c.docstring   = item.docstring
            """
            self._client.run_write_query(query, {"batch": classes_batch})

        # 5. Batch write Import nodes
        imports_batch = []
        for imp in imports_list:
            module = imp.get("module", "")
            file_path = imp.get("file", "")
            imp_id = f"import:{analysis_id}:{file_path}:{module}"
            imports_batch.append({
                "id": imp_id,
                "analysis_id": analysis_id,
                "module": module,
                "import_type": imp.get("type", "import"),
                "names": imp.get("names", []),
                "file_path": file_path
            })
        if imports_batch:
            query = """
            UNWIND $batch AS item
            MERGE (i:Import {id: item.id})
            SET i.analysis_id = item.analysis_id,
                i.module      = item.module,
                i.import_type = item.import_type,
                i.names       = item.names,
                i.file_path   = item.file_path
            """
            self._client.run_write_query(query, {"batch": imports_batch})

        # --- RELATIONSHIPS GATHERING & DEDUPLICATION ---
        repo_file_rels = []
        file_func_rels = []
        file_class_rels = []
        file_import_rels = []
        inheritance_rels = []
        call_rels = []

        repo_node_id = f"repo:{analysis_id}"
        for file_info in files_list:
            file_id = file_node_ids.get(file_info["path"])
            if file_id:
                repo_file_rels.append({"source": repo_node_id, "target": file_id, "type": "REPOSITORY_CONTAINS_FILE"})

        class_func_rels = []
        for func in funcs_list:
            file_id = file_node_ids.get(func.get("file", ""))
            func_id = func_node_ids.get(self._func_key(func))
            if file_id and func_id:
                file_func_rels.append({"source": file_id, "target": func_id, "type": "FILE_CONTAINS_FUNCTION"})
            
            class_name = func.get("classname")
            if class_name:
                class_id = self._find_class_id(analysis_id, class_name, class_node_ids, func.get("file"))
                if class_id and func_id:
                    class_func_rels.append({"source": class_id, "target": func_id, "type": "CLASS_CONTAINS_FUNCTION"})

        for cls in classes_list:
            file_id = file_node_ids.get(cls.get("file", ""))
            class_id = class_node_ids.get(self._class_key(cls))
            if file_id and class_id:
                file_class_rels.append({"source": file_id, "target": class_id, "type": "FILE_CONTAINS_CLASS"})

        # Resolve imports to files and build FILE_IMPORTS_FILE
        # (language-aware: Python modules, JS/TS relative specifiers, Java FQNs)
        resolver = ImportResolver(
            (f["path"] for f in files_list),
            file_meta={f["path"]: {"package": f.get("package", ""), "language": f.get("language", "")} for f in files_list},
            project=parsed_output.get("project_config") or {},
        )
        file_imports_file_rels = []
        runtime_by_pair: Dict[Tuple[str, str], bool] = {}
        imports_resolved: List[Tuple[Dict[str, Any], List[str]]] = []
        for imp in imports_list:
            importer = imp.get("file", "")
            target_paths = resolver.resolve(importer, imp.get("module", ""), imp.get("names") or [],
                                            aliases=imp.get("aliases") or {})
            imports_resolved.append((imp, target_paths))
            file_id = file_node_ids.get(importer)
            if not file_id:
                continue
            for target_path in target_paths:
                target_file_id = file_node_ids.get(target_path)
                if target_file_id and target_file_id != file_id:
                    # An edge is a load-time (runtime) dependency if any of its imports is.
                    pair = (file_id, target_file_id)
                    runtime_by_pair[pair] = runtime_by_pair.get(pair, False) or bool(imp.get("runtime", True))
                    file_imports_file_rels.append({
                        "source": file_id,
                        "target": target_file_id,
                        "type": "FILE_IMPORTS_FILE",
                        "import_type": imp.get("type", "import"),
                        "module": imp.get("module", ""),
                        "resolved": "true",
                        "resolution_method": "local_file"
                    })
        for rel in file_imports_file_rels:
            rel["runtime"] = runtime_by_pair.get((rel["source"], rel["target"]), True)

        for imp in imports_list:
            file_id = file_node_ids.get(imp.get("file", ""))
            module = imp.get("module", "")
            file_path = imp.get("file", "")
            imp_id = f"import:{analysis_id}:{file_path}:{module}"
            if file_id and imp_id:
                file_import_rels.append({"source": file_id, "target": imp_id, "type": "FILE_IMPORTS_MODULE"})

        for inh in parsed_output.get("inheritance", []):
            child_name = inh.get("class", "")
            for base_name in inh.get("inherits_from", []):
                child_id = self._find_class_id(analysis_id, child_name, class_node_ids, inh.get("file"))
                base_id = self._find_class_id(analysis_id, base_name, class_node_ids, inh.get("file"))
                if child_id and base_id:
                    inheritance_rels.append({"source": child_id, "target": base_id, "type": "CLASS_INHERITS_CLASS"})

        # Build symbol table for files
        symbol_tables = {}
        for file_info in files_list:
            path = file_info["path"]
            symbol_tables[path] = {}
            
        # Add local functions and classes to symbol tables
        own_defs: Dict[str, Dict[str, str]] = {}            # file → top-level name → id
        methods_of: Dict[tuple, Dict[str, str]] = {}         # (file, class) → method → id
        for func in funcs_list:
            fpath = func.get("file", "")
            if fpath in symbol_tables:
                func_id = func_node_ids.get(self._func_key(func))
                if func_id:
                    if func.get("classname"):
                        methods_of.setdefault((fpath, func["classname"]), {}).setdefault(func.get("name", ""), func_id)
                        # A bare-name call should not land on some class's method
                        # when a top-level function of that name exists.
                        symbol_tables[fpath].setdefault(func.get("name", ""), func_id)
                    else:
                        symbol_tables[fpath][func.get("name", "")] = func_id
                        own_defs.setdefault(fpath, {})[func.get("name", "")] = func_id
                    
        for cls in classes_list:
            cpath = cls.get("file", "")
            if cpath in symbol_tables:
                class_id = class_node_ids.get(self._class_key(cls))
                if class_id:
                    symbol_tables[cpath][cls.get("name", "")] = class_id
                    own_defs.setdefault(cpath, {})[cls.get("name", "")] = class_id

        classes_by_name: Dict[str, List[str]] = {}            # class name → files defining it
        for cls in classes_list:
            classes_by_name.setdefault(cls.get("name", ""), []).append(cls.get("file", ""))
        bases_of: Dict[str, List[str]] = {}
        for inh in parsed_output.get("inheritance", []):
            bases_of.setdefault(inh.get("class", ""), []).extend(inh.get("inherits_from", []) or [])
        meta_by_path = {f["path"]: f for f in files_list}
        _dir_of = lambda p: os.path.dirname(p)

        def _package_mates(path: str) -> List[str]:
            """Files whose top-level symbols are visible without an import:
            the same directory (Go, Java, Kotlin) or namespace (C#)."""
            m = meta_by_path.get(path) or {}
            lang = m.get("language", "")
            if lang in ("java", "kotlin") and m.get("package"):
                # Same declared package, wherever the file lives (src/main and src/test)
                return [p for p in files_by_package.get(m["package"], []) if p != path
                        and (meta_by_path.get(p) or {}).get("language") == lang]
            if lang in ("go", "java", "kotlin"):
                return [p for p in files_by_dir.get(_dir_of(path), []) if p != path
                        and (meta_by_path.get(p) or {}).get("language") == lang]
            if lang == "csharp" and m.get("package"):
                return [p for p in files_by_package.get(m["package"], []) if p != path]
            return []

        files_by_dir: Dict[str, List[str]] = {}
        files_by_package: Dict[str, List[str]] = {}
        for f in files_list:
            files_by_dir.setdefault(_dir_of(f["path"]), []).append(f["path"])
            if f.get("package"):
                files_by_package.setdefault(f["package"], []).append(f["path"])

        def _class_files(name: str, from_file: str) -> List[str]:
            """Where class `name` is defined, as seen from `from_file`."""
            sym = symbol_tables.get(from_file, {}).get(name, "")
            if sym.startswith("class:"):
                return [sym.split(":", 3)[2]]
            local = [p for p in classes_by_name.get(name, []) if p == from_file]
            if local:
                return local
            mates = [p for p in classes_by_name.get(name, []) if p in set(_package_mates(from_file))]
            if mates:
                return mates
            anywhere = classes_by_name.get(name, [])
            return anywhere if len(anywhere) == 1 else []

        def _method_in_class(cls_name: str, method: str, from_file: str, depth: int = 0) -> Optional[str]:
            """A method on class `cls_name` or, failing that, on its base classes."""
            if depth > 4 or not cls_name:
                return None
            for cf in _class_files(cls_name, from_file) or ([from_file] if (from_file, cls_name) in methods_of else []):
                hit = methods_of.get((cf, cls_name), {}).get(method)
                if hit:
                    return hit
                for base in bases_of.get(cls_name, []):
                    hit = _method_in_class(base.split("<")[0].split(".")[-1], method, cf, depth + 1)
                    if hit:
                        return hit
            return None

        # Resolve imported symbols in symbol tables (iterate 3 times to handle package re-exports)
        for _ in range(3):
            for imp, target_paths in imports_resolved:
                file_path = imp.get("file", "")
                if file_path not in symbol_tables:
                    continue
                module = imp.get("module", "")
                targets = [tp for tp in target_paths if file_node_ids.get(tp) and tp in symbol_tables]
                if not targets:
                    continue
                names = imp.get("names", [])
                if not names:
                    # For module-level imports, bind the module name itself
                    symbol_tables[file_path][module] = file_node_ids[targets[0]]
                    continue
                aliases = imp.get("aliases") or {}
                for name in names:
                    orig = aliases.get(name, name)
                    # One import record can cover several files (Java merges the
                    # classes of a package): bind each name to its own file.
                    bound = next((symbol_tables[tp][orig] for tp in targets if orig in symbol_tables[tp]), None)
                    if not bound:
                        own = [tp for tp in targets
                               if os.path.splitext(os.path.basename(tp))[0] == orig or tp.endswith(f"/{orig}/__init__.py")]
                        if own:
                            bound = file_node_ids[own[0]]
                        elif len(targets) == 1:
                            bound = file_node_ids[targets[0]]   # `from pkg import name` re-exported elsewhere
                    if bound:
                        symbol_tables[file_path][name] = bound

        # Build and resolve Calls
        BUILTINS = {"print", "len", "range", "str", "int", "dict", "list", "set", "tuple", "open", "dir", "type", "sum", "min", "max", "abs"}
        
        # Save processed diagnostics classification back to parsed_output for run_benchmark.py
        parsed_output["resolved_calls_diagnostics"] = []

        # Build class-level instance attribute type map
        class_instance_types = {}  # class_name -> {attr_name: set(types)}
        for func in funcs_list:
            cls_name = func.get("classname")
            if not cls_name:
                continue
            if cls_name not in class_instance_types:
                class_instance_types[cls_name] = {}
            for la in func.get("local_assignments", []):
                name = la.get("name", "")
                if name.startswith("self."):
                    attr_name = name[5:]  # strip "self."
                    var_type = la.get("type", "unknown")
                    if var_type != "unknown":
                        if attr_name not in class_instance_types[cls_name]:
                            class_instance_types[cls_name][attr_name] = set()
                        class_instance_types[cls_name][attr_name].add(var_type)

        def get_class_attr_type(cls_name: str, attr_name: str) -> Optional[str]:
            if cls_name in class_instance_types and attr_name in class_instance_types[cls_name]:
                types = class_instance_types[cls_name][attr_name]
                if len(types) == 1:
                    return list(types)[0]
                else:
                    return None
            bases = []
            for inh in parsed_output.get("inheritance", []):
                if inh.get("class") == cls_name:
                    bases = inh.get("inherits_from", [])
                    break
            for base in bases:
                t = get_class_attr_type(base, attr_name)
                if t:
                    return t
            return None
        def get_collection_item_type(type_str: str) -> Optional[str]:
            if not type_str:
                return None
            if "[" in type_str and type_str.endswith("]"):
                start = type_str.find("[")
                inner = type_str[start+1:-1].strip()
                if "|" in inner or "," in inner or "Union" in inner:
                    return None
                if inner in ("Any", "object", ""):
                    return None
                return inner
            return None
        # Index functions by file, sorted by start line, to find a call's enclosing function.
        funcs_by_file: Dict[str, List[Tuple[int, Optional[int], str]]] = {}
        for f in funcs_list:
            fid = func_node_ids.get(self._func_key(f))
            if not fid:
                continue
            funcs_by_file.setdefault(f.get("file", ""), []).append(
                (f.get("line", 0) or 0, f.get("end_line"), fid)
            )
        for entries in funcs_by_file.values():
            entries.sort(key=lambda e: e[0])

        # Per-file functions sorted by start line, for the "closest preceding
        # function" lookups below. Replaces linear scans over every function in
        # the repository for each call (quadratic on large repositories).
        _funcs_sorted_by_file: Dict[str, List[Dict[str, Any]]] = {}
        for f in funcs_list:
            _funcs_sorted_by_file.setdefault(f.get("file", ""), []).append(f)
        _func_lines_by_file: Dict[str, List[int]] = {}
        for fp, fl in _funcs_sorted_by_file.items():
            fl.sort(key=lambda f: f.get("line", 0) or 0)  # stable: ties keep original order
            _func_lines_by_file[fp] = [f.get("line", 0) or 0 for f in fl]

        def _closest_preceding_func(file_path: str, line: int) -> Optional[Dict[str, Any]]:
            """The function in file_path with the greatest start line <= line
            (first one listed on ties), matching the original linear scan."""
            lines = _func_lines_by_file.get(file_path)
            if not lines:
                return None
            i = bisect.bisect_right(lines, line or 0)
            if i == 0:
                return None
            j = bisect.bisect_left(lines, lines[i - 1])
            return _funcs_sorted_by_file[file_path][j]

        def _enclosing_function_id(file_path: str, line: int) -> Optional[str]:
            """Innermost function in file_path that starts at or before `line`
            and (when its end line is known) ends at or after it."""
            if not line:
                return None
            for start, end, fid in reversed(funcs_by_file.get(file_path, [])):
                if start <= line and (end is None or line <= end):
                    # A call on the first line of a multi-line function is almost
                    # always outside it: the function is an argument or assigned
                    # value (`defineGetter(req, 'query', function query() {`).
                    if start == line and end and end > line:
                        continue
                    return fid
            return None

        # Name → definitions, for method calls whose receiver type is unknown
        # (`app.add_url_rule()`, `res.status()`, `new Builder().add()`).
        defs_by_name: Dict[str, List[Tuple[str, str]]] = {}   # name → [(func_id, file)]
        for f in funcs_list:
            fid = func_node_ids.get(self._func_key(f))
            if fid and f.get("name"):
                defs_by_name.setdefault(f["name"], []).append((fid, f.get("file", "")))

        def _lang_family(path: str) -> str:
            lang = (meta_by_path.get(path) or {}).get("language", "")
            return "js" if lang in ("javascript", "typescript", "js", "ts") else lang

        def _is_test_file(path: str) -> bool:
            return (meta_by_path.get(path) or {}).get("category", "source") == "test"

        # Local names bound to packages outside the repository (`mime = require('mime-types')`,
        # `import requests`): their methods are never repository code.
        external_names: Dict[str, Set[str]] = {}
        for imp, target_paths in imports_resolved:
            # Only module-level imports bind a name for the whole file.
            if target_paths or not imp.get("runtime", True):
                continue
            bound_names = list(imp.get("names") or [])
            if not bound_names and imp.get("module"):
                bound_names = [str(imp["module"]).split(".")[0]]
            external_names.setdefault(imp.get("file", ""), set()).update(bound_names)

        def _unique_name_target(name: str, call_file: str, receiver: str) -> Optional[str]:
            """The one repository function a method call can mean, judged by name.

            Used only when the receiver's type is unknown. Skips runtime APIs
            (JSON.stringify, path.resolve, …) and method names that built-in
            types also have (append, get, push, …) unless the definition is in
            the calling file."""
            root = (receiver or "").split(".")[0].split("(")[0].strip()
            if root in _GLOBAL_RECEIVERS or root in external_names.get(call_file, ()):
                return None
            fam = _lang_family(call_file)
            cands = [(fid, fp) for fid, fp in defs_by_name.get(name, []) if _lang_family(fp) == fam]
            if not cands:
                return None
            same_file = [c for c in cands if c[1] == call_file]
            if len(same_file) == 1:
                return same_file[0][0]
            if name in _COMMON_METHOD_NAMES or len(name) < 4:
                return None
            if len(cands) == 1:
                return cands[0][0]
            non_test = [c for c in cands if not _is_test_file(c[1])]
            return non_test[0][0] if len(non_test) == 1 else None

        for call in parsed_output.get("calls", []):
            callee_name = call.get("name", "")
            call_file = call.get("file", "")
            call_type = call.get("type", "identifier")
            receiver = call.get("receiver")
            
            # Find the caller: the one function in this file whose body encloses
            # the call line. (Previously every function in the file was treated
            # as the caller, multiplying call edges by the file's function count.)
            enclosing_id = _enclosing_function_id(call_file, call.get("line", 0))
            caller_ids = [enclosing_id] if enclosing_id else []
            if not caller_ids:
                # Fallback to file ID
                caller_ids = [file_node_ids[call_file]] if call_file in file_node_ids else []

            # 1. Classify Builtins
            if callee_name in BUILTINS and call_type == "identifier":
                parsed_output["resolved_calls_diagnostics"].append({
                    "name": callee_name, "source_file": call_file, "classification": "BUILTIN", "resolved": False
                })
                continue
                
            # 2. Try to resolve call
            resolved_target_id = None
            resolution_method = "unresolved"
            confidence = "NONE"
            classification = "UNRESOLVED"
            
            # Evidence provenance fields
            ev_var = None
            ev_type = None
            ev_assign = None
            ev_lookup = None

            if call_type == "identifier":
                # Shadowing Precedence: check if identifier is shadowed locally in function
                is_shadowed = False
                caller_func = _closest_preceding_func(call_file, call.get("line", 0))
                if caller_func:
                    local_vars = [la["name"] for la in caller_func.get("local_assignments", [])] + caller_func.get("params", [])
                    if callee_name in local_vars:
                        is_shadowed = True

                if is_shadowed:
                    resolved_target_id = None
                    classification = "UNRESOLVED"
                    confidence = "NONE"
                    resolution_method = "unresolved"
                elif call_file in symbol_tables and callee_name in symbol_tables[call_file]:
                    resolved_target_id = symbol_tables[call_file][callee_name]
                    if resolved_target_id.startswith("func:") or resolved_target_id.startswith("class:"):
                        classification = "USER_DEFINED"
                        resolution_method = "direct_import" if "import:" in resolved_target_id else "local_scope"
                        confidence = "HIGH"
                    else:
                        classification = "IMPORTED_SYMBOL"
                        resolution_method = "module_resolution"
                        confidence = "HIGH"
                    ev_lookup = callee_name
            elif call_type == "attribute" and receiver:
                # 0. JS/TS `this.method()`: a method of the caller's own class in the same file
                if receiver == "this":
                    caller_func = _closest_preceding_func(call_file, call.get("line", 0))
                    cls_name = caller_func.get("classname") if caller_func else None
                    if cls_name:
                        for f in _funcs_sorted_by_file.get(call_file, []):
                            if f.get("name") == callee_name and f.get("classname") == cls_name:
                                resolved_target_id = func_node_ids.get(self._func_key(f))
                                if resolved_target_id:
                                    classification = "USER_DEFINED"
                                    resolution_method = "this_method"
                                    confidence = "HIGH"
                                    ev_var = receiver
                                    ev_type = cls_name
                                    ev_lookup = f"{cls_name}.{callee_name}"
                                break

                # 1. OOP super() method resolution
                if receiver in ("super", "super()"):
                    caller_func = _closest_preceding_func(call_file, call.get("line", 0))
                    if caller_func and caller_func.get("classname"):
                        cls_name = caller_func.get("classname")
                        bases = []
                        for inh in parsed_output.get("inheritance", []):
                            if inh.get("class") == cls_name:
                                bases = inh.get("inherits_from", [])
                                break
                        for base in bases:
                            base_path = None
                            for c in classes_list:
                                if c["name"] == base:
                                    base_path = c.get("file")
                                    break
                            if base_path and base_path in symbol_tables:
                                if callee_name in symbol_tables[base_path]:
                                    resolved_target_id = symbol_tables[base_path][callee_name]
                                    classification = "USER_DEFINED"
                                    resolution_method = "inheritance_resolution"
                                    confidence = "HIGH"
                                    
                                    ev_var = receiver
                                    ev_type = base
                                    ev_assign = f"{receiver}"
                                    ev_lookup = f"{base}.{callee_name}"
                                    break

                # 2. Local variable/parameter/instance-attribute static type-inference
                if not resolved_target_id:
                    caller_func = _closest_preceding_func(call_file, call.get("line", 0))

                    inferred_type = None
                    provenance = None
                    assignment_expr = None
                    
                    if caller_func:
                        # Case A: Chained attribute lookup (e.g. self.service.client)
                        if "." in receiver:
                            parts = receiver.split(".")
                            current_type = None
                            
                            # Initialize start of chain
                            if parts[0] == "self" and caller_func.get("classname"):
                                current_type = caller_func.get("classname")
                            else:
                                param_types = caller_func.get("param_types", {})
                                if parts[0] in param_types:
                                    current_type = param_types[parts[0]]
                                else:
                                    for la in caller_func.get("local_assignments", []):
                                        if la.get("name") == parts[0]:
                                            current_type = la.get("type")
                                            break
                                            
                            # Step through attributes
                            for part in parts[1:]:
                                if current_type:
                                    current_type = get_class_attr_type(current_type, part)
                                else:
                                    break
                                    
                            if current_type:
                                inferred_type = current_type
                                provenance = "chained_attributes"
                                
                        # Case B: Standard local/instance variable lookup
                        else:
                            # Try control-flow-aware type narrowing first
                            call_line = call.get("line", 0)
                            active_narrowing = None
                            for tn in caller_func.get("type_narrowings", []):
                                if tn.get("name") == receiver and tn.get("start_line", 0) <= call_line <= tn.get("end_line", 0):
                                    active_narrowing = tn
                                    break
                            
                            if active_narrowing:
                                if active_narrowing.get("source") == "isinstance_narrowing":
                                    inferred_type = active_narrowing.get("type")
                                    provenance = "isinstance_narrowing"
                                    assignment_expr = f"isinstance({receiver}, {inferred_type})"
                                elif active_narrowing.get("source") == "with_statement_binding":
                                    class_name = active_narrowing.get("type")
                                    if class_name and class_name != "unknown":
                                        class_id = symbol_tables[call_file].get(class_name) if call_file in symbol_tables else None
                                        cls_path = None
                                        if class_id and class_id.startswith("class:"):
                                            for c in classes_list:
                                                if class_node_ids.get(self._class_key(c)) == class_id:
                                                    cls_path = c.get("file")
                                                    break
                                        has_enter = False
                                        enter_return_type = None
                                        if cls_path:
                                            for f in funcs_list:
                                                if f.get("file") == cls_path and f.get("classname") == class_name and f.get("name") == "__enter__":
                                                    has_enter = True
                                                    if f.get("return_type_annotated"):
                                                        enter_return_type = f.get("return_type")
                                                    break
                                        if has_enter:
                                            if enter_return_type:
                                                inferred_type = enter_return_type
                                                provenance = "with_statement_binding"
                                                assignment_expr = f"with {class_name}() as {receiver}"
                                            else:
                                                inferred_type = None
                                                provenance = None
                                        else:
                                            inferred_type = class_name
                                            provenance = "with_statement_binding"
                                            assignment_expr = f"with {class_name}() as {receiver}"
                                    else:
                                        inferred_type = None
                                        provenance = None
                            
                            if not inferred_type:
                                param_types = caller_func.get("param_types", {})
                                if receiver in param_types:
                                    inferred_type = param_types[receiver]
                                    provenance = "typed_parameter"
                                else:
                                    for la in caller_func.get("local_assignments", []):
                                        if la.get("name") == receiver:
                                            inferred_type = la.get("type")
                                            provenance = la.get("source", "constructor_call")
                                            if provenance == "constructor_call":
                                                assignment_expr = f"{receiver} = {inferred_type}()"
                                            break
                                
                                # Case B.2: For loop iterator type resolution (PHASE 8)
                                if provenance == "for_loop_iterator":
                                    collection_name = inferred_type  # e.g. "users"
                                    collection_type = None
                                    if collection_name in param_types:
                                        collection_type = param_types[collection_name]
                                    else:
                                        for la in caller_func.get("local_assignments", []):
                                            if la.get("name") == collection_name:
                                                collection_type = la.get("type")
                                                break
                                    item_type = get_collection_item_type(collection_type)
                                    if item_type:
                                        inferred_type = item_type
                                        provenance = "collection_element_type"
                                        assignment_expr = f"for {receiver} in {collection_name}"
                                    else:
                                        inferred_type = None
                                        provenance = None
                                # If not found locally, look up in self attributes (if in method)
                                if not inferred_type and caller_func.get("classname"):
                                    cls_name = caller_func.get("classname")
                                    t = get_class_attr_type(cls_name, receiver)
                                    if t:
                                        inferred_type = t
                                        provenance = "instance_attribute_type"
                                        assignment_expr = f"self.{receiver} = {t}()"

                    # Case C: Return type call-site propagation
                    if inferred_type and call_file in symbol_tables:
                        if "." not in inferred_type:
                            symbol_id = symbol_tables[call_file].get(inferred_type)
                            if symbol_id and symbol_id.startswith("func:"):
                                target_func = None
                                for f in funcs_list:
                                    if func_node_ids.get(self._func_key(f)) == symbol_id:
                                        target_func = f
                                        break
                                if target_func and target_func.get("return_type"):
                                    inferred_type = target_func.get("return_type")
                                    provenance = "annotated_return_type"
                                    assignment_expr = f"{receiver} = {target_func.get('name')}()"
                        else:
                            parts = inferred_type.split(".")
                            if len(parts) == 2:
                                class_name, method_name = parts
                                symbol_id = symbol_tables[call_file].get(class_name)
                                if symbol_id and symbol_id.startswith("class:"):
                                    target_func = None
                                    for f in funcs_list:
                                        if f.get("classname") == class_name and f.get("name") == method_name:
                                            target_func = f
                                            break
                                    if target_func and target_func.get("return_type"):
                                        inferred_type = target_func.get("return_type")
                                        provenance = "factory_return_type"
                                        assignment_expr = f"{receiver} = {class_name}.{method_name}()"
                                    else:
                                        inferred_type = None
                                        provenance = None

                    if inferred_type and call_file in symbol_tables and inferred_type in symbol_tables[call_file]:
                        rec_id = symbol_tables[call_file][inferred_type]
                        rec_path = None
                        for c in classes_list:
                            if class_node_ids.get(self._class_key(c)) == rec_id:
                                rec_path = c.get("file")
                                break
                        
                        if rec_path and rec_path in symbol_tables:
                            class_def = next((c for c in classes_list if c["name"] == inferred_type and c.get("file") == rec_path), None)
                            if class_def:
                                found_method_id = None
                                if callee_name in class_def.get("methods", []):
                                    for f in funcs_list:
                                        if f.get("file") == rec_path and f.get("name") == callee_name and f.get("classname") == inferred_type:
                                            found_method_id = func_node_ids.get(self._func_key(f))
                                            break
                                
                                if not found_method_id:
                                    # Inheritance chain MRO search
                                    bases = []
                                    for inh in parsed_output.get("inheritance", []):
                                        if inh.get("class") == inferred_type:
                                            bases = inh.get("inherits_from", [])
                                            break
                                    for base in bases:
                                        base_path = None
                                        for c in classes_list:
                                            if c["name"] == base:
                                                base_path = c.get("file")
                                                break
                                        if base_path and base_path in symbol_tables:
                                            base_class_def = next((c for c in classes_list if c["name"] == base and c.get("file") == base_path), None)
                                            if base_class_def and callee_name in base_class_def.get("methods", []):
                                                for f in funcs_list:
                                                    if f.get("file") == base_path and f.get("name") == callee_name and f.get("classname") == base:
                                                        found_method_id = func_node_ids.get(self._func_key(f))
                                                        break
                                                if found_method_id:
                                                    break
                                
                                if found_method_id:
                                    resolved_target_id = found_method_id
                                    classification = "USER_DEFINED"
                                    resolution_method = f"type_inference_{provenance}" if not provenance.startswith("type_inference_") else provenance
                                    confidence = "HIGH"
                                    
                                    ev_var = receiver
                                    ev_type = inferred_type
                                    if assignment_expr:
                                        ev_assign = assignment_expr
                                    ev_lookup = f"{inferred_type}.{callee_name}"

                # Class or Module attribute call resolution
                if not resolved_target_id and call_file in symbol_tables and receiver in symbol_tables[call_file]:
                    rec_id = symbol_tables[call_file][receiver]
                    # Case 1: Class static/class method call (e.g. ClientFactory.create())
                    if rec_id.startswith("class:"):
                        rec_path = None
                        for c in classes_list:
                            key = self._class_key(c)
                            node_id = class_node_ids.get(key)
                            if node_id == rec_id:
                                rec_path = c.get("file")
                                break
                        if rec_path and rec_path in symbol_tables:
                            class_def = next((c for c in classes_list if c["name"] == receiver and c.get("file") == rec_path), None)
                            if class_def and callee_name in class_def.get("methods", []):
                                for f in funcs_list:
                                    if f.get("file") == rec_path and f.get("name") == callee_name and f.get("classname") == receiver:
                                        resolved_target_id = func_node_ids.get(self._func_key(f))
                                        classification = "USER_DEFINED"
                                        resolution_method = "class_method_call"
                                        confidence = "HIGH"
                                        
                                        ev_var = receiver
                                        ev_type = receiver
                                        ev_assign = f"{receiver}.{callee_name}()"
                                        ev_lookup = f"{receiver}.{callee_name}"
                                        break
                    # Case 2: Module-level function call (e.g. math_utils.quad())
                    else:
                        rec_path = path_by_file_id.get(rec_id)
                        if rec_path and rec_path in symbol_tables:
                            if callee_name in symbol_tables[rec_path]:
                                resolved_target_id = symbol_tables[rec_path][callee_name]
                                classification = "USER_DEFINED"
                                resolution_method = "module_resolution"
                                confidence = "HIGH"
                                
                                ev_var = receiver
                                ev_lookup = f"{receiver}.{callee_name}"
                
                if not resolved_target_id:
                    classification = "UNRESOLVED_MEMBER_CALL"
                    resolution_method = "unresolved"
                    confidence = "NONE"

            # Fallbacks for calls the rules above leave unresolved
            if not resolved_target_id and callee_name:
                fb_id, fb_method = None, None
                caller_fn = _closest_preceding_func(call_file, call.get("line", 0))
                if call_type == "identifier":
                    # Same package / directory needs no import (Go, Java, Kotlin, C#)
                    for mate in _package_mates(call_file):
                        if callee_name in own_defs.get(mate, {}):
                            fb_id, fb_method = own_defs[mate][callee_name], "same_package"
                            break
                    # Unqualified call to a method of the caller's own class (Java, C#, Kotlin, C++)
                    if not fb_id and caller_fn and caller_fn.get("classname"):
                        fb_id = _method_in_class(caller_fn["classname"], callee_name, call_file)
                        fb_method = "own_class_method" if fb_id else None
                elif call_type == "attribute" and receiver and receiver != "<expr>":
                    if receiver in ("self", "cls", "this", "$this"):
                        if caller_fn and caller_fn.get("classname"):
                            fb_id = _method_in_class(caller_fn["classname"], callee_name, call_file)
                            fb_method = "self_method" if fb_id else None
                    elif receiver == "super" and caller_fn and caller_fn.get("classname"):
                        for base in bases_of.get(caller_fn["classname"], []):
                            fb_id = _method_in_class(base.split("<")[0].split(".")[-1], callee_name, call_file)
                            if fb_id:
                                fb_method = "super_method"
                                break
                    else:
                        # Typed variable (Java declarations) or a class name (static call)
                        var_types = (meta_by_path.get(call_file) or {}).get("var_types") or {}
                        rtype = var_types.get(receiver) or (receiver if receiver[:1].isupper() else "")
                        if rtype:
                            fb_id = _method_in_class(rtype, callee_name, call_file)
                            if not fb_id:
                                # Static/companion function defined at top level of the class file
                                for cf in _class_files(rtype, call_file):
                                    fb_id = own_defs.get(cf, {}).get(callee_name)
                                    if fb_id:
                                        break
                            fb_method = "typed_receiver" if fb_id else None
                        # Go / Rust / Ruby: receiver is an imported package or module
                        if not fb_id:
                            bound = symbol_tables.get(call_file, {}).get(receiver, "")
                            if bound.startswith("file:"):
                                pkg_file = path_by_file_id.get(bound)
                                for cand in ([pkg_file] if pkg_file else []) + (_package_mates(pkg_file) if pkg_file else []):
                                    if callee_name in own_defs.get(cand, {}):
                                        fb_id, fb_method = own_defs[cand][callee_name], "package_member"
                                        break
                if not fb_id and call_type == "attribute" and receiver not in ("super", "super()"):
                    fb_id = _unique_name_target(callee_name, call_file, receiver or "")
                    fb_method = "unique_name" if fb_id else None
                if fb_id:
                    resolved_target_id = fb_id
                    classification = "USER_DEFINED"
                    resolution_method = fb_method or "fallback"
                    confidence = ("HIGH" if fb_method in ("same_package", "self_method", "own_class_method", "package_member")
                                  else "LOW" if fb_method == "unique_name" else "MEDIUM")

            # Log resolution
            if resolved_target_id:
                parts = resolved_target_id.split(":")
                target_file_path = parts[2] if len(parts) >= 3 else ""
                target_rel = os.path.relpath(target_file_path, repo_name).replace("\\", "/") if target_file_path else ""

                if resolved_target_id.startswith("func:") or resolved_target_id.startswith("class:"):
                    for caller_id in caller_ids:
                        if caller_id != resolved_target_id:
                            edge_properties = {
                                "source": caller_id,
                                "target": resolved_target_id,
                                "type": "FUNCTION_CALLS_FUNCTION",
                                "confidence": confidence,
                                "resolution_method": resolution_method,
                                "resolved": True
                            }
                            if ev_var:
                                edge_properties["evidence_variable"] = ev_var
                            if ev_type:
                                edge_properties["evidence_type"] = ev_type
                            if ev_assign:
                                edge_properties["evidence_assignment"] = ev_assign
                            if ev_lookup:
                                edge_properties["evidence_lookup"] = ev_lookup
                            call_rels.append(edge_properties)
                
                diag_item = {
                    "name": callee_name,
                    "source_file": call_file,
                    "resolved": True,
                    "classification": classification,
                    "target_id": resolved_target_id,
                    "target_file": target_rel,
                    "resolution_method": resolution_method
                }
                if ev_var:
                    diag_item["evidence_variable"] = ev_var
                if ev_type:
                    diag_item["evidence_type"] = ev_type
                if ev_assign:
                    diag_item["evidence_assignment"] = ev_assign
                if ev_lookup:
                    diag_item["evidence_lookup"] = ev_lookup
                parsed_output["resolved_calls_diagnostics"].append(diag_item)
            else:
                parsed_output["resolved_calls_diagnostics"].append({
                    "name": callee_name,
                    "source_file": call_file,
                    "resolved": False,
                    "classification": classification,
                    "resolution_method": "unresolved"
                })

        # Diagnostics & Deduplication
        all_rels = (
            repo_file_rels +
            file_func_rels +
            file_class_rels +
            file_import_rels +
            inheritance_rels +
            call_rels +
            class_func_rels +
            file_imports_file_rels
        )
        total_relationships_count = len(all_rels)

        unique_rels_dict = {}
        duplicates_removed = 0
        for r in all_rels:
            key = (r["source"], r["target"], r["type"], analysis_id)
            if key not in unique_rels_dict:
                unique_rels_dict[key] = r
            else:
                duplicates_removed += 1

        repo_file_rels_dedup = []
        file_func_rels_dedup = []
        file_class_rels_dedup = []
        file_import_rels_dedup = []
        inheritance_rels_dedup = []
        call_rels_dedup = []
        class_func_rels_dedup = []
        file_imports_file_rels_dedup = []

        for r in unique_rels_dict.values():
            rtype = r["type"]
            if rtype == "REPOSITORY_CONTAINS_FILE":
                repo_file_rels_dedup.append(r)
            elif rtype == "FILE_CONTAINS_FUNCTION":
                file_func_rels_dedup.append(r)
            elif rtype == "FILE_CONTAINS_CLASS":
                file_class_rels_dedup.append(r)
            elif rtype == "FILE_IMPORTS_MODULE":
                file_import_rels_dedup.append(r)
            elif rtype == "CLASS_INHERITS_CLASS":
                inheritance_rels_dedup.append(r)
            elif rtype == "FUNCTION_CALLS_FUNCTION":
                call_rels_dedup.append(r)
            elif rtype == "CLASS_CONTAINS_FUNCTION":
                class_func_rels_dedup.append(r)
            elif rtype == "FILE_IMPORTS_FILE":
                file_imports_file_rels_dedup.append(r)

        # Output exact diagnostics format
        logger.info(
            "[GRAPH_STORE] nodes=%d relationships=%d unique_relationships=%d duplicates_removed=%d",
            node_counts,
            total_relationships_count,
            len(unique_rels_dict),
            duplicates_removed
        )
        print(f"[GRAPH_STORE] nodes={node_counts}")
        print(f"[GRAPH_STORE] relationships={total_relationships_count}")
        print(f"[GRAPH_STORE] unique_relationships={len(unique_rels_dict)}")
        print(f"[GRAPH_STORE] duplicates_removed={duplicates_removed}")

        # Storing diagnostics metrics back into parsed_output for routes.py output/observability
        parsed_output["nodes_written"] = node_counts
        parsed_output["relationships_written"] = len(unique_rels_dict)
        parsed_output["duplicates_removed"] = duplicates_removed

        # Batch write relationships using UNWIND
        self._batch_merge_relationships(analysis_id, "Repository", "File", "REPOSITORY_CONTAINS_FILE", repo_file_rels_dedup)
        self._batch_merge_relationships(analysis_id, "File", "Function", "FILE_CONTAINS_FUNCTION", file_func_rels_dedup)
        self._batch_merge_relationships(analysis_id, "File", "Class", "FILE_CONTAINS_CLASS", file_class_rels_dedup)
        self._batch_merge_relationships(analysis_id, "File", "Import", "FILE_IMPORTS_MODULE", file_import_rels_dedup)
        self._batch_merge_relationships(analysis_id, "Class", "Class", "CLASS_INHERITS_CLASS", inheritance_rels_dedup)
        # Instantiating a class (`Flask(...)`, `new Foo()`) calls its constructor;
        # classes without one keep the edge on the class node. (Previously these
        # edges were dropped: the writer only matched Function → Function.)
        ctor_of_class: Dict[str, str] = {}
        for cls in classes_list:
            cid = class_node_ids.get(self._class_key(cls))
            own = methods_of.get((cls.get("file", ""), cls.get("name", "")), {})
            for ctor_name in ("__init__", "constructor", cls.get("name", "")):
                if cid and ctor_name in own:
                    ctor_of_class[cid] = own[ctor_name]
                    break
        for r in call_rels_dedup:
            tgt = str(r.get("target", ""))
            if tgt.startswith("class:") and tgt in ctor_of_class and ctor_of_class[tgt] != r.get("source"):
                r["target"] = ctor_of_class[tgt]
                r["instantiates"] = tgt
        # Calls made at module / script top level have the file as caller
        def _calls(src_prefix: str, dst_prefix: str, rel_type: str) -> List[Dict[str, Any]]:
            return [{**r, "type": rel_type} for r in call_rels_dedup
                    if str(r.get("source", "")).startswith(src_prefix) and str(r.get("target", "")).startswith(dst_prefix)]
        self._batch_merge_relationships(analysis_id, "Function", "Function", "FUNCTION_CALLS_FUNCTION", _calls("func:", "func:", "FUNCTION_CALLS_FUNCTION"))
        self._batch_merge_relationships(analysis_id, "Function", "Class", "FUNCTION_CALLS_FUNCTION", _calls("func:", "class:", "FUNCTION_CALLS_FUNCTION"))
        self._batch_merge_relationships(analysis_id, "File", "Function", "FILE_CALLS_FUNCTION", _calls("file:", "func:", "FILE_CALLS_FUNCTION"))
        self._batch_merge_relationships(analysis_id, "File", "Class", "FILE_CALLS_FUNCTION", _calls("file:", "class:", "FILE_CALLS_FUNCTION"))
        self._batch_merge_relationships(analysis_id, "Class", "Function", "CLASS_CONTAINS_FUNCTION", class_func_rels_dedup)
        self._batch_merge_relationships(analysis_id, "File", "File", "FILE_IMPORTS_FILE", file_imports_file_rels_dedup)

        # Ingest Git history if it exists
        repo_path = parsed_output.get("repository", "")
        if repo_path:
            self.store_git_history(analysis_id, repo_path)

        logger.info("Graph stored for analysis_id=%s", analysis_id)

    def store_git_history(self, analysis_id: str, repo_path: str) -> None:
        """
        Extract commits, developers, changed files, and link them inside Neo4j.
        """
        logger.info("[GIT_HISTORY] extraction started")
        logger.info("[GIT_HISTORY] repository path: %s", repo_path)
        logger.info("[GIT_HISTORY] repository ID: repo:%s", analysis_id)
        logger.info("[GIT_HISTORY] analysis ID: %s", analysis_id)

        from app.services.git_history_service import is_git_repository, extract_git_history
        if not is_git_repository(repo_path):
            logger.warning("[GIT_HISTORY] path %s is not a valid git repository", repo_path)
            return

        commits = extract_git_history(repo_path, max_commits=100)
        logger.info("[GIT_HISTORY] extracted %d commits", len(commits))
        if not commits:
            return

        logger.info("[GIT_HISTORY] persisting %d commits to Neo4j", len(commits))

        # 1. Merge Developers
        devs_batch = []
        seen_emails = set()
        for c in commits:
            email = c["author_email"]
            if email and email not in seen_emails:
                seen_emails.add(email)
                devs_batch.append({
                    "name": c["author_name"],
                    "email": email
                })
        if devs_batch:
            query = """
            UNWIND $batch AS dev
            MERGE (d:Developer {email: dev.email})
            ON CREATE SET d.name = dev.name
            """
            self._client.run_write_query(query, {"batch": devs_batch})

        # 2. Merge Commits
        commits_batch = []
        for c in commits:
            commits_batch.append({
                "hash": c["hash"],
                "short_hash": c["short_hash"],
                "message": c["message"],
                "author_name": c["author_name"],
                "author_email": c["author_email"],
                "committer_name": c["committer_name"],
                "timestamp": c["timestamp"],
                "insertions": c["insertions"],
                "deletions": c["deletions"],
                "analysis_id": analysis_id
            })
        if commits_batch:
            query = """
            UNWIND $batch AS c
            MERGE (co:Commit {hash: c.hash})
            ON CREATE SET co.short_hash = c.short_hash,
                          co.message = c.message,
                          co.author_name = c.author_name,
                          co.author_email = c.author_email,
                          co.committer_name = c.committer_name,
                          co.timestamp = c.timestamp,
                          co.insertions = c.insertions,
                          co.deletions = c.deletions,
                          co.analysis_id = c.analysis_id
            """
            self._client.run_write_query(query, {"batch": commits_batch})

        # 3. Link Commit -> Developer AUTHORED_BY
        auth_batch = []
        for c in commits:
            auth_batch.append({
                "commit_hash": c["hash"],
                "email": c["author_email"]
            })
        if auth_batch:
            query = """
            UNWIND $batch AS item
            MATCH (co:Commit {hash: item.commit_hash})
            MATCH (d:Developer {email: item.email})
            MERGE (co)-[:AUTHORED_BY]->(d)
            """
            self._client.run_write_query(query, {"batch": auth_batch})

        # 4. Link Repository -> Commit HAS_COMMIT
        repo_commit_batch = [{"repo_id": f"repo:{analysis_id}", "commit_hash": c["hash"]} for c in commits]
        if repo_commit_batch:
            query = """
            UNWIND $batch AS item
            MERGE (repo:Repository {id: item.repo_id})
            WITH item, repo
            MATCH (co:Commit {hash: item.commit_hash})
            MERGE (repo)-[:HAS_COMMIT]->(co)
            """
            self._client.run_write_query(query, {"batch": repo_commit_batch})

        # 5. Link Commit -> File CHANGED
        changed_batch = []
        for c in commits:
            for f in c["changed_files"]:
                rel_path = f["path"]
                historical_path = os.path.join(repo_path, rel_path)
                file_id = f"file:{analysis_id}:{historical_path}"
                changed_batch.append({
                    "commit_hash": c["hash"],
                    "file_id": file_id,
                    "rel_path": rel_path,
                    "historical_path": historical_path,
                    "change_type": f["change_type"],
                    "insertions": f["insertions"],
                    "deletions": f["deletions"],
                    "analysis_id": analysis_id
                })
        if changed_batch:
            query = """
            UNWIND $batch AS item
            MERGE (f:File {id: item.file_id})
            ON CREATE SET f.analysis_id = item.analysis_id,
                          f.rel_path = item.rel_path,
                          f.path = item.historical_path,
                          f.exists_in_current_snapshot = false
            
            WITH item, f
            MATCH (co:Commit {hash: item.commit_hash})
            MERGE (co)-[r:CHANGED]->(f)
            SET r.change_type = item.change_type,
                r.insertions = item.insertions,
                r.deletions = item.deletions
            """
            self._client.run_write_query(query, {"batch": changed_batch})

        # 6. Link Commits to their parents: Commit -> Commit PARENT_OF
        parent_batch = []
        for c in commits:
            for parent_hash in c["parent_hashes"]:
                parent_batch.append({
                    "parent_hash": parent_hash,
                    "child_hash": c["hash"]
                })
        if parent_batch:
            query = """
            UNWIND $batch AS item
            MATCH (parent:Commit {hash: item.parent_hash})
            MATCH (child:Commit {hash: item.child_hash})
            MERGE (parent)-[:PARENT_OF]->(child)
            """
            self._client.run_write_query(query, {"batch": parent_batch})

        logger.info("[GIT_HISTORY] persisted %d commits", len(commits))

    def get_commits_for_analysis(
        self,
        analysis_id: str,
        q: Optional[str] = None,
        author: Optional[str] = None,
        commit_hash: Optional[str] = None,
        limit: int = 50,
        offset: int = 0
    ) -> Dict[str, Any]:
        """
        Retrieve commits and changed files for a repository analysis under Neo4j,
        supporting pagination and search filters (message, author, hash).
        """
        repo_id = f"repo:{analysis_id}"
        
        # 1. Get total count of matching commits
        count_query = """
        MATCH (repo:Repository {id: $repo_id})-[:HAS_COMMIT]->(c:Commit)
        WHERE ($q IS NULL OR toLower(c.message) CONTAINS toLower($q))
          AND ($author IS NULL OR toLower(c.author_name) CONTAINS toLower($author) OR toLower(c.author_email) CONTAINS toLower($author))
          AND ($hash IS NULL OR c.hash STARTS WITH $hash)
        RETURN count(c) as total
        """
        count_res = self._client.run_query(count_query, {
            "repo_id": repo_id,
            "q": q or None,
            "author": author or None,
            "hash": commit_hash or None
        })
        total = count_res[0]["total"] if count_res else 0

        if total == 0:
            return {"commits": [], "total": 0}

        # 2. Retrieve page of commits
        query = """
        MATCH (repo:Repository {id: $repo_id})-[:HAS_COMMIT]->(c:Commit)
        WHERE ($q IS NULL OR toLower(c.message) CONTAINS toLower($q))
          AND ($author IS NULL OR toLower(c.author_name) CONTAINS toLower($author) OR toLower(c.author_email) CONTAINS toLower($author))
          AND ($hash IS NULL OR c.hash STARTS WITH $hash)
        
        WITH c
        ORDER BY c.timestamp DESC
        SKIP $offset LIMIT $limit
        
        OPTIONAL MATCH (c)-[r:CHANGED]->(f:File)
        WITH c, collect({
            path: f.rel_path,
            change_type: r.change_type,
            insertions: r.insertions,
            deletions: r.deletions
        }) AS changed_files
        
        RETURN {
            hash: c.hash,
            short_hash: c.short_hash,
            message: c.message,
            author_name: c.author_name,
            author_email: c.author_email,
            timestamp: c.timestamp,
            insertions: c.insertions,
            deletions: c.deletions,
            changed_files: [f IN changed_files WHERE f.path IS NOT NULL]
        } AS commit_data
        """
        commits_res = self._client.run_query(query, {
            "repo_id": repo_id,
            "q": q or None,
            "author": author or None,
            "hash": commit_hash or None,
            "limit": limit,
            "offset": offset
        })
        
        commits = [item["commit_data"] for item in commits_res]
        return {"commits": commits, "total": total}

    # ------------------------------------------------------------------
    # Public read API
    # ------------------------------------------------------------------

    def get_graph_for_analysis(
        self,
        analysis_id: str,
        include_imports: bool = False,
        include_history: bool = False,
    ) -> Dict[str, Any]:
        """
        Retrieve the nodes and relationships for a given analysis run,
        formatted for frontend graph visualisation.

        By default this leaves out external module Import nodes (and their
        FILE_IMPORTS_MODULE edges) and File nodes known only from git history,
        which together made up most of the payload on large repositories.

        Returns:
            {
              "nodes": [{"id", "type", "label", "metadata"}, ...],
              "edges": [{"id", "source", "target", "type"}, ...],
            }
        """
        nodes = self._fetch_nodes(analysis_id, include_imports, include_history)
        edges = self._fetch_edges(analysis_id, include_imports, include_history)
        return {"nodes": nodes, "edges": edges}

    def clear_graph_for_analysis(self, analysis_id: str) -> None:
        """
        Delete all nodes (and their relationships) tagged with the given
        analysis_id.  Other analyses are untouched.
        """
        query = """
        MATCH (n {analysis_id: $analysis_id})
        DETACH DELETE n
        """
        self._client.run_write_query(query, {"analysis_id": analysis_id})
        # Drop the explorer's cached copy of this graph (see routes.graph_real)
        try:
            from app.core.config import settings
            for cached in (settings.storage_dir / "graph_cache").glob(f"{analysis_id}-*.json.gz"):
                cached.unlink(missing_ok=True)
        except Exception as exc:  # the cache is only an optimisation
            logger.warning("Could not clear graph cache for %s: %s", analysis_id, exc)
        logger.info("Cleared graph for analysis_id=%s", analysis_id)

    # ------------------------------------------------------------------
    # Private – node merges
    # ------------------------------------------------------------------

    def _merge_repository(
        self,
        analysis_id: str,
        repo_name: str,
        parsed_output: Dict[str, Any],
    ) -> str:
        node_id = f"repo:{analysis_id}"
        summary = parsed_output.get("summary", {})
        timing = parsed_output.get("timing_metrics", {})
        readme_content = parsed_output.get("readme_content", "") or ""
        manifest_files = list((parsed_output.get("manifest_content") or {}).keys())
        coverage = parsed_output.get("coverage") or summary.get("coverage") or {}
        query = """
        MERGE (r:Repository {id: $id})
        SET r.analysis_id    = $analysis_id,
            r.name           = $repo_name,
            r.total_files    = $total_files,
            r.total_functions= $total_functions,
            r.total_classes  = $total_classes,
            r.total_imports  = $total_imports,
            r.cloneTimeMs    = $clone_time,
            r.parseTimeMs    = $parse_time,
            r.graphStoreTimeMs = $graph_store_time,
            r.gitActivityTimeMs = $git_activity_time,
            r.totalAnalysisTimeMs = $total_analysis_time,
            r.readme_content = $readme_content,
            r.manifest_files = $manifest_files,
            r.manifest_json  = $manifest_json,
            r.source_files_found     = $source_files_found,
            r.files_analyzed         = $files_analyzed,
            r.excluded_tests_docs    = $excluded_tests_docs,
            r.skipped_over_limit     = $skipped_over_limit,
            r.file_limit             = $file_limit,
            r.include_tests_and_docs = $include_tests_and_docs,
            r.total_files_found      = $total_files_found,
            r.source_files_analyzed  = $source_files_analyzed,
            r.test_files_analyzed    = $test_files_analyzed,
            r.docs_files_analyzed    = $docs_files_analyzed,
            r.failed_files           = $failed_files,
            r.unsupported_json       = $unsupported_json
        RETURN r.id AS id
        """
        self._client.run_write_query(
            query,
            {
                "id": node_id,
                "analysis_id": analysis_id,
                "repo_name": repo_name,
                "total_files": summary.get("total_files", 0),
                "total_functions": summary.get("total_functions", 0),
                "total_classes": summary.get("total_classes", 0),
                "total_imports": summary.get("total_imports", 0),
                "clone_time": timing.get("cloneTimeMs", 0),
                "parse_time": timing.get("parseTimeMs", 0),
                "graph_store_time": timing.get("graphStoreTimeMs", 0),
                "git_activity_time": timing.get("gitActivityTimeMs", 0),
                "total_analysis_time": timing.get("totalAnalysisTimeMs", 0),
                "readme_content": readme_content[:8000],
                "manifest_files": manifest_files,
                "manifest_json": json.dumps(parsed_output.get("manifest_content") or {})[:120000],
                "source_files_found": coverage.get("sourceFilesFound"),
                "files_analyzed": coverage.get("filesAnalyzed"),
                "excluded_tests_docs": coverage.get("excludedTestsAndDocs"),
                "skipped_over_limit": coverage.get("skippedOverLimit"),
                "file_limit": coverage.get("fileLimit"),
                "include_tests_and_docs": coverage.get("includeTestsAndDocs"),
                "total_files_found": coverage.get("totalFilesFound"),
                "source_files_analyzed": coverage.get("sourceFilesAnalyzed"),
                "test_files_analyzed": coverage.get("testFilesAnalyzed"),
                "docs_files_analyzed": coverage.get("docsFilesAnalyzed"),
                "failed_files": coverage.get("failedFiles"),
                "unsupported_json": json.dumps(coverage.get("unsupportedCodeFiles") or {}),
            },
        )
        return node_id

    def _merge_file(
        self, analysis_id: str, repo_name: str, file_info: Dict[str, Any]
    ) -> str:
        node_id = f"file:{analysis_id}:{file_info['path']}"
        query = """
        MERGE (f:File {id: $id})
        SET f.analysis_id      = $analysis_id,
            f.repo_name        = $repo_name,
            f.path             = $path,
            f.rel_path         = $rel_path,
            f.functions_count  = $functions_count,
            f.classes_count    = $classes_count,
            f.imports_count    = $imports_count
        RETURN f.id AS id
        """
        self._client.run_write_query(
            query,
            {
                "id": node_id,
                "analysis_id": analysis_id,
                "repo_name": repo_name,
                "path": file_info.get("path", ""),
                "rel_path": file_info.get("rel_path", ""),
                "functions_count": file_info.get("functions_count", 0),
                "classes_count": file_info.get("classes_count", 0),
                "imports_count": file_info.get("imports_count", 0),
            },
        )
        return node_id

    def _merge_function(self, analysis_id: str, func: Dict[str, Any]) -> str:
        node_id = f"func:{analysis_id}:{func.get('file','')}:{func.get('name','')}"
        query = """
        MERGE (fn:Function {id: $id})
        SET fn.analysis_id = $analysis_id,
            fn.name        = $name,
            fn.file_path   = $file_path,
            fn.line_number = $line_number,
            fn.params      = $params,
            fn.decorators  = $decorators
        RETURN fn.id AS id
        """
        self._client.run_write_query(
            query,
            {
                "id": node_id,
                "analysis_id": analysis_id,
                "name": func.get("name", ""),
                "file_path": func.get("file", ""),
                "line_number": func.get("line", 0),
                "params": func.get("params", []),
                "decorators": func.get("decorators", []),
            },
        )
        return node_id

    def _merge_class(self, analysis_id: str, cls: Dict[str, Any]) -> str:
        node_id = f"class:{analysis_id}:{cls.get('file','')}:{cls.get('name','')}"
        query = """
        MERGE (c:Class {id: $id})
        SET c.analysis_id = $analysis_id,
            c.name        = $name,
            c.file_path   = $file_path,
            c.line_number = $line_number,
            c.bases       = $bases,
            c.methods     = $methods
        RETURN c.id AS id
        """
        self._client.run_write_query(
            query,
            {
                "id": node_id,
                "analysis_id": analysis_id,
                "name": cls.get("name", ""),
                "file_path": cls.get("file", ""),
                "line_number": cls.get("line", 0),
                "bases": cls.get("bases", []),
                "methods": cls.get("methods", []),
            },
        )
        return node_id

    def _merge_import(self, analysis_id: str, imp: Dict[str, Any]) -> str:
        module = imp.get("module", "")
        file_path = imp.get("file", "")
        node_id = f"import:{analysis_id}:{file_path}:{module}"
        query = """
        MERGE (i:Import {id: $id})
        SET i.analysis_id = $analysis_id,
            i.module      = $module,
            i.import_type = $import_type,
            i.names       = $names,
            i.file_path   = $file_path
        RETURN i.id AS id
        """
        self._client.run_write_query(
            query,
            {
                "id": node_id,
                "analysis_id": analysis_id,
                "module": module,
                "import_type": imp.get("type", "import"),
                "names": imp.get("names", []),
                "file_path": file_path,
            },
        )
        return node_id

    # ------------------------------------------------------------------
    # Private – relationship merges
    # ------------------------------------------------------------------

    def _merge_repo_file_rel(
        self, analysis_id: str, repo_node_id: str, file_node_id: str
    ) -> None:
        query = """
        MATCH (r:Repository {id: $repo_id, analysis_id: $analysis_id})
        MATCH (f:File       {id: $file_id, analysis_id: $analysis_id})
        MERGE (r)-[:REPOSITORY_CONTAINS_FILE]->(f)
        """
        self._client.run_write_query(
            query,
            {
                "repo_id": repo_node_id,
                "file_id": file_node_id,
                "analysis_id": analysis_id,
            },
        )

    def _merge_file_func_rel(
        self, analysis_id: str, file_node_id: str, func_node_id: str
    ) -> None:
        query = """
        MATCH (f:File     {id: $file_id, analysis_id: $analysis_id})
        MATCH (fn:Function{id: $func_id, analysis_id: $analysis_id})
        MERGE (f)-[:FILE_CONTAINS_FUNCTION]->(fn)
        """
        self._client.run_write_query(
            query,
            {
                "file_id": file_node_id,
                "func_id": func_node_id,
                "analysis_id": analysis_id,
            },
        )

    def _merge_file_class_rel(
        self, analysis_id: str, file_node_id: str, class_node_id: str
    ) -> None:
        query = """
        MATCH (f:File  {id: $file_id,  analysis_id: $analysis_id})
        MATCH (c:Class {id: $class_id, analysis_id: $analysis_id})
        MERGE (f)-[:FILE_CONTAINS_CLASS]->(c)
        """
        self._client.run_write_query(
            query,
            {
                "file_id": file_node_id,
                "class_id": class_node_id,
                "analysis_id": analysis_id,
            },
        )

    def _merge_file_import_rel(
        self, analysis_id: str, file_node_id: str, import_node_id: str
    ) -> None:
        query = """
        MATCH (f:File   {id: $file_id,   analysis_id: $analysis_id})
        MATCH (i:Import {id: $import_id, analysis_id: $analysis_id})
        MERGE (f)-[:FILE_IMPORTS_MODULE]->(i)
        """
        self._client.run_write_query(
            query,
            {
                "file_id": file_node_id,
                "import_id": import_node_id,
                "analysis_id": analysis_id,
            },
        )

    def _merge_inheritance(
        self,
        analysis_id: str,
        inh: Dict[str, Any],
        class_node_ids: Dict[str, str],
    ) -> None:
        child_name = inh.get("class", "")
        for base_name in inh.get("inherits_from", []):
            # Try to resolve both ends from the already-stored classes
            child_id = self._find_class_id(analysis_id, child_name, class_node_ids)
            base_id = self._find_class_id(analysis_id, base_name, class_node_ids)
            if child_id and base_id:
                query = """
                MATCH (child:Class {id: $child_id, analysis_id: $analysis_id})
                MATCH (base:Class  {id: $base_id,  analysis_id: $analysis_id})
                MERGE (child)-[:CLASS_INHERITS_CLASS]->(base)
                """
                self._client.run_write_query(
                    query,
                    {
                        "child_id": child_id,
                        "base_id": base_id,
                        "analysis_id": analysis_id,
                    },
                )

    def _merge_call_relationships(
        self,
        analysis_id: str,
        calls: List[Dict[str, Any]],
        func_node_ids: Dict[str, str],
    ) -> None:
        """
        Store FUNCTION_CALLS_FUNCTION edges where both caller and callee
        names can be matched to known function nodes for this analysis.
        """
        # Build a name → list-of-ids map (same name may exist in multiple files)
        name_to_ids: Dict[str, List[str]] = {}
        for key, node_id in func_node_ids.items():
            # key format: "func:<analysis_id>:<file>:<name>"
            parts = key.split(":")
            func_name = parts[-1] if parts else key
            name_to_ids.setdefault(func_name, []).append(node_id)

        for call in calls:
            callee_name = call.get("name", "")
            if not callee_name or callee_name not in name_to_ids:
                continue

            callee_ids = name_to_ids[callee_name]

            # For each function that calls this callee (heuristic: all funcs
            # in the same file as the call record)
            call_file = call.get("file", "")
            caller_ids = [
                nid
                for key, nid in func_node_ids.items()
                if call_file and call_file in key
            ]

            for caller_id in caller_ids:
                for callee_id in callee_ids:
                    if caller_id == callee_id:
                        continue
                    query = """
                    MATCH (caller:Function {id: $caller_id, analysis_id: $aid})
                    MATCH (callee:Function {id: $callee_id, analysis_id: $aid})
                    MERGE (caller)-[:FUNCTION_CALLS_FUNCTION]->(callee)
                    """
                    try:
                        self._client.run_write_query(
                            query,
                            {
                                "caller_id": caller_id,
                                "callee_id": callee_id,
                                "aid": analysis_id,
                            },
                        )
                    except Exception as exc:
                        logger.warning(
                            "Could not create call edge %s→%s: %s",
                            caller_id,
                            callee_id,
                            exc,
                        )

    # ------------------------------------------------------------------
    # Private – fetch helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _graph_node_filter(var: str) -> str:
        """Cypher condition that keeps a node in the explorer graph."""
        return (
            f"NOT labels({var})[0] = 'Commit' "
            f"AND ($include_imports OR NOT labels({var})[0] = 'Import') "
            f"AND ($include_history OR NOT labels({var})[0] = 'File' "
            f"OR coalesce({var}.exists_in_current_snapshot, false) = true)"
        )

    def _fetch_nodes(self, analysis_id: str, include_imports: bool = False, include_history: bool = False) -> List[Dict[str, Any]]:
        # Match per label so Neo4j uses the (label, analysis_id) indexes; an
        # unlabelled property match scans every node of every analysis.
        query = """
        CALL {
            MATCH (n:Repository {analysis_id: $analysis_id}) RETURN n
            UNION ALL
            MATCH (n:File {analysis_id: $analysis_id})
            WHERE $include_history OR coalesce(n.exists_in_current_snapshot, false) = true
            RETURN n
            UNION ALL
            MATCH (n:Function {analysis_id: $analysis_id}) RETURN n
            UNION ALL
            MATCH (n:Class {analysis_id: $analysis_id}) RETURN n
            UNION ALL
            MATCH (n:Import {analysis_id: $analysis_id}) WHERE $include_imports RETURN n
        }
        WITH n
        RETURN
            n.id          AS id,
            labels(n)[0]  AS type,
            CASE labels(n)[0]
                WHEN 'Repository' THEN n.name
                WHEN 'File'       THEN n.rel_path
                WHEN 'Function'   THEN n.name
                WHEN 'Class'      THEN n.name
                WHEN 'Import'     THEN n.module
                ELSE n.id
            END AS label,
            properties(n) AS metadata
        """
        raw = self._client.run_query(query, {
            "analysis_id": analysis_id,
            "include_imports": include_imports,
            "include_history": include_history,
        })
        nodes = []
        for row in raw:
            node_type = (row.get("type") or "unknown").lower()
            metadata = dict(row.get("metadata") or {})
            # Remove redundant top-level fields already exposed on the node
            metadata.pop("id", None)
            metadata.pop("analysis_id", None)
            # Drop empty values to keep the payload small on large repositories
            metadata = {k: v for k, v in metadata.items() if v not in ("", None, [])}
            nodes.append(
                {
                    "id": row.get("id", ""),
                    "type": node_type,
                    "label": row.get("label", ""),
                    "metadata": metadata,
                }
            )
        return nodes

    def _fetch_edges(self, analysis_id: str, include_imports: bool = False, include_history: bool = False) -> List[Dict[str, Any]]:
        # Start from labelled, indexed nodes (see _fetch_nodes); Import and
        # Commit nodes never have outgoing explorer edges.
        query = """
        CALL {
            MATCH (a:Repository {analysis_id: $analysis_id}) RETURN a
            UNION ALL
            MATCH (a:File {analysis_id: $analysis_id})
            WHERE $include_history OR coalesce(a.exists_in_current_snapshot, false) = true
            RETURN a
            UNION ALL
            MATCH (a:Function {analysis_id: $analysis_id}) RETURN a
            UNION ALL
            MATCH (a:Class {analysis_id: $analysis_id}) RETURN a
        }
        MATCH (a)-[r]->(b)
        WHERE b.analysis_id = $analysis_id AND """ + self._graph_node_filter("b") + """
        RETURN
            a.id          AS source,
            b.id          AS target,
            type(r)       AS rel_type,
            properties(r) AS properties
        """
        raw = self._client.run_query(query, {
            "analysis_id": analysis_id,
            "include_imports": include_imports,
            "include_history": include_history,
        })
        edges = []
        for row in raw:
            source = row.get("source", "")
            target = row.get("target", "")
            rel_type = row.get("rel_type", "")
            edge_id = f"{source}-{rel_type}-{target}"
            edges.append(
                {
                    "id": edge_id,
                    "source": source,
                    "target": target,
                    "type": rel_type,
                    # source/target/type are already on the edge itself
                    "properties": {
                        k: v for k, v in (row.get("properties") or {}).items()
                        if k not in ("source", "target", "type")
                    },
                }
            )
        return edges

    # ------------------------------------------------------------------
    # Private – utilities
    # ------------------------------------------------------------------

    def get_semantic_search(self, analysis_id: str, query: str, limit: int = 50) -> List[Dict[str, Any]]:
        """Search functions, classes, files, and imports for a given query.

        Supports exact, prefix, and contains (case-insensitive) matching.
        Returns list of results: {type, name, filePath, lineNumber, score, reason}
        """
        q_lower = query.lower()
        results: List[Dict[str, Any]] = []

        # Functions (highest priority)
        fn_query = """
        MATCH (fn:Function {analysis_id: $analysis_id})
        WHERE toLower(fn.name) = $q_lower OR toLower(fn.name) STARTS WITH $q_lower OR toLower(fn.name) CONTAINS $q_lower
        RETURN fn.name AS name, fn.file_path AS filePath, fn.line_number AS lineNumber,
               CASE
                 WHEN toLower(fn.name) = $q_lower THEN 1.0
                 WHEN toLower(fn.name) STARTS WITH $q_lower THEN 0.9
                 ELSE 0.7
               END AS score
        LIMIT $limit
        """
        try:
            fn_rows = self._client.run_query(fn_query, {"analysis_id": analysis_id, "q_lower": q_lower, "limit": limit})
            for r in fn_rows:
                results.append({
                    "type": "function",
                    "name": r.get("name"),
                    "filePath": r.get("filePath") or r.get("file_path") or "",
                    "lineNumber": r.get("lineNumber"),
                    "score": float(r.get("score") or 0),
                    "reason": "Function name matched query",
                })
        except Exception:
            logger.debug("No function matches for semantic search")

        # Classes
        cls_query = """
        MATCH (c:Class {analysis_id: $analysis_id})
        WHERE toLower(c.name) = $q_lower OR toLower(c.name) STARTS WITH $q_lower OR toLower(c.name) CONTAINS $q_lower
        RETURN c.name AS name, c.file_path AS filePath, c.line_number AS lineNumber,
               CASE
                 WHEN toLower(c.name) = $q_lower THEN 1.0
                 WHEN toLower(c.name) STARTS WITH $q_lower THEN 0.9
                 ELSE 0.7
               END AS score
        LIMIT $limit
        """
        try:
            cls_rows = self._client.run_query(cls_query, {"analysis_id": analysis_id, "q_lower": q_lower, "limit": limit})
            for r in cls_rows:
                results.append({
                    "type": "class",
                    "name": r.get("name"),
                    "filePath": r.get("filePath") or "",
                    "lineNumber": r.get("lineNumber"),
                    "score": float(r.get("score") or 0) * 0.95,
                    "reason": "Class name matched query",
                })
        except Exception:
            logger.debug("No class matches for semantic search")

        # Files
        file_query = """
        MATCH (f:File {analysis_id: $analysis_id})
        WHERE toLower(f.rel_path) = $q_lower OR toLower(f.rel_path) STARTS WITH $q_lower OR toLower(f.rel_path) CONTAINS $q_lower OR toLower(f.path) CONTAINS $q_lower
        RETURN f.rel_path AS name, f.path AS filePath,
               CASE
                 WHEN toLower(f.rel_path) = $q_lower THEN 1.0
                 WHEN toLower(f.rel_path) STARTS WITH $q_lower THEN 0.85
                 ELSE 0.65
               END AS score
        LIMIT $limit
        """
        try:
            file_rows = self._client.run_query(file_query, {"analysis_id": analysis_id, "q_lower": q_lower, "limit": limit})
            for r in file_rows:
                results.append({
                    "type": "file",
                    "name": r.get("name"),
                    "filePath": r.get("filePath") or "",
                    "lineNumber": None,
                    "score": float(r.get("score") or 0) * 0.9,
                    "reason": "File path matched query",
                })
        except Exception:
            logger.debug("No file matches for semantic search")

        # Imports / modules
        import_query = """
        MATCH (im:Import {analysis_id: $analysis_id})
        WHERE toLower(im.module) = $q_lower OR toLower(im.module) STARTS WITH $q_lower OR toLower(im.module) CONTAINS $q_lower OR any(n IN im.names WHERE toLower(n) = $q_lower OR toLower(n) CONTAINS $q_lower)
        RETURN im.module AS name, im.file_path AS filePath,
               CASE
                 WHEN toLower(im.module) = $q_lower THEN 1.0
                 WHEN toLower(im.module) STARTS WITH $q_lower THEN 0.8
                 ELSE 0.6
               END AS score
        LIMIT $limit
        """
        try:
            imp_rows = self._client.run_query(import_query, {"analysis_id": analysis_id, "q_lower": q_lower, "limit": limit})
            for r in imp_rows:
                results.append({
                    "type": "import",
                    "name": r.get("name"),
                    "filePath": r.get("filePath") or "",
                    "lineNumber": None,
                    "score": float(r.get("score") or 0) * 0.8,
                    "reason": "Import/module matched query",
                })
        except Exception:
            logger.debug("No import matches for semantic search")

        # Rank results: prefer type priority (function > class > file > import) and score
        priority = {"function": 4, "class": 3, "file": 2, "import": 1}
        results_sorted = sorted(results, key=lambda r: (priority.get(r.get("type"), 0), r.get("score", 0)), reverse=True)

        # Normalize scores to 0..1 and cap
        for r in results_sorted:
            r["score"] = min(1.0, max(0.0, float(r.get("score", 0))))

        return results_sorted[:limit]

    @staticmethod
    def _func_key(func: Dict[str, Any]) -> str:
        return f"func:{{analysis_id}}:{func.get('file','')}:{func.get('_uid') or func.get('name','')}"


    @staticmethod
    def _class_key(cls: Dict[str, Any]) -> str:
        return f"class:{{analysis_id}}:{cls.get('file','')}:{cls.get('name','')}"

    @staticmethod
    def _find_class_id(
        analysis_id: str, class_name: str, class_node_ids: Dict[str, str], prefer_file: Optional[str] = None
    ) -> Optional[str]:
        """Resolve a class name to its Neo4j node id (the same file first)."""
        if prefer_file:
            exact = class_node_ids.get(f"class:{{analysis_id}}:{prefer_file}:{class_name}")
            if exact:
                return exact
        for key, node_id in class_node_ids.items():
            if key.endswith(f":{class_name}"):
                return node_id
        return None

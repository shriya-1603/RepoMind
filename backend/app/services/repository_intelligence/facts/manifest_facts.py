"""Facts read from a repository's own manifest files and README.

These are what the project says about itself: its name, description,
runtime dependencies and command-line entry points. They replace guesses that
came from fixed templates (every repo used to be described as "standard
command-line routines" with "Standard Library" integrations).
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

# Friendly names for well-known dependencies, by normalised package name.
# (name, category)
KNOWN_DEPENDENCIES: Dict[str, tuple] = {
    # Web / API
    "express": ("Express", "web_server"), "fastify": ("Fastify", "web_server"), "koa": ("Koa", "web_server"),
    "@nestjs/core": ("NestJS", "web_server"), "hono": ("Hono", "web_server"),
    "flask": ("Flask", "web_server"), "django": ("Django", "web_server"), "fastapi": ("FastAPI", "web_server"),
    "starlette": ("Starlette", "web_server"), "aiohttp": ("aiohttp", "web_server"), "tornado": ("Tornado", "web_server"),
    "werkzeug": ("Werkzeug", "web_server"), "uvicorn": ("Uvicorn", "web_server"), "gunicorn": ("Gunicorn", "web_server"),
    "org.springframework.boot:spring-boot-starter-web": ("Spring Boot Web", "web_server"),
    # Building blocks of HTTP servers/frameworks (what Express itself depends on)
    "router": ("router", "http_server"), "body-parser": ("body-parser", "http_server"), "finalhandler": ("finalhandler", "http_server"),
    "serve-static": ("serve-static", "http_server"), "http-errors": ("http-errors", "http_server"),
    "javax.servlet:javax.servlet-api": ("Servlet API", "http_server"), "jakarta.servlet:jakarta.servlet-api": ("Servlet API", "http_server"),
    # Frontend
    "react": ("React", "frontend"), "react-dom": ("React DOM", "frontend"), "next": ("Next.js", "frontend"),
    "vue": ("Vue", "frontend"), "svelte": ("Svelte", "frontend"), "@angular/core": ("Angular", "frontend"),
    "vite": ("Vite", "build"), "webpack": ("webpack", "build"), "tailwindcss": ("Tailwind CSS", "frontend"),
    # Data / ML
    "torch": ("PyTorch", "ml"), "tensorflow": ("TensorFlow", "ml"), "jax": ("JAX", "ml"), "keras": ("Keras", "ml"),
    "transformers": ("Hugging Face Transformers", "ml"), "scikit-learn": ("scikit-learn", "ml"),
    "numpy": ("NumPy", "data"), "pandas": ("pandas", "data"), "scipy": ("SciPy", "data"),
    "opencv-python": ("OpenCV", "ml"), "langchain": ("LangChain", "ml"), "openai": ("OpenAI SDK", "ai_api"),
    "anthropic": ("Anthropic SDK", "ai_api"), "@anthropic-ai/sdk": ("Anthropic SDK", "ai_api"),
    # Databases / storage
    "neo4j": ("Neo4j", "database"), "neo4j-driver": ("Neo4j", "database"), "redis": ("Redis", "database"),
    "ioredis": ("Redis", "database"), "pg": ("PostgreSQL", "database"), "psycopg2": ("PostgreSQL", "database"),
    "psycopg2-binary": ("PostgreSQL", "database"), "mysql2": ("MySQL", "database"), "mongodb": ("MongoDB", "database"),
    "mongoose": ("MongoDB (Mongoose)", "database"), "sqlalchemy": ("SQLAlchemy", "database"),
    "prisma": ("Prisma", "database"), "@prisma/client": ("Prisma", "database"), "sqlite3": ("SQLite", "database"),
    "better-sqlite3": ("SQLite", "database"),
    # CLI
    "click": ("Click", "cli"), "typer": ("Typer", "cli"), "commander": ("Commander", "cli"), "yargs": ("yargs", "cli"),
    "@clack/prompts": ("Clack prompts", "cli"), "inquirer": ("Inquirer", "cli"), "rich": ("Rich", "cli"),
    # Agents / protocols
    "@modelcontextprotocol/sdk": ("Model Context Protocol SDK", "mcp"),
    "@modelcontextprotocol/server": ("Model Context Protocol server", "mcp"),
    "@modelcontextprotocol/client": ("Model Context Protocol client", "mcp"),
    "mcp": ("Model Context Protocol SDK", "mcp"),
    # HTTP clients / misc
    "requests": ("Requests", "http"), "httpx": ("HTTPX", "http"), "axios": ("Axios", "http"),
    "zod": ("Zod", "validation"), "pydantic": ("Pydantic", "validation"),
    "com.google.code.gson:gson": ("Gson", "serialization"),
}

_CATEGORY_LABEL = {
    "web_server": "Web framework", "http": "HTTP server components", "frontend": "Frontend", "build": "Build tooling", "ml": "Machine learning",
    "data": "Data processing", "ai_api": "AI API", "database": "Database", "cli": "Command-line interface",
    "mcp": "Agent protocol (MCP)", "http": "HTTP client", "http_server": "HTTP server components", "validation": "Validation", "serialization": "Serialization",
}


def _norm(name: str) -> str:
    return re.split(r"[<>=!~;\[\s]", name.strip(), 1)[0].lower().replace("_", "-")


def _parse_package_json(text: str) -> Dict[str, Any]:
    try:
        data = json.loads(text)
    except Exception:
        # Manifests are stored truncated for very large files; salvage the head
        data = {}
        for key in ("name", "description"):
            m = re.search(rf'"{key}"\s*:\s*"([^"]*)"', text)
            if m:
                data[key] = m.group(1)
        deps = {}
        m = re.search(r'"dependencies"\s*:\s*\{([^}]*)\}', text, re.S)
        if m:
            for dm in re.finditer(r'"([^"]+)"\s*:', m.group(1)):
                deps[dm.group(1)] = ""
        data["dependencies"] = deps
    bin_field = data.get("bin")
    bins = list(bin_field.keys()) if isinstance(bin_field, dict) else ([data.get("name")] if bin_field else [])
    return {
        "name": data.get("name") or "",
        "description": data.get("description") or "",
        "dependencies": list((data.get("dependencies") or {}).keys()),
        "dev_dependencies": list((data.get("devDependencies") or {}).keys()),
        "bins": [b for b in bins if b],
        "keywords": [k for k in (data.get("keywords") or []) if isinstance(k, str)],
    }


def _parse_pyproject(text: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {"name": "", "description": "", "dependencies": [], "bins": [], "keywords": []}
    m = re.search(r'^\s*name\s*=\s*"([^"]+)"', text, re.M)
    if m:
        out["name"] = m.group(1)
    m = re.search(r'^\s*description\s*=\s*"([^"]+)"', text, re.M)
    if m:
        out["description"] = m.group(1)
    # The list ends at a line that is just "]" (entries may contain "[extra]")
    m = re.search(r'^\s*dependencies\s*=\s*\[(.*?)^\s*\]', text, re.M | re.S) or \
        re.search(r'^\s*dependencies\s*=\s*\[(.*?)\]\s*$', text, re.M)
    if m:
        out["dependencies"] = [_norm(d) for d in re.findall(r'"([^"]+)"', m.group(1))]
    m = re.search(r'^\[project\.scripts\](.*?)(^\[|\Z)', text, re.M | re.S)
    if m:
        out["bins"] = re.findall(r'^\s*([\w.-]+)\s*=', m.group(1), re.M)
    return out


def _parse_requirements(text: str) -> List[str]:
    deps = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith(("#", "-")):
            continue
        deps.append(_norm(line))
    return deps


def _parse_setup_py(text: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {"name": "", "description": "", "dependencies": []}
    m = re.search(r'\bname\s*=\s*["\']([^"\']+)', text)
    if m:
        out["name"] = m.group(1)
    m = re.search(r'\bdescription\s*=\s*["\']([^"\']+)', text)
    if m:
        out["description"] = m.group(1)
    m = re.search(r'install_requires\s*=\s*\[(.*?)\]', text, re.S)
    if m:
        out["dependencies"] = [_norm(d) for d in re.findall(r'["\']([^"\']+)["\']', m.group(1))]
    return out


def _parse_pom(text: str) -> Dict[str, Any]:
    body = re.sub(r"<parent>.*?</parent>", "", text, flags=re.S)
    out: Dict[str, Any] = {"name": "", "description": "", "dependencies": []}
    m = re.search(r"<name>([^<]+)</name>", body) or re.search(r"<artifactId>([^<]+)</artifactId>", body)
    if m:
        out["name"] = m.group(1).strip()
    m = re.search(r"<description>([^<]+)</description>", body)
    if m:
        out["description"] = re.sub(r"\s+", " ", m.group(1)).strip()
    deps_block = re.search(r"<dependencies>(.*?)</dependencies>", body, re.S)
    if deps_block:
        for d in re.finditer(r"<dependency>(.*?)</dependency>", deps_block.group(1), re.S):
            g = re.search(r"<groupId>([^<]+)</groupId>", d.group(1))
            a = re.search(r"<artifactId>([^<]+)</artifactId>", d.group(1))
            scope = re.search(r"<scope>([^<]+)</scope>", d.group(1))
            if a and not (scope and scope.group(1).strip() == "test"):
                out["dependencies"].append(f"{g.group(1).strip() + ':' if g else ''}{a.group(1).strip()}".lower())
    return out


def parse_manifests(manifests: Dict[str, str]) -> Dict[str, Any]:
    """Combine all manifest files into one set of project facts."""
    facts: Dict[str, Any] = {
        "name": "", "description": "", "dependencies": [], "dev_dependencies": [],
        "bins": [], "keywords": [], "sources": [],
    }

    def take(parsed: Dict[str, Any], source: str) -> None:
        if parsed.get("name") and not facts["name"]:
            facts["name"] = parsed["name"]
        if parsed.get("description") and not facts["description"]:
            facts["description"] = parsed["description"]
            facts["description_source"] = source
        for key in ("dependencies", "dev_dependencies", "bins", "keywords"):
            for v in parsed.get(key) or []:
                if v and v not in facts[key]:
                    facts[key].append(v)
        facts["sources"].append(source)

    # Root manifests first, so the project's own description wins in a monorepo
    ordered = sorted((manifests or {}).items(), key=lambda kv: (kv[0].count("/"), kv[0]))
    for path, text in ordered:
        if not text:
            continue
        name = path.rsplit("/", 1)[-1]
        if name == "package.json":
            take(_parse_package_json(text), path)
        elif name == "pyproject.toml":
            take(_parse_pyproject(text), path)
        elif name == "requirements.txt":
            take({"dependencies": _parse_requirements(text)}, path)
        elif name == "setup.py":
            take(_parse_setup_py(text), path)
        elif name == "pom.xml":
            take(_parse_pom(text), path)
        elif name in ("build.gradle", "build.gradle.kts"):
            deps = re.findall(r"(?:implementation|api|compile)\s*\(?\s*['\"]([^'\":]+:[^'\":]+)", text)
            take({"dependencies": [d.lower() for d in deps]}, path)
        elif name == "go.mod":
            mod = re.search(r"^module\s+(\S+)", text, re.M)
            deps = re.findall(r"^\s*(?:require\s+)?([a-z0-9.\-]+\.[a-z]+/[^\s]+)\s+v[0-9]", text, re.M)
            take({"name": mod.group(1) if mod else "", "dependencies": deps}, path)
        elif name == "Cargo.toml":
            take(_parse_cargo(text), path)
        elif name == "composer.json":
            try:
                comp = json.loads(text)
            except Exception:
                comp = {}
            take({"name": comp.get("name", ""), "description": comp.get("description", ""),
                  "dependencies": [d for d in (comp.get("require") or {}) if "/" in d]}, path)
        elif name == "Gemfile":
            take({"dependencies": re.findall(r"^\s*gem\s+['\"]([^'\"]+)", text, re.M)}, path)
        elif name.endswith(".csproj"):
            take({"dependencies": [d.lower() for d in re.findall(r'PackageReference\s+Include="([^"]+)"', text)]}, path)
    facts["manifest_count"] = len([1 for _, t in ordered if t])
    return facts


def _parse_cargo(text: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {"name": "", "description": "", "dependencies": [], "bins": []}
    m = re.search(r'^\[package\](.*?)(^\[|\Z)', text, re.M | re.S)
    if m:
        n = re.search(r'^\s*name\s*=\s*"([^"]+)"', m.group(1), re.M)
        d = re.search(r'^\s*description\s*=\s*"([^"]+)"', m.group(1), re.M)
        out["name"] = n.group(1) if n else ""
        out["description"] = d.group(1) if d else ""
    m = re.search(r'^\[dependencies\](.*?)(^\[|\Z)', text, re.M | re.S)
    if m:
        out["dependencies"] = re.findall(r'^\s*([A-Za-z0-9_\-]+)\s*=', m.group(1), re.M)
    out["bins"] = re.findall(r'^\[\[bin\]\][^\[]*?name\s*=\s*"([^"]+)"', text, re.M | re.S)
    return out


def known_dependencies(dep_names: List[str]) -> List[Dict[str, str]]:
    """Well-known dependencies with a friendly name and category label."""
    out, seen = [], set()
    for dep in dep_names:
        key = dep.lower()
        hit = KNOWN_DEPENDENCIES.get(key)
        if not hit and ":" in key:  # maven group:artifact → try artifact
            hit = KNOWN_DEPENDENCIES.get(key.split(":", 1)[1])
        if hit and hit[0] not in seen:
            seen.add(hit[0])
            out.append({"dependency": dep, "name": hit[0], "category": hit[1],
                        "category_label": _CATEGORY_LABEL.get(hit[1], hit[1])})
    return out


_BADGE_OR_NOISE = re.compile(r"(shields\.io|badge|\]\(|<img|<a |<p |<div|<!--|·.*·)", re.I)


def readme_summary(readme: str, max_sentences: int = 3) -> str:
    """First real prose of a README: skips headings, badges, images, HTML,
    language-switcher bars and link lists."""
    paragraphs: List[str] = []
    in_code = False
    current: List[str] = []
    for raw in (readme or "").splitlines():
        line = re.sub(r"<br\s*/?>", " ", raw, flags=re.I).strip()
        if line.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        if not line:
            if current:
                paragraphs.append(" ".join(current))
                current = []
            continue
        if line.startswith(("#", "!", "|", "<", ">", "-", "*", "[")) or _BADGE_OR_NOISE.search(line):
            if current:
                paragraphs.append(" ".join(current))
                current = []
            continue
        current.append(line)
    if current:
        paragraphs.append(" ".join(current))

    for para in paragraphs:
        text = re.sub(r"\*\*|__|`", "", para)
        text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
        text = re.sub(r"\[([^\]]+)\](\[[^\]]*\])?", r"\1", text)  # reference-style links
        text = re.sub(r"<[^>]+>", " ", text)
        text = re.sub(r"\s+", " ", text).strip()
        if len(text) < 40 or text.count(" ") < 6:
            continue
        if not text.rstrip().endswith((".", "!", "?")):
            continue  # lead-in to a code block or list ("…create a package.json first with")
        if re.match(r"^(click|run|install|clone|use|see|to |if you|note|please|first|make sure|copy|open)\b", text, re.I):
            continue  # setup instructions, not a description
        sentences = re.split(r"(?<=[.!?])\s+", text)
        return " ".join(sentences[:max_sentences]).strip()
    return ""


def readme_tagline(readme: str) -> str:
    """A bold or heading tagline near the top (e.g. '### One MCP for reverse engineering…')."""
    for raw in (readme or "").splitlines()[:40]:
        line = raw.strip()
        m = re.match(r"^#{2,4}\s+(.{15,200})$", line)
        if m and not _BADGE_OR_NOISE.search(m.group(1)):
            text = re.sub(r"[*_`]", "", m.group(1)).strip()
            # A tagline reads like a sentence; section titles ("Installation") do not
            if text.endswith(".") or len(text.split()) >= 7:
                return text
    return ""


def readme_title(readme: str) -> str:
    """The README's top-level title (first '# ' heading), without markup."""
    for raw in (readme or "").splitlines()[:30]:
        m = re.match(r"^#\s+(.+)$", raw.strip())
        if m:
            t = re.sub(r"<[^>]+>|[*_`]|!\[[^\]]*\]\([^)]*\)", "", m.group(1)).strip()
            if len(t) >= 3:
                return t
    return ""

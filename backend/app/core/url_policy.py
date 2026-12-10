"""Validation for repository URLs that RepoMind is asked to clone.

Cloning runs ``git`` on the server, so the URL is untrusted input. Only
https URLs on an allowlist of public git hosts are accepted, which keeps
the server from being used to reach internal hosts (SSRF) or local files.
"""

import re
from typing import Iterable
from urllib.parse import urlsplit

from app.core.config import settings

# owner/name, optionally with GitLab subgroups and a trailing .git
_REPO_PATH_RE = re.compile(r'^/[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)+?(\.git)?/?$')


class RepoUrlError(ValueError):
    """Raised when a repository URL is not allowed."""


def validate_repo_url(url: str, allowed_hosts: Iterable[str] = None) -> str:
    """Return a normalised https URL, or raise ``RepoUrlError`` saying why not."""
    hosts = {h.lower() for h in (allowed_hosts if allowed_hosts is not None else settings.allowed_git_hosts)}
    raw = (url or '').strip()
    if not raw:
        raise RepoUrlError('Repository URL is required.')
    if len(raw) > 512:
        raise RepoUrlError('Repository URL is too long.')

    parts = urlsplit(raw)
    if parts.scheme.lower() != 'https':
        raise RepoUrlError('Only https repository URLs are supported.')
    if parts.username or parts.password:
        raise RepoUrlError('Repository URLs must not contain credentials.')
    if parts.port is not None:
        raise RepoUrlError('Repository URLs must not specify a port.')
    host = (parts.hostname or '').lower()
    if host.startswith('www.'):
        host = host[4:]
    if host not in hosts:
        allowed = ', '.join(sorted(hosts)) or 'none'
        raise RepoUrlError(f'Repositories must be hosted on: {allowed}.')
    if parts.query or parts.fragment:
        raise RepoUrlError('Repository URLs must not contain a query or fragment.')
    if not _REPO_PATH_RE.match(parts.path) or '..' in parts.path:
        raise RepoUrlError('URL must point to a repository, like https://github.com/owner/name.')

    path = parts.path.rstrip('/')
    return f'https://{host}{path}'

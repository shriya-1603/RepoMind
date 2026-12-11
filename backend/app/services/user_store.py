"""SQLite-backed storage for user accounts, their repositories and activity."""
import datetime
import os
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

STORAGE_DIR = Path(__file__).resolve().parents[2] / 'storage'
DB_PATH = Path(os.getenv('USERS_DB_PATH', str(STORAGE_DIR / 'users.db')))
AVATAR_DIR = STORAGE_DIR / 'avatars'

_init_lock = threading.Lock()
_initialized = False

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    bio TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    website TEXT NOT NULL DEFAULT '',
    avatar_file TEXT,
    tutorial_completed INTEGER NOT NULL DEFAULT 0,
    active_repo TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS user_repos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    url TEXT NOT NULL,
    analysis_id TEXT,
    repo_id TEXT,
    language TEXT,
    file_count INTEGER,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_user_repos_user ON user_repos(user_id, created_at);
CREATE TABLE IF NOT EXISTS activity (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    message TEXT NOT NULL,
    ref TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_activity_user ON activity(user_id, created_at);
"""


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')


def _ensure_db() -> None:
    global _initialized
    if _initialized:
        return
    with _init_lock:
        if _initialized:
            return
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        AVATAR_DIR.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(DB_PATH)
        try:
            conn.executescript(SCHEMA)
            # Lightweight migrations for databases created before a column existed.
            cols = {row[1] for row in conn.execute('PRAGMA table_info(users)')}
            if 'tutorial_completed' not in cols:
                conn.execute('ALTER TABLE users ADD COLUMN tutorial_completed INTEGER NOT NULL DEFAULT 0')
            if 'active_repo' not in cols:
                conn.execute('ALTER TABLE users ADD COLUMN active_repo TEXT')
            conn.commit()
        finally:
            conn.close()
        _initialized = True


@contextmanager
def _conn() -> Iterator[sqlite3.Connection]:
    _ensure_db()
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys = ON')
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def _row(r: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
    return dict(r) if r is not None else None


# ── Users ────────────────────────────────────────────────────────────────────

def create_user(username: str, email: str, password_hash: str, name: str = '') -> Dict[str, Any]:
    now = _now()
    with _conn() as c:
        cur = c.execute(
            'INSERT INTO users (username, email, password_hash, name, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)',
            (username, email, password_hash, name, now, now),
        )
        user_id = cur.lastrowid
        c.execute(
            'INSERT INTO activity (user_id, kind, message, created_at) VALUES (?, ?, ?, ?)',
            (user_id, 'joined', 'Joined RepoMind', now),
        )
    return get_user_by_id(user_id)  # type: ignore[return-value]


def username_taken(username: str) -> bool:
    with _conn() as c:
        return c.execute('SELECT 1 FROM users WHERE username = ?', (username,)).fetchone() is not None


def email_taken(email: str) -> bool:
    with _conn() as c:
        return c.execute('SELECT 1 FROM users WHERE email = ?', (email,)).fetchone() is not None


def get_user_by_id(user_id: int) -> Optional[Dict[str, Any]]:
    with _conn() as c:
        return _row(c.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone())


def get_user_by_email(email: str) -> Optional[Dict[str, Any]]:
    with _conn() as c:
        return _row(c.execute('SELECT * FROM users WHERE email = ?', (email,)).fetchone())


def get_user_by_username(username: str) -> Optional[Dict[str, Any]]:
    with _conn() as c:
        return _row(c.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone())


def update_profile(user_id: int, fields: Dict[str, str]) -> Dict[str, Any]:
    allowed = {k: v for k, v in fields.items() if k in {'name', 'bio', 'location', 'website'}}
    if allowed:
        sets = ', '.join(f'{k} = ?' for k in allowed)
        with _conn() as c:
            c.execute(
                f'UPDATE users SET {sets}, updated_at = ? WHERE id = ?',
                (*allowed.values(), _now(), user_id),
            )
    return get_user_by_id(user_id)  # type: ignore[return-value]


def set_avatar(user_id: int, filename: Optional[str]) -> Dict[str, Any]:
    with _conn() as c:
        c.execute('UPDATE users SET avatar_file = ?, updated_at = ? WHERE id = ?', (filename, _now(), user_id))
    return get_user_by_id(user_id)  # type: ignore[return-value]


def set_tutorial_completed(user_id: int, completed: bool) -> Dict[str, Any]:
    with _conn() as c:
        c.execute('UPDATE users SET tutorial_completed = ? WHERE id = ?', (1 if completed else 0, user_id))
    return get_user_by_id(user_id)  # type: ignore[return-value]


def set_active_repo(user_id: int, active_repo_json: Optional[str]) -> Dict[str, Any]:
    with _conn() as c:
        c.execute('UPDATE users SET active_repo = ? WHERE id = ?', (active_repo_json, user_id))
    return get_user_by_id(user_id)  # type: ignore[return-value]


# ── Repositories & activity ─────────────────────────────────────────────────

def add_activity(user_id: int, kind: str, message: str, ref: Optional[str] = None) -> None:
    with _conn() as c:
        c.execute(
            'INSERT INTO activity (user_id, kind, message, ref, created_at) VALUES (?, ?, ?, ?, ?)',
            (user_id, kind, message, ref, _now()),
        )


def record_repo(
    user_id: int,
    name: str,
    url: str,
    analysis_id: Optional[str] = None,
    repo_id: Optional[str] = None,
    language: Optional[str] = None,
    file_count: Optional[int] = None,
    kind: str = 'analyzed',
) -> None:
    now = _now()
    verb = 'Imported' if kind == 'imported' else 'Analyzed'
    with _conn() as c:
        c.execute(
            'INSERT INTO user_repos (user_id, name, url, analysis_id, repo_id, language, file_count, created_at) '
            'VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
            (user_id, name, url, analysis_id, repo_id, language, file_count, now),
        )
        c.execute(
            'INSERT INTO activity (user_id, kind, message, ref, created_at) VALUES (?, ?, ?, ?, ?)',
            (user_id, kind, f'{verb} {name}', analysis_id or repo_id or url, now),
        )


def owns_analysis(user_id: int, analysis_id: str) -> bool:
    with _conn() as c:
        row = c.execute('SELECT 1 FROM user_repos WHERE user_id = ? AND analysis_id = ? LIMIT 1',
                        (user_id, analysis_id)).fetchone()
    return row is not None


def remove_analysis(user_id: int, analysis_id: str) -> int:
    """Remove an analysis from the user's repositories; returns rows removed."""
    with _conn() as c:
        cur = c.execute('DELETE FROM user_repos WHERE user_id = ? AND analysis_id = ?', (user_id, analysis_id))
        removed = cur.rowcount
        if removed:
            c.execute('INSERT INTO activity (user_id, kind, message, ref, created_at) VALUES (?, ?, ?, ?, ?)',
                      (user_id, 'deleted', 'Deleted an analysis', analysis_id, _now()))
    return removed


def list_repos(user_id: int) -> List[Dict[str, Any]]:
    """Latest entry per repository URL, newest first, with how many times it was analyzed."""
    with _conn() as c:
        rows = c.execute(
            """
            SELECT r.*, counts.n AS analysis_count
            FROM user_repos r
            JOIN (
                SELECT url, MAX(id) AS max_id, COUNT(*) AS n
                FROM user_repos WHERE user_id = ? GROUP BY url
            ) counts ON counts.max_id = r.id
            ORDER BY r.created_at DESC, r.id DESC
            """,
            (user_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def list_activity(user_id: int, limit: int = 30) -> List[Dict[str, Any]]:
    with _conn() as c:
        rows = c.execute(
            'SELECT kind, message, ref, created_at FROM activity WHERE user_id = ? ORDER BY id DESC LIMIT ?',
            (user_id, limit),
        ).fetchall()
    return [dict(r) for r in rows]


def activity_calendar(user_id: int, days: int = 371) -> Dict[str, int]:
    since = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)).isoformat()
    with _conn() as c:
        rows = c.execute(
            'SELECT substr(created_at, 1, 10) AS day, COUNT(*) AS n FROM activity '
            'WHERE user_id = ? AND created_at >= ? GROUP BY day',
            (user_id, since),
        ).fetchall()
    return {r['day']: r['n'] for r in rows}

import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from .config import DATA_DIR, DB_PATH


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def db():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with db() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute(
            """CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY,
                component TEXT NOT NULL,
                repo_url TEXT NOT NULL,
                branch TEXT NOT NULL,
                worktree TEXT NOT NULL,
                branch_origin TEXT,
                figma_link TEXT NOT NULL DEFAULT '',
                layers_name TEXT NOT NULL DEFAULT '',
                session_id TEXT,
                status TEXT NOT NULL DEFAULT 'idle',
                created_at TEXT NOT NULL
            )"""
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                hidden INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )"""
        )
        cols = [r[1] for r in conn.execute("PRAGMA table_info(messages)")]
        if "hidden" not in cols:
            conn.execute("ALTER TABLE messages ADD COLUMN hidden INTEGER NOT NULL DEFAULT 0")
        conn.execute(
            "UPDATE messages SET hidden=1 WHERE role='user' AND content LIKE '# 任务%根据设计稿%'"
        )
        cols = [r[1] for r in conn.execute("PRAGMA table_info(tasks)")]
        if "figma_link" not in cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN figma_link TEXT NOT NULL DEFAULT ''")
        if "layers_name" not in cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN layers_name TEXT NOT NULL DEFAULT ''")
        if "client_id" not in cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN client_id TEXT NOT NULL DEFAULT ''")
        if "run_started_at" not in cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN run_started_at TEXT")
        if "run_finished_at" not in cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN run_finished_at TEXT")
        if "pipeline" not in cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN pipeline INTEGER NOT NULL DEFAULT 0")
        if "stage" not in cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN stage TEXT NOT NULL DEFAULT ''")
        if "stage_retries" not in cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN stage_retries INTEGER NOT NULL DEFAULT 0")
        mcols = [r[1] for r in conn.execute("PRAGMA table_info(messages)")]
        if "stage" not in mcols:
            conn.execute("ALTER TABLE messages ADD COLUMN stage TEXT NOT NULL DEFAULT ''")
        conn.execute(
            """CREATE TABLE IF NOT EXISTS task_stages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT NOT NULL,
                stage TEXT NOT NULL,
                attempt INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'running',
                run_no INTEGER,
                session_id TEXT,
                started_at TEXT NOT NULL,
                finished_at TEXT,
                report TEXT
            )"""
        )
        rows = conn.execute(
            """SELECT m.task_id, m.content FROM messages m
               JOIN tasks t ON t.id = m.task_id
               WHERE m.hidden=1 AND m.role='user'
                 AND (t.figma_link='' OR t.layers_name='')
               ORDER BY m.id"""
        ).fetchall()
        for task_id, content in rows:
            figma = re.search(r"Figma 链接 `([^`]+)`", content)
            layers = re.search(r"图层 `([^`]+)` 指定", content)
            if figma or layers:
                conn.execute(
                    """UPDATE tasks SET
                       figma_link = CASE WHEN figma_link='' THEN ? ELSE figma_link END,
                       layers_name = CASE WHEN layers_name='' THEN ? ELSE layers_name END
                       WHERE id=?""",
                    (figma.group(1) if figma else "", layers.group(1) if layers else "", task_id),
                )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT NOT NULL,
                run_no INTEGER NOT NULL DEFAULT 0,
                event TEXT NOT NULL,
                created_at TEXT NOT NULL
            )"""
        )
        ecols = [r[1] for r in conn.execute("PRAGMA table_info(events)")]
        if "run_no" not in ecols:
            conn.execute("ALTER TABLE events ADD COLUMN run_no INTEGER NOT NULL DEFAULT 0")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_events_task ON events(task_id, id)")
        conn.execute("UPDATE tasks SET status='idle' WHERE status='running'")

import sqlite3
import json
import os

DB_PATH = os.environ.get("DB_PATH", "audit.db")


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Create the audit_log table if it doesn't exist."""
    with get_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS audit_log (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                entry_id    TEXT NOT NULL,
                type        TEXT NOT NULL DEFAULT 'submission',
                content_id  TEXT NOT NULL,
                creator_id  TEXT NOT NULL,
                timestamp   TEXT NOT NULL,
                attribution TEXT,
                confidence  REAL,
                llm_score   REAL,
                stylometric_score REAL,
                label_variant TEXT,
                status      TEXT NOT NULL DEFAULT 'classified',
                appeal_reason TEXT,
                raw         TEXT
            )
        """)
        conn.commit()


def log_submission(entry: dict):
    """
    Write a submission decision to the audit log.

    Expected keys: entry_id, content_id, creator_id, timestamp,
                   attribution, confidence, llm_score, stylometric_score,
                   label_variant, status
    """
    with get_connection() as conn:
        conn.execute("""
            INSERT INTO audit_log
                (entry_id, type, content_id, creator_id, timestamp,
                 attribution, confidence, llm_score, stylometric_score,
                 label_variant, status, raw)
            VALUES (?, 'submission', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            entry["entry_id"],
            entry["content_id"],
            entry["creator_id"],
            entry["timestamp"],
            entry.get("attribution"),
            entry.get("confidence"),
            entry.get("llm_score"),
            entry.get("stylometric_score"),
            entry.get("label_variant"),
            entry.get("status", "classified"),
            json.dumps(entry),
        ))
        conn.commit()


def log_appeal(entry: dict):
    """
    Write an appeal event to the audit log and update the original
    submission's status to 'under_review'.

    Expected keys: entry_id, content_id, creator_id, timestamp,
                   appeal_reason
    """
    with get_connection() as conn:
        conn.execute("""
            INSERT INTO audit_log
                (entry_id, type, content_id, creator_id, timestamp,
                 status, appeal_reason, raw)
            VALUES (?, 'appeal', ?, ?, ?, 'under_review', ?, ?)
        """, (
            entry["entry_id"],
            entry["content_id"],
            entry["creator_id"],
            entry["timestamp"],
            entry.get("appeal_reason"),
            json.dumps(entry),
        ))

        # Flip all submission entries for this content_id to under_review
        conn.execute("""
            UPDATE audit_log
               SET status = 'under_review'
             WHERE content_id = ?
               AND type = 'submission'
        """, (entry["content_id"],))

        conn.commit()


def get_log(content_id: str = None, limit: int = 50) -> list:
    """
    Return audit log entries as a list of dicts, most recent first.
    Optionally filter by content_id.
    """
    with get_connection() as conn:
        if content_id:
            rows = conn.execute("""
                SELECT * FROM audit_log
                 WHERE content_id = ?
                 ORDER BY id DESC
                 LIMIT ?
            """, (content_id, limit)).fetchall()
        else:
            rows = conn.execute("""
                SELECT * FROM audit_log
                 ORDER BY id DESC
                 LIMIT ?
            """, (limit,)).fetchall()

    return [dict(row) for row in rows]


def get_submission_by_content_id(content_id: str) -> dict | None:
    """Fetch the most recent submission entry for a given content_id."""
    with get_connection() as conn:
        row = conn.execute("""
            SELECT * FROM audit_log
             WHERE content_id = ?
               AND type = 'submission'
             ORDER BY id DESC
             LIMIT 1
        """, (content_id,)).fetchone()
    return dict(row) if row else None
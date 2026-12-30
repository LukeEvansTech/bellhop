"""The alerts, kept for good, and what is read. Read state lives here, so the page and the Mac
always agree."""

from __future__ import annotations

import datetime as dt
import sqlite3
from typing import Any, Iterable

from fieldkit import runs
from fieldkit.db import DB

SCHEMA = """
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    app TEXT NOT NULL,
    their_id INTEGER NOT NULL,
    sent TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    link TEXT,
    priority INTEGER,
    failed INTEGER NOT NULL DEFAULT 0,
    read TEXT,
    UNIQUE (app, their_id, sent)
);
CREATE INDEX IF NOT EXISTS alerts_sent ON alerts (sent DESC, id DESC);
CREATE INDEX IF NOT EXISTS alerts_unread ON alerts (app) WHERE read IS NULL;
CREATE INDEX IF NOT EXISTS alerts_tried
    ON alerts (app, title, link, (priority IS NULL), id DESC);
CREATE TABLE IF NOT EXISTS apps (
    app TEXT PRIMARY KEY,
    since TEXT,
    answered TEXT,
    error TEXT NOT NULL DEFAULT ''
);
"""
PER_PAGE = 50
RETRIED_WITHIN = dt.timedelta(hours=12)


def has(db: DB, app: str, alert: dict[str, Any]) -> bool:
    # sent_at is in the key: an app whose database was made afresh counts from 1 again
    return bool(
        db.one(
            "SELECT 1 FROM alerts WHERE app = ? AND their_id = ? AND sent = ?",
            app,
            alert["id"],
            alert["sent_at"],
        )
    )


def imported(db: DB, app: str) -> bool:
    row = db.one("SELECT since FROM apps WHERE app = ?", app)
    return bool(row and row["since"])


def keep(db: DB, app: str, alerts: Iterable[dict[str, Any]]) -> int:
    """Store one read of an app's history, all of it or none, and mark the app as answering.
    The first read is what was there before Bellhop, so it arrives read; so does a mail. Returns
    how many were new."""
    now = runs.now()
    first = not imported(db, app)
    added = 0
    with db.tx() as c:
        for a in sorted(alerts, key=lambda a: a["id"]):  # oldest first, so ids rise with time
            priority = a.get("priority", 0)  # an app on an older fieldkit does not say
            seen = first or priority is None
            if _tried_again(c, app, a, priority is None):
                continue
            added += c.execute(
                "INSERT INTO alerts"
                " (app, their_id, sent, title, body, link, priority, failed, read)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT (app, their_id, sent) DO NOTHING",
                (
                    app,
                    a["id"],
                    a["sent_at"],
                    a["title"],
                    a["body"],
                    _web(a["link"]),
                    priority,
                    a.get("tone") == "bad",
                    now if seen else None,
                ),
            ).rowcount
        c.execute(
            "INSERT INTO apps (app, since, answered) VALUES (?1, ?2, ?2) ON CONFLICT(app) DO"
            " UPDATE SET since = COALESCE(since, ?2), answered = ?2, error = ''",
            (app, now),
        )
    return added


def _tried_again(c: sqlite3.Connection, app: str, a: dict[str, Any], mail: bool) -> bool:
    """An app sends an alert that reached nobody again on its next sweep, as a new one. Here it is
    still the one alert, told and read once: the row kept takes the later try's place in time.
    A mail and a phone alert are never tries of each other: a mail's row is already read."""
    row = c.execute(
        "SELECT id, sent, failed FROM alerts WHERE app = ? AND title = ? AND link IS ?"
        " AND (priority IS NULL) = ? AND NOT (their_id = ? AND sent = ?)"
        " ORDER BY id DESC LIMIT 1",
        (app, a["title"], _web(a["link"]), mail, a["id"], a["sent_at"]),
    ).fetchone()
    if not row or not row["failed"]:
        return False
    gap = dt.datetime.fromisoformat(a["sent_at"]) - dt.datetime.fromisoformat(row["sent"])
    if not dt.timedelta(0) <= gap <= RETRIED_WITHIN:
        return False
    c.execute(
        "UPDATE alerts SET their_id = ?, sent = ?, body = ?, failed = ? WHERE id = ?",
        (a["id"], a["sent_at"], a["body"], a.get("tone") == "bad", row["id"]),
    )
    return True


def _web(link: str | None) -> str | None:
    return link if link and link.startswith(("https://", "http://")) else None


def missed(db: DB, app: str, error: str) -> None:
    db.run(
        "INSERT INTO apps (app, error) VALUES (?1, ?2) ON CONFLICT(app) DO UPDATE SET error = ?2",
        app,
        error,
    )


def silent(db: DB, apps: Iterable[str], minutes: int = 10) -> list[dict[str, Any]]:
    """The apps that have not answered for a while: their alerts are not arriving."""
    rows = {r["app"]: r for r in db.all("SELECT * FROM apps")}
    cut = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=minutes)
    late = []
    for app in apps:
        row = rows.get(app)
        if row is None:  # not asked yet
            continue
        if row["answered"] is None or runs.parse(row["answered"]) < cut:
            error = row["error"] or "no reason kept"
            late.append({"app": app, "answered": row["answered"], "error": error})
    return late


def listed(
    db: DB,
    *,
    unread: bool = False,
    app: str = "",
    q: str = "",
    after: int = 0,
    page: int = 1,
    before: int | None = None,
) -> tuple[list, int, int]:
    """One page of alerts, newest first, how many match in all, and the newest id there was as they
    were read. ``after`` keeps to what arrived since that id, however long ago it was sent."""
    # Only the filters in use: SQLite cannot use alerts_unread behind "? = 0 OR read IS NULL".
    asked: list[tuple[str, Any]] = []
    if app:
        asked.append(("app = ?", app))
    if after > 0:
        asked.append(("id > ?", after))
    if q:
        asked.append(("found(?, title, body, app)", q))
    # Arrival polls walk immutable ids. Even a retry moving an unread alert to
    # a new sent time cannot move it across this boundary.
    order = "sent DESC, id DESC"
    if before is not None:
        asked.append(("id < ?", before))
        order = "id DESC"
    where = " AND ".join(["read IS NULL" if unread else "1", *(text for text, _ in asked)])
    args = [value for _, value in asked]
    with db.tx() as c:
        c.execute("BEGIN")  # one moment for all three: an alert stored between them would be lost
        latest = c.execute("SELECT COALESCE(MAX(id), 0) FROM alerts").fetchone()[0]
        total = c.execute(f"SELECT COUNT(*) FROM alerts WHERE {where}", args).fetchone()[0]  # nosec
        rows = c.execute(
            f"SELECT * FROM alerts WHERE {where}"  # nosec B608 - constants
            f" ORDER BY {order} LIMIT ? OFFSET ?",
            (*args, PER_PAGE, (page - 1) * PER_PAGE),
        ).fetchall()
    return rows, total, latest


def one(db: DB, alert: int) -> Any:
    return db.one("SELECT * FROM alerts WHERE id = ?", alert)


def unread(db: DB) -> dict[str, int]:
    rows = db.all("SELECT app, COUNT(*) AS n FROM alerts WHERE read IS NULL GROUP BY app")
    return {r["app"]: r["n"] for r in rows}


def mark(db: DB, alert: int, read: bool = True) -> None:
    """Mark one alert. Marking it read again keeps the first time."""
    stamp = runs.now() if read else None
    db.run(
        "UPDATE alerts SET read = CASE WHEN ?1 IS NULL THEN NULL ELSE COALESCE(read, ?1) END"
        " WHERE id = ?2",
        stamp,
        alert,
    )


def mark_all(db: DB, up_to: int, app: str = "") -> None:
    """Mark every alert the reader could see: one that arrived since the list was drawn, with
    an id above ``up_to``, stays unread."""
    db.run(
        "UPDATE alerts SET read = ? WHERE read IS NULL AND id <= ? AND (? = '' OR app = ?)",
        runs.now(),
        up_to,
        app,
        app,
    )

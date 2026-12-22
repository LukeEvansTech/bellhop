"""A Bellhop full of invented alerts, for looking at the pages: python scripts/demo.py [port]."""

import datetime as dt
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

ALERTS = [  # app, hours ago, title, body, priority, unread
    (
        "sleeper",
        0.2,
        "New deal: Lighthouse Keeper, first edition, grade 9",
        "£140 · 38% under market · ends 21:00",
        0,
        1,
    ),
    ("loops", 0.6, "Needs you: Weekly supplier check", "Two quotes are ready to compare", 1, 1),
    (
        "subspy",
        1,
        "New match: Example keyboards",
        "[H] Brass 65% board [W] PayPal · r/examplemarket",
        0,
        1,
    ),
    (
        "prwatch",
        3,
        "Ready to merge: Tidy the settings page",
        "example/widgets #412 · all checks passed",
        -1,
        1,
    ),
    (
        "okimono",
        5,
        "New listing: Bronze Heron, 1:4 scale",
        "£420 · Sample Shop · preorder closes Friday",
        0,
        1,
    ),
    (
        "redditvault",
        6,
        "Problem: the sync failed",
        "Reason: every request was refused. No more alerts about this until a sync has worked.",
        0,
        1,
    ),
    ("briefing", 8, "Briefing: 22 stories for Tuesday", "", None, 0),
    ("firmwatch", 20, "New firmware: Example Router R5", "5.6.1 · security fixes", 0, 1),
    (
        "curator",
        24,
        "Review: 6 films to keep or remove",
        "The review window closes on Sunday",
        0,
        0,
    ),
    ("sakuga", 27, "New cel: Rooftop chase, key frame", "¥38,000 · 22 hours left", 0, 0),
    ("endgame", 60, "Back in stock: Linear switches, 90 pack", "£32 · Sample Keys", 0, 0),
    (
        "lurcher",
        70,
        "New contract: Network refresh, Example Council",
        "£80,000 · closes 14 January",
        0,
        0,
    ),
]


def main() -> None:
    os.environ["BELLHOP_DATA"] = tempfile.mkdtemp(prefix="bellhop-demo-")
    os.environ["BELLHOP_APP_URL"] = "https://{app}.example"
    os.environ["BELLHOP_APPS"] = (
        "acreage,briefing,curator,domainpulse,endgame,examprep,firmwatch,loops,lurcher,okimono,"
        "prwatch,redditvault,sakuga,sleeper,subspy"
    )
    import uvicorn
    from bellhop import config, store
    from bellhop.web import create_app
    from fieldkit.db import DB

    s = config.load()
    db = DB(s.common.db_path, store.SCHEMA)
    now = dt.datetime.now(dt.timezone.utc)
    for app in s.apps:
        store.keep(db, app, [])
    for n, (app, ago, title, body, priority, unread) in enumerate(reversed(ALERTS), 1):
        sent = (now - dt.timedelta(hours=ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
        link = f"https://{app}.example/items/{n}"
        store.keep(
            db,
            app,
            [
                {
                    "id": n,
                    "sent_at": sent,
                    "title": title,
                    "body": body,
                    "link": link,
                    "priority": priority,
                }
            ],
        )
        store.mark(db, n, not unread)
    uvicorn.run(create_app(s, db), port=int(sys.argv[1]) if len(sys.argv) > 1 else 8099)


if __name__ == "__main__":
    main()

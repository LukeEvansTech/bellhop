"""Asks each app what it has sent. Every fieldkit app answers ``GET /api/v1/notifications``."""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from fieldkit import net
from fieldkit.db import DB

from . import store
from .config import Settings

log = logging.getLogger(__name__)
MAX_PAGES = 25  # an app keeps 1,000 alerts, 50 to a page
RETRY = net.Retry(attempts=2, deadline=20)


class Token:
    """The gateway's token for this program, renewed before it runs out."""

    def __init__(self, s: Settings) -> None:
        self._s = s
        self._lock = threading.Lock()
        self._value = ""
        self._until = 0.0

    def get(self) -> str | None:
        if not self._s.token_url:
            return None
        with self._lock:
            if time.monotonic() >= self._until:
                got = net.request(
                    "POST",
                    self._s.token_url,
                    form={
                        "grant_type": "client_credentials",
                        "client_id": self._s.client_id,
                        "client_secret": self._s.client_secret,
                    },
                    retry=RETRY,
                    idempotent=True,
                ).json()
                self._value = got["access_token"]
                self._until = time.monotonic() + max(30, int(got.get("expires_in", 300)) - 60)
            return self._value

    def drop(self) -> None:
        with self._lock:
            self._until = 0.0


def read(db: DB, s: Settings, token: Token, app: str) -> list[dict[str, Any]]:
    """What the app has sent since the last read, back to the first alert already kept; the whole
    history the first time. Raises when any page of it cannot be read, so no gap is left behind."""
    url = s.app_url.replace("{app}", app) + "/api/v1/notifications"
    fresh: list[dict[str, Any]] = []
    for page in range(1, MAX_PAGES + 1):
        got = net.request("GET", url, params={"page": page}, bearer=token.get(), retry=RETRY).json()
        for alert in got["items"]:
            if store.has(db, app, alert):
                return fresh
            fresh.append(alert)
        if page >= got["pages"]:
            break
    return fresh


def one(db: DB, s: Settings, token: Token, app: str) -> int:
    """Read one app and keep what is new. A failure is recorded, never raised."""
    try:
        return store.keep(db, app, read(db, s, token, app))
    except Exception as e:  # one app that is down must not cost the others their round
        status = getattr(e, "status", None)  # a refusal's, or the last one of several tries
        if status == 401 or isinstance(e, net.RedirectRefused):  # the gateway wants a sign-in
            token.drop()
        why = f"answered {status}" if status else type(e).__name__
        log.warning("%s: not read: %s", app, why)
        store.missed(db, app, why)
        return 0


def round_(db: DB, s: Settings, token: Token) -> int:
    try:
        token.get()
    except Exception as e:  # said once for all: each app would wait for it in turn, and be blamed
        log.warning("no token: %s", type(e).__name__)
        for app in s.apps:
            store.missed(db, app, "Bellhop could not sign in")
        return 0
    with ThreadPoolExecutor(max_workers=5) as pool:
        return sum(pool.map(lambda app: one(db, s, token, app), s.apps))


def start(db: DB, s: Settings) -> threading.Event:
    """Collect for as long as the process lives. Set the event it returns to stop."""
    stop = threading.Event()
    token = Token(s)

    def loop() -> None:
        while not stop.is_set():
            try:
                round_(db, s, token)
            except Exception:  # a full disk, say: the next round tries again
                log.exception("round failed")
            stop.wait(s.every)

    if s.apps:
        threading.Thread(target=loop, name="collect", daemon=True).start()
    return stop

"""A Bellhop on a scratch database, with two apps that answer from memory."""

import json
from types import SimpleNamespace

import pytest
from bellhop import collect, config, store
from bellhop.web import create_app
from fastapi.testclient import TestClient
from fieldkit import net
from fieldkit.db import DB


class Estate:
    """The apps' own answers, by app; one listed in ``down`` answers 502."""

    def __init__(self):
        self.sent = {"sleeper": [], "okimono": []}
        self.down = {}
        self.asked = []

    def alert(self, app, title, *, priority=0, link="https://shop.example/1", **more):
        n = len(self.sent[app]) + 1
        self.sent[app].insert(
            0,
            {
                "id": n,
                "sent_at": f"2026-01-02T07:{n // 60:02}:{n % 60:02}Z",
                "title": title,
                "body": "",
                "open": None,
                "link": link,
                "priority": priority,
                "state_label": "Sent",
                "tone": "ok",
                **more,
            },
        )

    def request(self, method, url, *, params=None, bearer=None, form=None, **_):
        self.asked.append((method, url, bearer))
        if form:
            return SimpleNamespace(json=lambda: {"access_token": "t1", "expires_in": 3600})
        app = url.split("//")[1].split(".")[0]
        page = params["page"]
        if (app, page) in self.down:
            e = net.StatusError("refused")
            e.status = self.down[app, page]
            raise e
        rows = self.sent[app]
        answer = {"items": rows[(page - 1) * 50 : page * 50], "pages": -(-len(rows) // 50) or 1}
        return SimpleNamespace(json=lambda: json.loads(json.dumps(answer)))


@pytest.fixture
def estate(monkeypatch):
    e = Estate()
    monkeypatch.setattr(collect.net, "request", e.request)
    return e


@pytest.fixture
def app(tmp_path, monkeypatch, estate):  # pylint: disable=unused-argument
    for key, value in {
        "BELLHOP_DATA": str(tmp_path),
        "BELLHOP_APPS": "sleeper,okimono",
        "BELLHOP_APP_URL": "https://{app}.example",
        "BELLHOP_TOKEN_URL": "https://id.example/token",
        "BELLHOP_CLIENT_ID": "agent",
        "BELLHOP_CLIENT_SECRET": "s3cret",
        "BELLHOP_ALLOWED_HOSTS": "testserver",
    }.items():
        monkeypatch.setenv(key, value)
    s = config.load()
    db = DB(s.common.db_path, store.SCHEMA)
    token = collect.Token(s)
    return SimpleNamespace(
        s=s,
        db=db,
        web=TestClient(create_app(s, db), follow_redirects=False),
        round=lambda: collect.round_(db, s, token),
        get=lambda q="": TestClient(create_app(s, db)).get("/api/v1/alerts" + q).json(),
    )

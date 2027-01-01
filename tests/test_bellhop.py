"""What Bellhop promises: nothing is lost, nothing is told twice, and read is read everywhere."""

import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from bellhop import collect, config, store

FIXTURE = Path(__file__).parent / "fixtures" / "mac" / "alerts.json"


def titles(got):
    return [a["title"] for a in got["items"]]


def test_what_was_there_before_arrives_read_and_what_comes_after_does_not(app, estate):
    estate.alert("sleeper", "old")
    assert app.round() == 1
    assert app.get()["unread"] == 0 and titles(app.get()) == ["old"]
    estate.alert("sleeper", "new")
    estate.alert("okimono", "first ever, but its history was read as empty")
    assert app.round() == 2 and app.round() == 0
    assert app.get()["unread"] == 2


def test_the_first_import_and_a_long_absence_read_every_page(app, estate):
    for n in range(120):
        estate.alert("sleeper", f"a{n}")
    assert app.round() == 120
    for n in range(70):
        estate.alert("sleeper", f"b{n}")
    assert app.round() == 70 and app.get()["unread"] == 70


def test_a_page_that_fails_leaves_no_gap(app, estate):
    app.round()
    for n in range(70):
        estate.alert("sleeper", f"b{n}")
    estate.down = {("sleeper", 2): 502}
    assert app.round() == 0  # keeping page 1 alone would hide the other 20 for good
    estate.down = {}
    assert app.round() == 70


def test_a_failed_first_read_is_not_the_baseline(app, estate):
    estate.alert("sleeper", "old")
    estate.down = {("sleeper", 1): 502}
    app.round()
    estate.down = {}
    app.round()
    assert app.get()["unread"] == 0


def test_only_an_alert_that_made_a_sound_shows_a_banner(app, estate):
    app.round()
    estate.alert("sleeper", "loud", priority=1)
    estate.alert("sleeper", "normal")
    estate.alert("sleeper", "quiet", priority=-1)
    estate.alert("sleeper", "a mail", priority=None)
    estate.alert("sleeper", "from an older app")
    del estate.sent["sleeper"][0]["priority"]
    app.round()
    got = app.get()
    assert {a["title"]: (a["read"], a["banner"]) for a in got["items"]} == {
        "loud": (False, True),
        "normal": (False, True),
        "quiet": (False, False),
        "a mail": (True, False),
        "from an older app": (False, True),
    }
    assert got["unread"] == 4


def test_read_is_shared_and_mark_all_spares_what_was_not_on_the_screen(app, estate):
    app.round()
    estate.alert("sleeper", "one")
    estate.alert("okimono", "two")
    app.round()
    seen = app.get("?unread=true")
    estate.alert("sleeper", "three")
    app.round()
    first = next(a for a in seen["items"] if a["title"] == "one")
    path = f"/api/v1/alerts/{first['id']}/read"
    assert app.web.post(path, json={"read": True}).status_code == 204
    assert "one" not in app.web.get("/").text and "one" in app.web.get("/history").text
    assert app.web.post(path, json={"read": False}).status_code == 204
    assert app.web.post("/api/v1/alerts/read", json={"up_to": seen["latest"]}).status_code == 204
    assert titles(app.get("?unread=true")) == ["three"]
    assert app.web.post("/api/v1/alerts/999/read", json={"read": True}).status_code == 404


def test_mark_all_keeps_to_the_chosen_app(app, estate):
    app.round()
    estate.alert("sleeper", "one")
    estate.alert("okimono", "two")
    app.round()
    data = {"up_to": 99, "app": "sleeper", "path": "/"}
    got = app.web.post("/alerts/read", data=data)
    assert (got.status_code, got.headers["location"]) == (303, "/?app=sleeper")
    assert titles(app.get("?unread=true")) == ["two"]


def test_opening_marks_it_read_and_goes_to_its_page(app, estate):
    app.round()
    estate.alert("sleeper", "deal", link="https://shop.example/a?b=1&c=2")
    estate.alert("sleeper", "no page", link=None)
    estate.alert("sleeper", "odd", link="javascript:alert(1)")
    app.round()
    ids = {a["title"]: a["id"] for a in app.get()["items"]}
    got = app.web.post(f"/alerts/{ids['deal']}/open")
    assert (got.status_code, got.headers["location"]) == (303, "https://shop.example/a?b=1&c=2")
    assert titles(app.get("?unread=true")) == ["odd", "no page"]
    assert app.web.post(f"/alerts/{ids['no page']}/open").status_code == 404
    assert app.web.post(f"/alerts/{ids['odd']}/open").status_code == 404
    assert "javascript:" not in app.web.get("/").text


def test_another_site_cannot_mark_anything(app, estate):
    app.round()
    estate.alert("sleeper", "one")
    app.round()
    for path in ("/alerts/1/read", "/alerts/1/open", "/alerts/read", "/api/v1/alerts/read"):
        got = app.web.post(path, data={"up_to": 9}, headers={"Origin": "https://evil.example"})
        assert got.status_code == 403
    assert app.get()["unread"] == 1


def test_search_covers_history_and_the_app_filter(app, estate):
    estate.alert("sleeper", "Bronze heron", body="£420")
    estate.alert("okimono", "Heron, painted")
    app.round()
    assert len(app.get("?q=heron")["items"]) == 2
    assert titles(app.get("?q=heron+bronze")) == ["Bronze heron"]
    assert titles(app.get("?app=okimono")) == ["Heron, painted"]
    page = app.web.get("/history?q=bronze").text
    assert "Bronze heron" in page and "painted" not in page
    assert "Nothing matches" in app.web.get("/?q=bronze").text


def test_an_app_that_stops_answering_is_said_after_ten_minutes(app, estate):
    app.round()
    estate.down = {("sleeper", 1): 502}
    app.round()
    assert app.get()["notices"] == []
    app.db.run("UPDATE apps SET answered = datetime('now', '-11 minutes') WHERE app = 'sleeper'")
    said = app.get()["notices"]
    assert len(said) == 1 and said[0].startswith("Sleeper has not answered since")
    assert "answered 502" in said[0] and "Sleeper has not answered" in app.web.get("/").text
    metrics = app.web.get("/metrics").text
    assert 'bellhop_app_last_success_timestamp_seconds{app="sleeper"}' in metrics
    estate.down = {}
    app.round()
    assert app.get()["notices"] == []


def test_an_app_that_never_answered_counts_as_the_oldest(app, estate):
    estate.down = {("sleeper", 1): 502}
    app.round()
    assert "bellhop_last_success_timestamp_seconds 0\n" in app.web.get("/metrics").text
    assert "Sleeper has not answered yet" in app.web.get("/").text


def test_one_token_serves_a_round_and_a_refusal_gets_a_new_one(app, estate):
    app.round()
    app.round()
    assert [m for m, *_ in estate.asked].count("POST") == 1
    assert {b for m, _, b in estate.asked if m == "GET"} == {"t1"}
    estate.down = {("sleeper", 1): 401}
    app.round()
    app.round()
    assert [m for m, *_ in estate.asked].count("POST") >= 2


@pytest.mark.parametrize("life, renewed", [(3600, 3540), (None, 240), (60, 30)])
def test_a_token_is_renewed_when_its_time_is_up(app, estate, monkeypatch, life, renewed):
    clock = SimpleNamespace(now=1000.0)
    monkeypatch.setattr(collect, "time", SimpleNamespace(monotonic=lambda: clock.now))
    given = []

    def request(method, url, **more):
        if method != "POST":
            return estate.request(method, url, **more)
        given.append(f"t{len(given) + 1}")
        answer = {"access_token": given[-1], **({"expires_in": life} if life else {})}
        return SimpleNamespace(json=lambda: answer)

    monkeypatch.setattr(collect.net, "request", request)

    def carried():
        estate.asked.clear()
        app.round()
        return {bearer for *_, bearer in estate.asked}

    assert carried() == {"t1"}
    clock.now += renewed - 1
    assert carried() == {"t1"}
    clock.now += 1  # no app has refused it: only the clock says so
    assert carried() == {"t2"}
    assert given == ["t1", "t2"]


def test_the_collector_goes_on_after_a_round_that_fails(app, estate, monkeypatch, caplog):
    waits = []

    class Stop(threading.Event):
        """Ends the loop at its third wait, without waiting."""

        def wait(self, timeout=None):
            waits.append(timeout)
            if len(waits) == 3:
                self.set()
            return self.is_set()

    class Here:  # pylint: disable=too-few-public-methods
        """A thread that runs where it is started, so the test has nothing to wait for."""

        def __init__(self, *, target, **_):
            self.start = target

    # collect's own name for the module: the round's thread pool keeps the real one
    monkeypatch.setattr(
        collect, "threading", SimpleNamespace(Event=Stop, Thread=Here, Lock=threading.Lock)
    )
    keep, missed = store.keep, store.missed

    def on_disk(write):
        def tried(*args):
            if len(waits) == 1:  # the second round
                raise sqlite3.OperationalError("database or disk is full")
            return write(*args)

        return tried

    monkeypatch.setattr(store, "keep", on_disk(keep))
    monkeypatch.setattr(store, "missed", on_disk(missed))
    answer = estate.request

    def request(method, url, **more):
        if len(waits) == 1 and not estate.sent["sleeper"]:
            estate.alert("sleeper", "sent while the disk was full")
        return answer(method, url, **more)

    monkeypatch.setattr(collect.net, "request", request)
    collect.start(app.db, app.s)
    assert waits == [app.s.every] * 3
    assert [r.message for r in caplog.records if r.levelname == "ERROR"] == ["round failed"]
    assert titles(app.get("?unread=true")) == ["sent while the disk was full"]


def test_an_app_whose_database_was_made_afresh_is_still_heard(app, estate):
    estate.alert("sleeper", "old")
    app.round()
    estate.sent["sleeper"] = []
    estate.alert("sleeper", "after the reset", sent_at="2026-03-01T09:00:00Z")
    app.round()
    assert titles(app.get("?unread=true")) == ["after the reset"]


def test_the_page_keeps_its_address_to_itself_and_its_forms_working(app):
    assert app.web.get("/").headers["referrer-policy"] == "same-origin"


def test_the_secret_is_never_shown(app):
    assert "s3cret" not in repr(app.s)


@pytest.mark.usefixtures("app")
def test_a_wrong_app_name_stops_the_start(monkeypatch):
    monkeypatch.setenv("BELLHOP_APPS", "sleeper,nosuch")
    with pytest.raises(ValueError, match="nosuch"):
        config.load()


def test_the_macs_answer_is_the_fixture(app, estate):
    app.round()
    estate.alert("sleeper", "New deal: a sample card", body="£140 · ends 21:00")
    app.round()  # one app at a time: a round reads them side by side, and the ids follow
    estate.alert("okimono", "Problem: the mail failed", link=None, tone="bad", priority=-1)
    app.round()
    got = app.get("?unread=true")
    assert got == json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_an_alert_tried_again_is_still_one_alert(app, estate):
    app.round()
    estate.alert("sleeper", "deal", tone="bad", body="ends in 3 hours")
    app.round()
    first = app.get("?unread=true")["items"][0]
    assert first["banner"] and first["tone"] == "bad"
    estate.alert("sleeper", "deal", body="ends in 2 hours")
    app.round()
    got = app.get()
    assert [(a["id"], a["body"], a["tone"]) for a in got["items"]] == [
        (first["id"], "ends in 2 hours", "ok")
    ]
    assert got["latest"] == first["id"]  # so the Mac shows no second banner
    # one that got through is over: the same words later are a new alert
    estate.alert("sleeper", "deal")
    app.round()
    assert app.get()["unread"] == 2


def test_a_failure_long_ago_does_not_swallow_a_new_alert(app, estate):
    app.round()
    estate.alert("sleeper", "Problem", link=None, tone="bad", sent_at="2026-01-01T07:00:00Z")
    app.round()
    estate.alert("sleeper", "Problem", link=None, tone="bad", sent_at="2026-01-02T07:00:00Z")
    app.round()
    assert app.get()["unread"] == 2


def test_a_late_alert_is_found_by_when_it_arrived(app, estate):
    app.round()
    estate.alert("sleeper", "on time")
    app.round()
    seen = app.get()["latest"]
    estate.alert("okimono", "late", sent_at="2025-12-31T07:00:00Z")
    app.round()
    assert titles(app.get("?unread=true")) == ["on time", "late"]
    assert titles(app.get(f"?unread=true&after={seen}")) == ["late"]


def test_the_last_page_emptying_shows_the_one_before(app, estate):
    app.round()
    for n in range(51):
        estate.alert("sleeper", f"alert {n}")
    app.round()
    assert "alert 0<" in app.web.get("/?page=2").text
    got = app.web.post("/alerts/2/read", data={"path": "/", "page": "2", "q": "alert"})
    assert got.headers["location"] == "/?q=alert&page=2"
    page = app.web.get(got.headers["location"]).text
    assert "alert 50<" in page and "All caught up" not in page


def test_the_newest_alert_drawn_is_said_by_the_list_itself(app, estate):
    app.round()
    estate.alert("sleeper", "one")
    app.round()
    page = app.web.get("/").text
    drawn = '<input type="hidden" name="up_to" value="1" form="mark-all">'
    assert page.index('id="mark-all"') < page.index('data-runs-panel="results"') < page.index(drawn)


def test_no_sign_in_is_said_once_and_not_blamed_on_the_apps(app, estate, monkeypatch):
    def refuse(method, *_, **__):
        estate.asked.append(method)
        raise TimeoutError

    monkeypatch.setattr("bellhop.collect.net.request", refuse)
    app.round()
    assert estate.asked == ["POST"]
    assert all("Bellhop could not sign in" in text for text in app.get()["notices"])


def test_a_number_too_big_for_the_database_is_refused(app):
    big = 2**63
    assert app.web.post(f"/alerts/{big}/open").status_code == 422
    assert app.web.post("/api/v1/alerts/read", json={"up_to": big, "app": ""}).status_code == 422
    assert app.web.get(f"/api/v1/alerts?page={big}").status_code == 400


NUMBERS = [
    ("POST", "/alerts/read", lambda n: {"data": {"up_to": n}}),
    ("POST", "/alerts/{n}/read", lambda n: {}),
    ("POST", "/alerts/{n}/open", lambda n: {}),
    ("GET", "/api/v1/alerts?after={n}", lambda n: {}),
    ("POST", "/api/v1/alerts/read", lambda n: {"json": {"up_to": n}}),
    ("POST", "/api/v1/alerts/{n}/read", lambda n: {"json": {"read": True}}),
]


@pytest.mark.parametrize("number", [-(10**30), -(2**63) - 1, -1, 2**63, 10**30])
@pytest.mark.parametrize("method, path, sent", NUMBERS)
def test_a_number_no_alert_can_have_is_refused(app, estate, method, path, sent, number):
    app.round()
    estate.alert("sleeper", "one")
    app.round()
    got = app.web.request(method, path.format(n=number), **sent(number))
    assert got.status_code == 422
    assert app.get()["unread"] == 1


@pytest.mark.parametrize("number", [0, 2**63 - 1])
@pytest.mark.parametrize("method, path, sent", NUMBERS)
def test_the_first_and_last_number_in_range_are_taken(app, method, path, sent, number):
    got = app.web.request(method, path.format(n=number), **sent(number))
    assert got.status_code in (200, 204, 303, 404)


def test_zero_marks_nothing_and_asks_for_everything(app, estate):
    app.round()
    estate.alert("sleeper", "one")
    app.round()
    assert app.web.post("/alerts/read", data={"up_to": 0}).status_code == 303
    assert app.web.post("/api/v1/alerts/read", json={"up_to": 0}).status_code == 204
    assert titles(app.get("?unread=true&after=0")) == ["one"]


@pytest.mark.parametrize("change", ["insert", "read", "retry"])
def test_arrivals_walk_unread_ids_even_when_the_inbox_moves(app, estate, change):
    app.round()
    for n in range(1, 101):
        estate.alert(
            "sleeper", f"alert {n}", sent_at="2026-01-02T07:00:00Z", tone="bad" if n == 50 else "ok"
        )
    app.round()
    path = "?unread=true&after=0&before="
    first = app.get(path + str(2**63 - 1))
    assert first["latest"] == 100 and first["next_before"] == 51
    if change == "read":
        assert app.web.post("/api/v1/alerts/100/read", json={"read": True}).status_code == 204
    else:
        estate.alert(
            "sleeper", "alert 50" if change == "retry" else "later", sent_at="2026-01-02T08:00:00Z"
        )
        app.round()
    second = app.get(path + str(first["next_before"]))
    assert second["next_before"] == 0
    assert [a["id"] for a in first["items"] + second["items"]] == list(range(100, 0, -1))
    assert titles(app.get("?unread=true&after=100")) == (["later"] if change == "insert" else [])


@pytest.mark.parametrize("before", [0, -1, 2**63, "bad"])
def test_invalid_arrival_boundary(app, before):
    assert app.web.get(f"/api/v1/alerts?before={before}").status_code == 422


@pytest.mark.parametrize("first, second", [(None, 0), (None, "unsaid"), (0, None)])
def test_a_failed_mail_and_a_phone_alert_are_two_alerts(app, estate, first, second):
    app.round()
    for priority, tone in ((first, "bad"), (second, "ok")):
        estate.alert("sleeper", "deal", priority=priority, tone=tone)
        if priority == "unsaid":  # an app on an older fieldkit
            del estate.sent["sleeper"][0]["priority"]
        app.round()
    got = app.get()["items"]
    assert len(got) == 2 and len({a["id"] for a in got}) == 2
    # the mail is history, whichever came first; the phone alert waits and may interrupt
    newest_is_mail = second is None
    assert [(a["read"], a["banner"]) for a in got] == [
        (newest_is_mail, not newest_is_mail),
        (not newest_is_mail, newest_is_mail),
    ]
    assert app.round() == 0


def test_tries_on_both_channels_are_each_one_alert(app, estate):
    app.round()
    for tone in ("bad", "ok"):
        estate.alert("sleeper", "deal", priority=0, tone=tone)
        estate.alert("sleeper", "deal", priority=None, tone=tone)
        app.round()
    got = app.get()
    assert [(a["id"], a["read"], a["tone"]) for a in got["items"]] == [
        (2, True, "ok"),
        (1, False, "ok"),
    ]
    assert got["latest"] == 2


@pytest.mark.parametrize("link", [None, "https://shop.example/1"])
def test_an_alert_read_before_its_retry_stays_read(app, estate, link):
    app.round()
    estate.alert("sleeper", "deal", tone="bad", link=link)
    app.round()
    app.web.post("/api/v1/alerts/1/read", json={"read": True})
    estate.alert("sleeper", "deal", link=link)
    app.round()
    assert [(a["id"], a["read"], a["banner"]) for a in app.get()["items"]] == [(1, True, False)]


@pytest.fixture
def plans(app, monkeypatch):
    """The plan of each statement the store runs, by asking SQLite again as it is run."""
    whole, seen = app.db.tx, []

    @contextmanager
    def tx():
        with whole() as c:
            said = []
            c.set_trace_callback(said.append)
            try:
                yield c
            finally:
                c.set_trace_callback(None)
                for sql in said:
                    if sql.lstrip().startswith("SELECT"):
                        rows = c.execute("EXPLAIN QUERY PLAN " + sql).fetchall()
                        seen.append((sql, " / ".join(r["detail"] for r in rows)))

    monkeypatch.setattr(app.db, "tx", tx)
    return seen


def fill(app, number, unread=0):
    """A long history, all read but the last ``unread``."""
    with app.db.tx() as c:
        c.executemany(
            "INSERT INTO alerts (app, their_id, sent, title, body, link, priority, read)"
            " VALUES (?, ?, ?, ?, '', NULL, 0, ?)",
            [
                (
                    ("sleeper", "okimono")[n % 2],
                    n,
                    f"2026-01-01T{n // 3600:02}:{n // 60 % 60:02}:{n % 60:02}Z",
                    f"alert {n}",
                    None if n > number - unread else "2026-01-02T00:00:00Z",
                )
                for n in range(1, number + 1)
            ],
        )


def test_the_unread_count_does_not_walk_the_history(app, plans):
    fill(app, 2000, unread=6)
    plans.clear()
    for more in ({}, {"app": "sleeper"}):
        store.listed(app.db, unread=True, **more)
    counts = [plan for sql, plan in plans if "COUNT(*)" in sql]
    assert len(counts) == 2 and all("alerts_unread" in plan for plan in counts), counts


def test_the_retry_lookup_goes_straight_to_the_same_words(app, estate, plans):
    app.round()
    fill(app, 2000)
    plans.clear()
    estate.alert("sleeper", "alert 7", link=None, id=5000)
    app.round()
    looked = [plan for sql, plan in plans if "failed FROM alerts" in sql]
    assert len(looked) == 1 and "alerts_tried" in looked[0] and "TEMP B-TREE" not in looked[0]
    assert "title=? AND link=? AND <expr>=?" in looked[0]


@pytest.mark.parametrize("unread", [True, False])
@pytest.mark.parametrize("app_", ["", "sleeper", "nosuch"])
@pytest.mark.parametrize("q", ["", "alert 11"])
@pytest.mark.parametrize("after, before", [(0, None), (-1, None), (40, None), (0, 90), (40, 118)])
def test_every_mix_of_filters_finds_the_same_as_checking_each_alert(
    app, unread, app_, q, after, before
):  # pylint: disable=too-many-arguments,too-many-positional-arguments
    fill(app, 120, unread=70)
    want = [
        r["id"]
        for r in app.db.all("SELECT * FROM alerts ORDER BY id DESC")  # sent in the same order
        if (r["read"] is None or not unread)
        and app_ in ("", r["app"])
        and all(word in r["title"] for word in q.split())
        and after < r["id"] < (before or 1000)
    ]
    for page in (1, 2):
        rows, total, latest = store.listed(
            app.db, unread=unread, app=app_, q=q, after=after, page=page, before=before
        )
        assert [r["id"] for r in rows] == want[(page - 1) * 50 : page * 50]
        assert (total, latest) == (len(want), 120)

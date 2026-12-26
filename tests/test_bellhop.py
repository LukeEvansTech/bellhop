"""What Bellhop promises: nothing is lost, nothing is told twice, and read is read everywhere."""

import json
from pathlib import Path

import pytest
from bellhop import config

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

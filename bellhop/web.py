"""Pages and the Mac's routes. Sign-in is the cluster's job (the route sits behind Pocket ID)."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import Body, Depends, FastAPI, Form, HTTPException
from fastapi import Path as InPath
from fastapi import Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from fieldkit import api, design, guard, metrics, pages
from fieldkit.db import DB

from . import collect, store
from .config import Settings

HERE = Path(__file__).parent
TOO_BIG = 2**63  # for SQLite
TABS = [("inbox", "Inbox", "/"), ("history", "History", "/history")]


def by_day(rows: list, tz: str) -> list[tuple[str, list[dict[str, Any]]]]:
    """The alerts under the day each was sent, in the order given."""
    zone = ZoneInfo(tz)
    today = dt.datetime.now(zone).date()
    days: list[tuple[dt.date, list[dict[str, Any]]]] = []
    for row in rows:
        at = pages.moment(row["sent"])
        local = at.astimezone(zone) if at else dt.datetime.min.replace(tzinfo=zone)
        if not days or days[-1][0] != local.date():
            days.append((local.date(), []))
        days[-1][1].append({**dict(row), "at": f"{local:%H:%M}", "name": name(row["app"])})
    words = {today: "Today", today - dt.timedelta(days=1): "Yesterday"}
    return [(words.get(day) or f"{day:%A} {day.day} {day:%B %Y}", rows) for day, rows in days]


def name(app: str) -> str:
    # an app taken out of fieldkit leaves its alerts behind
    return design.IDENTITIES.get(app, {}).get("name", app.capitalize())


def notices(db: DB, s: Settings) -> list[str]:
    said = []
    for late in store.silent(db, s.apps):
        since = f"since {pages.local(late['answered'], s.common.timezone)}"
        said.append(
            f"{name(late['app'])} has not answered {since if late['answered'] else 'yet'}"
            f" ({late['error']}), so its new alerts are not here."
        )
    return said


def alert(row: Any) -> dict[str, Any]:
    """An alert as the Mac reads it. ``banner`` is the server's word on whether it interrupts."""
    return {
        "id": row["id"],
        "app": row["app"],
        "app_name": name(row["app"]),
        "sent_at": row["sent"],
        "title": row["title"],
        "body": row["body"],
        "link": row["link"],
        "read": row["read"] is not None,
        "banner": row["read"] is None and row["priority"] is not None and row["priority"] >= 0,
        "tone": "bad" if row["failed"] else "ok",
    }


def create_app(  # pylint: disable=too-many-statements
    s: Settings, db: DB, start_collecting: bool = False
) -> FastAPI:
    app = FastAPI(title="bellhop", docs_url=None, redoc_url=None, openapi_url=None)
    tpl = Jinja2Templates(directory=HERE / "templates")
    c = s.common
    design.mount(app)
    pages.register(tpl.env, "bellhop", TABS, tz=c.timezone)
    guard.warn_if_open(s.hosts)
    app.add_middleware(guard.HostGuard, hosts=s.hosts)
    ours = [Depends(guard.same_origin)]

    def show(request: Request, nav: str, app_: str, q: str) -> HTMLResponse:
        q = q.strip()
        unread = nav == "inbox"
        pg = pages.pager(pages.page_number(request), store.PER_PAGE)
        while True:  # the last page may have emptied since the link to it was drawn
            rows, total, latest = store.listed(db, unread=unread, app=app_, q=q, page=pg.page)
            asked, pg = pg.page, pages.pager(pg.page, store.PER_PAGE, total)
            if pg.page == asked:
                break
        counts = store.unread(db)
        return tpl.TemplateResponse(
            request,
            "alerts.html",
            {
                "nav": nav,
                "path": "/" if unread else "/history",
                "days": by_day(rows, c.timezone),
                "apps": [(key, name(key), counts.get(key, 0)) for key in s.apps],
                "app": app_,
                "app_name": name(app_) if app_ else "",
                "q": q,
                "query": {"app": app_, "q": q},
                "pg": pg,
                "waiting": counts.get(app_, 0) if app_ else sum(counts.values()),
                "up_to": latest,
                "counts": {"inbox": sum(counts.values())},
                "late": [("bad", text) for text in notices(db, s)],
                "version": c.version,
                "sign_out_url": c.sign_out_url,
            },
            # A shop need not learn this address. Not no-referrer: the browser would then send
            # "Origin: null" with the page's own forms, and same_origin would refuse them.
            headers={"Referrer-Policy": "same-origin"},
        )

    @app.get("/", response_class=HTMLResponse)
    def inbox(request: Request, app: str = "", q: str = ""):
        return show(request, "inbox", app, q)

    @app.get("/history", response_class=HTMLResponse)
    def history(request: Request, app: str = "", q: str = ""):
        return show(request, "history", app, q)

    def back(
        path: str = Form("/"), app: str = Form(""), q: str = Form(""), page: str = Form("")
    ) -> RedirectResponse:
        """The list the button was on, as it stood."""
        to = "/history" if path == "/history" else "/"
        return RedirectResponse(pages.href(to, {"app": app, "q": q, "page": page}), 303)

    @app.post("/alerts/read", dependencies=ours)
    def all_read(up_to: int = Form(ge=0, lt=TOO_BIG), app: str = Form(""), to: Any = Depends(back)):
        store.mark_all(db, up_to, app)
        return to

    @app.post("/alerts/{number}/read", dependencies=ours)
    def one_read(
        number: int = InPath(ge=0, lt=TOO_BIG), read: bool = Form(True), to: Any = Depends(back)
    ):
        store.mark(db, number, read)
        return to

    @app.post("/alerts/{number}/open", dependencies=ours)
    def opened(number: int = InPath(ge=0, lt=TOO_BIG)):
        row = store.one(db, number)
        if row is None or not row["link"]:
            raise HTTPException(404)
        store.mark(db, number)
        return RedirectResponse(row["link"], 303)

    @app.get("/api/v1/alerts")
    def alerts(
        request: Request,
        unread: bool = False,
        app: str = "",
        q: str = "",
        after: int = Query(0, ge=0, lt=TOO_BIG),
        before: int | None = Query(None, gt=0, lt=TOO_BIG),
    ):
        number = 1 if before is not None else api.page_number(request)
        rows, total, latest = store.listed(
            db, unread=unread, app=app, q=q.strip(), after=after, page=number, before=before
        )
        counts = store.unread(db)
        return {
            **api.paged([alert(r) for r in rows], number, total, store.PER_PAGE),
            "unread": sum(counts.values()),
            "latest": latest,
            **(
                {"next_before": rows[-1]["id"] if total > len(rows) else 0}
                if before is not None
                else {}
            ),
            "apps": [
                {"key": key, "unread": counts.get(key, 0), **design.IDENTITIES[key]}
                for key in s.apps
            ],
            "notices": notices(db, s),
        }

    @app.post("/api/v1/alerts/read", dependencies=ours, status_code=204)
    def api_all(up_to: int = Body(ge=0, lt=TOO_BIG), app: str = Body("")) -> None:
        store.mark_all(db, up_to, app)

    @app.post("/api/v1/alerts/{number}/read", dependencies=ours, status_code=204)
    def api_one(number: int = InPath(ge=0, lt=TOO_BIG), read: bool = Body(embed=True)) -> None:
        if store.one(db, number) is None:
            raise api.Problem(404, "There is no such alert")
        store.mark(db, number, read)

    pages.errors(app, tpl, version=c.version)

    def answered() -> dict[str, float]:
        rows = db.all("SELECT app, answered FROM apps WHERE answered IS NOT NULL")
        when = {r["app"]: pages.moment(r["answered"]) for r in rows}
        return {key: at.timestamp() if (at := when.get(key)) else 0.0 for key in s.apps}

    metrics.mount(
        app,
        "bellhop",
        c.version,
        # the app that has waited longest: a round is only as good as its worst read
        lambda: min(answered().values(), default=0.0),
        lambda: {
            "app_last_success_timestamp_seconds": metrics.Family(
                [({"app": key}, at) for key, at in answered().items()],
                help="When each app last answered.",
            ),
            "unread": sum(store.unread(db).values()),
        },
        what="When the app that has waited longest last answered.",
        db=db,
    )
    api.mount(app, name="bellhop", version=c.version, db=db, ledger=False, common=c)
    if start_collecting:
        collect.start(db, s)
    return app

# bellhop agent guide

Single-user inbox over other apps' alerts. `README.md` covers what it does and its settings; this
file holds what the code does not say.

- `bellhop/collect.py` reads the apps, `store.py` keeps the alerts and their read state, `web.py`
  serves the pages and the Mac's routes. The look, the guard and the metrics come from `fieldkit`;
  change them there, not here.
- It differs from the other fieldkit apps: it has no runs (a round every 30 seconds is not worth a
  ledger row) and sends no alert itself. What stands in for both is each app's last answer, on the
  page after ten minutes and in `bellhop_app_last_success_timestamp_seconds`.
- Deployed on the talos-cluster (`kubernetes/apps/custom/bellhop`). The cluster runs the image of a
  `v*` tag: a merge to `main` deploys nothing until a tag is pushed and the pin is bumped.
- Before pushing: `python -m pytest -q`, then black, isort, flake8, pylint, ruff and mypy with the
  configs in `.github/linters/`.

## Review rules

- **One read is kept whole or not at all.** The next read stops at the first alert already held, so
  keeping page 1 when page 2 failed would hide the rest for good.
- **A failed read is not an empty one**, and never the baseline: only an answer sets `since`.
- **"Mark all" carries the newest ID on the screen.** What arrived since stays unread.
  The list itself holds that ID (`form="mark-all"`), because the button may refresh while the list waits.
- **An app's second try is not a second alert.** `store.keep` moves the row it has, so its ID and
  what is read stay and the Mac shows one banner. A mail and a phone alert are never tries of each other.
- **The server decides what interrupts** (`banner`). The Mac holds no rule of its own.
- **An alert's text and link are another app's words**: escaped, and only `http(s)` links are kept.
- **Nothing private in the repository.** No real hostnames, alerts or tokens; tests and the demo
  use invented ones.

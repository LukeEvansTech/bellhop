# Bellhop

One inbox for the alerts a family of self-hosted apps sends. The apps go on alerting the phone as
before; Bellhop collects what they sent, keeps it for good, and shows it in one place to read,
filter and search. A Mac app shows the same inbox in the menu bar.

It works with any app built on [fieldkit](https://github.com/LukeEvansTech/fieldkit), because each
one answers `GET /api/v1/notifications`. The apps are not told about Bellhop and need no change.

## How it works

- Every 30 seconds it asks each app what it has sent, and reads back to the last alert it holds.
- An app's first answer is its past, so those alerts arrive already read.
- An alert that made a sound on the phone is unread and may show a banner on the Mac. A quiet one
  is unread with no banner. A mail goes straight to the history.
- An alert the app could not deliver and sent again within 12 hours stays one alert.
- An app that has not answered for ten minutes is named at the top of the inbox.
- Read and unread are kept on the server, so the page and the Mac always agree.

## Run it

```sh
pip install -r requirements.txt
python scripts/demo.py        # invented alerts, on http://127.0.0.1:8099
python -m bellhop serve       # the real thing, on http://127.0.0.1:8080
```

`serve` listens on the loopback address unless `--host` names another, as in `--host 0.0.0.0` for
every interface; the container image already passes that.

## Settings

| Variable                                     | Default         | What it is                                                                       |
| -------------------------------------------- | --------------- | -------------------------------------------------------------------------------- |
| `BELLHOP_APPS`                               |                 | The apps to ask, by their key in fieldkit's identities, separated by commas      |
| `BELLHOP_APP_URL`                            |                 | An app's address with `{app}` for its key: `https://{app}.example`               |
| `BELLHOP_EVERY`                              | `30`            | Seconds between two rounds, 5 at least                                           |
| `BELLHOP_TOKEN_URL`                          |                 | Where a sign-in in front of the apps gives a program its token; empty sends none |
| `BELLHOP_CLIENT_ID`, `BELLHOP_CLIENT_SECRET` |                 | The client that token is asked for with                                          |
| `BELLHOP_DATA`                               | `data`          | The folder the database is kept in                                               |
| `BELLHOP_PUBLIC_URL`                         |                 | The address people open                                                          |
| `BELLHOP_ALLOWED_HOSTS`                      |                 | More hostnames to answer to                                                      |
| `BELLHOP_TZ`                                 | `Europe/London` | The time zone of the times shown                                                 |
| `BELLHOP_SIGN_OUT_URL`                       |                 | Adds a Sign out link                                                             |

Bellhop has no sign-in of its own. Put it behind one.

## The Mac's routes

| Route                           | What it does                                                                                                        |
| ------------------------------- | ------------------------------------------------------------------------------------------------------------------- |
| `GET /api/v1/alerts`            | Alerts, newest first, 50 to a page. Takes `unread`, `app`, `q`, `page` and `after` (an ID: only what arrived since) |
| `POST /api/v1/alerts/{id}/read` | `{"read": true}` or `false`                                                                                         |
| `POST /api/v1/alerts/read`      | Marks all read: `{"up_to": <latest>, "app": ""}`                                                                    |

`tests/fixtures/mac/alerts.json` is a real answer, and a test holds the route to it.


### Polling for new alerts

For banners, request `/api/v1/alerts?unread=true&after=<last seen id>&before=9223372036854775807`.
With `before`, each page is in descending arrival ID order. Repeat with the same `after` and the
returned `next_before` until it is zero. Only then save the **first** page's `latest` for the next
poll. Later arrivals have higher IDs and wait for that poll. Without `before`, inbox pages retain
their usual sent-time order and page numbers.

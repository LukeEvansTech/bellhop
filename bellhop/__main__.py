"""python -m bellhop [serve] [--host ADDRESS]: the pages on :8080, and the collector beside them."""

from __future__ import annotations

import os
import sys

import uvicorn
from fieldkit import logs
from fieldkit.db import DB

from . import config, store
from .web import create_app

USAGE = "usage: python -m bellhop [serve] [--host ADDRESS]"


def host_from(args: list[str]) -> str:
    """The address to listen on: loopback unless ``--host`` names another.

    Anything else on the command line ends the program, as does an empty address, which uvicorn
    would take for every interface.
    """
    rest = args[1:] if args[:1] == ["serve"] else args
    if not rest:
        return "127.0.0.1"
    if len(rest) == 2 and rest[0] == "--host" and rest[1].strip() and rest[1][0] != "-":
        return rest[1]
    print(USAGE, file=sys.stderr)
    raise SystemExit(2)


def main() -> None:
    host = host_from(sys.argv[1:])
    logs.setup()
    s = config.load()
    app = create_app(s, DB(s.common.db_path, store.SCHEMA), start_collecting=True)
    port = int(os.environ.get("PORT", "8080"))
    uvicorn.run(app, host=host, port=port, log_config=None)


if __name__ == "__main__":
    main()

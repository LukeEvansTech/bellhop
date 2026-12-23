"""python -m bellhop: the pages on :8080, and the collector beside them."""

from __future__ import annotations

import os

import uvicorn
from fieldkit import logs
from fieldkit.db import DB

from . import config, store
from .web import create_app


def main() -> None:
    logs.setup()
    s = config.load()
    app = create_app(s, DB(s.common.db_path, store.SCHEMA), start_collecting=True)
    port = int(os.environ.get("PORT", "8080"))
    uvicorn.run(app, host="0.0.0.0", port=port, log_config=None)  # nosec B104


if __name__ == "__main__":
    main()

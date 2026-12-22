"""python -m bellhop: the pages on :8080, and the collector beside them."""

from __future__ import annotations

import logging
import os

import uvicorn
from fieldkit.db import DB

from . import config, store
from .web import create_app


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    s = config.load()
    app = create_app(s, DB(s.common.db_path, store.SCHEMA), start_collecting=True)
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8080")))  # nosec B104


if __name__ == "__main__":
    main()

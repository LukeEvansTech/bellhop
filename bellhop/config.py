"""Settings from the environment. Every value has a default that works on a laptop."""

from __future__ import annotations

from dataclasses import dataclass, field

from fieldkit import design, guard, net
from fieldkit.config import Common, env_int, env_str


@dataclass(frozen=True)
class Settings:
    common: Common
    # The apps whose alerts are collected, by their key in fieldkit's identities.
    apps: tuple[str, ...]
    app_url: str  # an app's address, with {app} for its key
    every: int  # seconds between two rounds
    token_url: str  # where the client below swaps its secret for a token; empty sends none
    client_id: str
    client_secret: str = field(repr=False)
    # Hostnames the pages answer to: BELLHOP_ALLOWED_HOSTS and the public URL; None accepts any.
    hosts: frozenset[str] | None


def load() -> Settings:
    common = Common.load("BELLHOP")
    apps = tuple(a.strip() for a in env_str("BELLHOP_APPS").split(",") if a.strip())
    unknown = [a for a in apps if a not in design.IDENTITIES]
    if unknown:
        raise ValueError(f"BELLHOP_APPS: no identity for {', '.join(unknown)}")
    app_url = env_str("BELLHOP_APP_URL").rstrip("/")
    if apps and "{app}" not in app_url:
        raise ValueError("BELLHOP_APP_URL needs {app} where the app's name goes")
    net.set_agent(f"bellhop/{common.version} (+https://github.com/LukeEvansTech/bellhop)")
    return Settings(
        common=common,
        apps=apps,
        app_url=app_url,
        every=max(5, env_int("BELLHOP_EVERY", 30)),
        token_url=env_str("BELLHOP_TOKEN_URL"),
        client_id=env_str("BELLHOP_CLIENT_ID"),
        client_secret=env_str("BELLHOP_CLIENT_SECRET"),
        hosts=guard.allowed_hosts(env_str("BELLHOP_ALLOWED_HOSTS"), common.public_url),
    )

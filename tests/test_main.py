"""The command line: which address the server listens on."""

import json
import sys
from pathlib import Path

import pytest
from bellhop import __main__ as entry

DOCKERFILE = Path(__file__).parents[1] / "Dockerfile"


def image_args():
    """The arguments the image starts with, from the Dockerfile's CMD."""
    lines = DOCKERFILE.read_text(encoding="utf-8").splitlines()
    return json.loads(next(x for x in lines if x.startswith("CMD ")).removeprefix("CMD "))


@pytest.mark.parametrize("args", [[], ["serve"]])
def test_without_a_host_it_listens_on_loopback(args):
    assert entry.host_from(args) == "127.0.0.1"


@pytest.mark.parametrize("args", [["--host", "192.0.2.7"], ["serve", "--host", "192.0.2.7"]])
def test_a_given_host_is_used(args):
    assert entry.host_from(args) == "192.0.2.7"


def test_the_image_listens_on_every_interface():
    assert image_args() == ["serve", "--host", "0.0.0.0"]  # nosec B104
    assert entry.host_from(image_args()) == "0.0.0.0"  # nosec B104


@pytest.mark.parametrize(
    "args",
    [
        ["other"],
        ["serve", "192.0.2.7"],
        ["serve", "--host"],
        ["serve", "--host", ""],
        ["serve", "--host", "--port"],
        ["serve", "--host", "192.0.2.7", "extra"],
        ["serve", "--port", "9000"],
    ],
)
def test_anything_else_ends_with_the_usage(args, capsys):
    with pytest.raises(SystemExit) as e:
        entry.host_from(args)
    assert e.value.code == 2
    assert capsys.readouterr().err.strip() == entry.USAGE


@pytest.mark.parametrize("port, expected", [(None, 8080), ("9000", 9000)])
def test_the_server_gets_the_host_and_the_port(app, monkeypatch, port, expected):
    monkeypatch.delenv("PORT", raising=False)
    if port:
        monkeypatch.setenv("PORT", port)
    monkeypatch.setattr(sys, "argv", ["bellhop", "serve", "--host", "192.0.2.7"])
    monkeypatch.setattr(entry.logs, "setup", lambda: None)
    monkeypatch.setattr(entry, "create_app", lambda *_, **__: app.web.app)
    ran = []
    monkeypatch.setattr(entry.uvicorn, "run", lambda _, **kw: ran.append((kw["host"], kw["port"])))
    entry.main()
    assert ran == [("192.0.2.7", expected)]

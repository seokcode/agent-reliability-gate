"""Every `arg` subcommand's help must render.

argparse treats help strings as %-format templates. A bare `%` (e.g. "%p") makes
`--help` crash on Python <=3.13 and makes the whole CLI fail to start on 3.14+,
which validates help strings in add_argument().
"""
from __future__ import annotations

import argparse

import pytest

from arg import cli


class _Captured(Exception):
    def __init__(self, parser: argparse.ArgumentParser) -> None:
        self.parser = parser


def _root_parser(monkeypatch: pytest.MonkeyPatch) -> argparse.ArgumentParser:
    def capture(self, args=None, namespace=None):
        raise _Captured(self)

    monkeypatch.setattr(argparse.ArgumentParser, "parse_args", capture)
    with pytest.raises(_Captured) as exc:
        cli.main([])
    return exc.value.parser


def _walk(parser: argparse.ArgumentParser, path: str):
    yield path, parser
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, child in action.choices.items():
                yield from _walk(child, f"{path} {name}")


def test_every_subcommand_help_renders(monkeypatch: pytest.MonkeyPatch) -> None:
    root = _root_parser(monkeypatch)
    parsers = list(_walk(root, "arg"))
    assert len(parsers) > 10  # sanity: the walk actually reached the subcommands

    broken = []
    for path, parser in parsers:
        try:
            parser.format_help()
        except (ValueError, TypeError, KeyError) as e:
            broken.append(f"{path}: {e}")
    assert broken == []

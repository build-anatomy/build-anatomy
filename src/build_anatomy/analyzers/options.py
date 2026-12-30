"""Shared explicit CLI request; constructing it does not locate or run a tool."""

from __future__ import annotations

from dataclasses import dataclass

import click

from .bloaty import Config, MAX_SYMBOLS, Runner


@dataclass(frozen=True)
class Request:
    config: Config = Config()
    symbols: int = 0

    def runner(self, *, build_paths=None) -> Runner:
        runner = Runner(self.config, self.symbols)
        if build_paths is not None:
            runner.debug_roots = {"build": build_paths.build}
            if build_paths.source:
                runner.debug_roots["source"] = build_paths.source
        return runner


def request(enabled: bool, symbols: int | None, settings: dict) -> Request | None:
    if enabled or symbols:
        return Request(Config(**settings.get("bloaty", {})), symbols or 0)
    return None


def capture_options(function):
    function = click.option(
        "--bloaty-symbols",
        type=click.IntRange(1, MAX_SYMBOLS),
        help="Include up to N tool-reported symbol groups per ELF; implies --bloaty.",
    )(function)
    return click.option(
        "--bloaty",
        is_flag=True,
        help="Analyze ELF sections with external Bloaty (opt-in).",
    )(function)

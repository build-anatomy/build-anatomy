"""Shared offline presentation for PR and release/development comparisons.

Revision matching, eligibility and ranking remain the callers' responsibility.
These helpers only format measured values and package local assets.
"""

from html import escape
from importlib.resources import files
from pathlib import Path


def value(number, scale=1, unit="", signed=False, *, precision=None):
    if number is None:
        return "Unavailable"
    n = number / scale
    if precision is None:
        precision = 0 if unit == "MiB" and scale == 1024**2 and abs(n) >= 100 else 1
        if n and abs(n) < 0.1:
            precision = min(4, max(2, len(str(int(1 / abs(n)))) + 1))
    if round(n, precision) == 0:
        n, signed = 0.0, False
    return (
        f"{n:+.{precision}f}" + (f" {unit}" if unit else "")
        if signed
        else f"{n:.{precision}f}" + (f" {unit}" if unit else "")
    )


def delta(metric, scale=1, unit="", *, precision=None):
    text = value(metric["delta"], scale, unit, True, precision=precision)
    if metric["percent"] is not None:
        text += f" ({metric['percent']:+.1f}%)"
    elif metric["delta"] is not None and metric["base"] == 0:
        text += " (new)" if metric["head"] else " (unchanged)"
    return text


def metric_bar(
    metric,
    maximum,
    scale,
    unit,
    *,
    precision=None,
    percent_only=False,
    label=None,
    percentage=False,
):
    d = metric["percent" if percentage else "delta"]
    width = 0 if d is None or not maximum else min(50, abs(d) / maximum * 50)
    start = 50 - width if d is not None and d < 0 else 50
    color = "decrease" if d is not None and d < 0 else "increase"
    label = (
        label
        if label is not None
        else (
            (
                "Unavailable"
                if metric["percent"] is None
                else f"{metric['percent']:+.1f}%"
            )
            if percent_only
            else delta(metric, scale, unit, precision=precision)
        )
    )
    return f'<span class="delta-text">{escape(label)}</span><span class="delta-track" aria-hidden="true"><i class="{color}" style="left:{start:.3f}%;width:{width:.3f}%"></i></span>'


def metric_cards(cards, baseline_label):
    body = ""
    for card in cards:
        metric = (
            "memory"
            if card["key"] == "peak_process_rss_bytes"
            else "size"
            if card["key"] == "wheel_size_bytes"
            else "time"
        )
        digits = 0 if metric == "memory" else 1
        body += f'<div class="report-card report-card--{metric} metric-card"><h3>{escape(card["title"])}</h3><strong>{value(card["head"], card["scale"], card["unit"], precision=digits)}</strong><p>{delta(card, card["scale"], card["unit"], precision=digits)}</p><small>{escape(baseline_label)}: {value(card["base"], card["scale"], card["unit"], precision=digits)}</small>'
        if card.get("coverage") and any(
            c["measured"] is None or c["measured"] < c["commands"]
            for c in card["coverage"].values()
        ):
            body += '<small class="coverage-note">Partial measurement coverage</small>'
        body += "</div>"
    return body


def metric_cell(
    metric,
    maximum,
    scale,
    unit,
    color,
    *,
    precision=1,
    current=False,
    flagged=False,
    sort_relative=False,
    percent_only=False,
    note=None,
):
    sort = metric["percent" if sort_relative else "delta"]
    sort = sort if sort is not None else ""
    inline = current and percent_only
    label = None
    if inline:
        label = value(metric["head"], scale, unit, precision=precision)
        if metric["percent"] is not None:
            label += f" ({metric['percent']:+.1f}%)"
    body = metric_bar(
        metric,
        maximum,
        scale,
        unit,
        precision=precision,
        percent_only=percent_only,
        label=label,
    )
    if current and not inline:
        body = (
            f'<strong class="metric-current">{value(metric["head"], scale, unit, precision=precision)}</strong>'
            + body
        )
    if note:
        body += f'<small class="coverage-note">{escape(note)}</small>'
    flag_class = " comparison-flagged" if flagged else ""
    if inline:
        flag_class += " comparison-inline"
    return f'<td class="comparison-metric report-metric--{color}{flag_class}" data-sort="{sort}">{body}</td>'


def write_page(destination: Path, title: str, body: str) -> None:
    from .compare import copy_assets, page

    destination.mkdir(parents=True, exist_ok=True)
    copy_assets(destination)
    assets = files("build_anatomy").joinpath("assets")
    html = page(
        title,
        body,
        extra_css=assets.joinpath("report.css").read_text()
        + assets.joinpath("comparison.css").read_text(),
        article_class="md-typeset comparison-report",
        show_title=False,
    )
    html = html.replace(
        "</body>", '<script src="assets/comparison.js"></script></body>'
    )
    for name in ("logo.svg", "comparison.js"):
        (destination / "assets" / name).write_bytes(assets.joinpath(name).read_bytes())
    (destination / "index.html").write_text(html)

"""Render the public report catalog, independently of any one build report."""

from __future__ import annotations

from datetime import datetime
from html import escape
from pathlib import Path
import shutil
from string import Template
from urllib.parse import quote

from .github import repository_name

# Stable ordering and short descriptions make the catalog useful even when an
# artifact has expired. Only available reports get links; no dead placeholder URLs.
PROJECTS = {
    "numpy": (
        "NumPy",
        "np",
        "Arrays & numerical computing",
        "The foundation of the scientific Python stack.",
        "blue",
    ),
    "scipy": (
        "SciPy",
        "sp",
        "Scientific algorithms",
        "Optimization, integration, signal processing, and more.",
        "teal",
    ),
    "matplotlib": (
        "Matplotlib",
        "mpl",
        "Plotting & visualization",
        "Tools for turning numerical data into figures.",
        "purple",
    ),
    "scikit-learn": (
        "scikit-learn",
        "skl",
        "Machine learning",
        "Algorithms for prediction, clustering, and model selection.",
        "orange",
    ),
    "scikit-image": (
        "scikit-image",
        "ski",
        "Image processing",
        "Algorithms for analyzing and transforming images.",
        "rose",
    ),
    "pywavelets": (
        "PyWavelets",
        "pw",
        "Wavelet transforms",
        "Wavelet analysis for signals and multidimensional data.",
        "indigo",
    ),
}


def report_date(value: str | None) -> str:
    if not value:
        return ""
    try:
        date = datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    except ValueError:
        return ""
    return f'<time datetime="{date.isoformat()}">{date.strftime("%d %b %Y")}</time>'


def project_card(package: str, report: dict | None) -> str:
    name, initials, category, description, color = PROJECTS[package]
    content = (
        f'<div class="project-heading"><span class="monogram {color}" aria-hidden="true">{initials}</span>'
        f'<div><h3>{name}</h3><p class="category">{escape(category)}</p></div></div>'
        f'<p class="project-description">{escape(description)}</p>'
    )
    if report:
        content += f'<div class="card-footer"><span>Explore report <span aria-hidden="true">↗</span></span>{report_date(report.get("created_at"))}</div>'
        return f'<a class="project-card" href="{quote(report["path"], safe="/")}/index.html">{content}</a>'
    return f'<div class="project-card unavailable">{content}<div class="card-footer">Report not currently available</div></div>'


def pr_card(report: dict) -> str:
    complete = report.get("status") == "success"
    badge = (
        '<span class="badge complete">Complete</span>'
        if complete
        else '<span class="badge incomplete">Incomplete</span>'
    )
    # Titles and repository names originate in PR metadata. Escape them at the
    # rendering boundary, including attributes, rather than trusting artifacts.
    label = f"{report['repository']} #{report['pr']}"
    href = quote(report["path"], safe="/") + "/index.html"
    return (
        f'<a class="pr-card" href="{href}"><div class="pr-top"><h3>{escape(label)}</h3>{badge}</div>'
        f"<p>{escape(report.get('title') or 'Build comparison')}</p>"
        f'<div class="pr-meta"><span>{escape(report["architecture"])}</span>'
        f"<span>Run {escape(str(report['run_id']))}/{escape(str(report['run_attempt']))}</span>"
        f'{report_date(report.get("created_at"))}<span class="pr-open">View comparison ↗</span></div></a>'
    )


def write_landing(destination: Path, reports: list[dict], repository: str) -> None:
    assets = Path(__file__).resolve().parents[1] / "assets"
    destination.mkdir(parents=True, exist_ok=True)
    (destination / "assets").mkdir(exist_ok=True)
    shutil.copy2(assets / "landing.css", destination / "assets/landing.css")
    packages = {r["package"]: r for r in reports if r["kind"] == "package"}
    prs = [r for r in reports if r["kind"] == "pr"]
    # Keep prose/templates out of the publisher's artifact selection logic.
    # A self-contained CSS/SVG page also works from downloaded artifacts or file://.
    template = Template((assets / "landing.html").read_text())
    html = template.substitute(
        project_cards="\n".join(project_card(p, packages.get(p)) for p in PROJECTS),
        package_count=len(packages),
        pr_cards="\n".join(pr_card(r) for r in prs)
        if prs
        else (
            '<div class="empty-state"><h3>No PR comparisons published yet</h3>'
            "<p>Compare a PR with its merge-base to see what changed in compile time, memory use, and wheel size. "
            '<a href="#ci-setup">Set up the workflow on your own fork.</a></p></div>'
        ),
        host_url="https://github.com/" + repository_name(repository),
    )
    (destination / "index.html").write_text(html)

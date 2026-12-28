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
    "pyzmq": (
        "PyZMQ",
        "zmq",
        "Messaging",
        "Follow the Cython bindings from source to a ZeroMQ extension.",
        "blue",
    ),
    "onnx": (
        "ONNX",
        "ox",
        "Machine learning",
        "Trace generated Protobuf code through C++ libraries into Python.",
        "orange",
    ),
    "rapidfuzz": (
        "RapidFuzz",
        "rf",
        "String matching",
        "Compare compile and link costs across several Python extensions.",
        "purple",
    ),
    "numpy": (
        "NumPy",
        "np",
        "Arrays & numerical computing",
        "Explore generated numerical kernels and compilation for multiple SIMD targets.",
        "blue",
    ),
    "scipy": (
        "SciPy",
        "sp",
        "Scientific algorithms",
        "Compare C, C++, Fortran and Cython compilation across numerical libraries.",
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
        "Follow Cython code generation and compilation across machine-learning extensions.",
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


# Active display order is independent of the retained recipe registries:
# inactive projects keep their old URLs while artifacts remain available.
MESON_PYTHON_SHOWCASE = ("numpy", "scipy", "scikit-learn")
SCIKIT_BUILD_SHOWCASE = ("pyzmq", "onnx", "rapidfuzz")
PYTHON_SHOWCASE = MESON_PYTHON_SHOWCASE + SCIKIT_BUILD_SHOWCASE
MESON_SHOWCASE = ("git", "cairo", "harfbuzz")
CMAKE_SHOWCASE = ("ninja", "libjpeg-turbo", "catch2")
NATIVE_SHOWCASE = MESON_SHOWCASE + CMAKE_SHOWCASE
NATIVE_PROJECTS = {
    "ninja": (
        "Ninja",
        "nj",
        "Build automation",
        "See how Ninja builds its own executable from object libraries.",
        "orange",
    ),
    "libjpeg-turbo": (
        "libjpeg-turbo",
        "jpg",
        "Image compression",
        "Explore SIMD code and the cost of supporting multiple sample precisions.",
        "teal",
    ),
    "catch2": (
        "Catch2",
        "c2",
        "C++ testing",
        "Trace compilation work from the framework libraries into their self-tests.",
        "purple",
    ),
    "git": (
        "Git",
        "git",
        "Version control",
        "Follow generated headers and static libraries into Git’s executables.",
        "orange",
    ),
    "cairo": (
        "Cairo",
        "cr",
        "2D graphics",
        "Explore the compilation cost of Cairo’s rendering backends.",
        "blue",
    ),
    "harfbuzz": (
        "HarfBuzz",
        "hb",
        "Text shaping",
        "Compare the C++ work behind font shaping and subsetting.",
        "purple",
    ),
    "freetype": (
        "FreeType",
        "ft",
        "Font rendering",
        "Trace generated headers through the font rendering library.",
        "teal",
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


def project_card(
    package: str, reports: list[dict], comparison: dict | None = None
) -> str:
    name, initials, category, description, color = (
        NATIVE_PROJECTS if package in NATIVE_PROJECTS else PROJECTS
    )[package]
    content = (
        f'<div class="project-heading"><span class="monogram {color}" aria-hidden="true">{initials}</span>'
        f'<div><h3>{name}</h3><p class="category">{escape(category)}</p></div></div>'
        f'<p class="project-description">{escape(description)}</p>'
    )
    versions = {r.get("channel", "legacy"): r for r in reports}
    # Separate links make the version choice explicit; the enclosing card is no
    # longer an anchor, so links never nest and keyboard navigation stays natural.
    for channel, label in (("release", "Latest release"), ("dev", "Development")):
        report = versions.get(channel)
        if package in NATIVE_PROJECTS:
            label = (
                "Release snapshot" if channel == "release" else "Development snapshot"
            )
        if report:
            version = report.get("source", {}).get("tag", report["version"])
            source = report.get("source", {})
            date = report_date(
                source.get("released_at" if channel == "release" else "committed_at")
            )
            date_label = "Released" if channel == "release" else "Commit"
            if channel == "dev":
                version = f"{source['branch']} · {source['sha'][:10]}"
            content += (
                f'<a class="version-link" href="{quote(report["path"], safe="/")}/index.html">'
                f'<span><strong>{label}</strong><span class="version-id">{escape(version)}</span></span>'
                f'<span class="version-date">{date_label + " " + date if date else ""}<span aria-hidden="true"> ↗</span></span></a>'
            )
        else:
            content += f'<div class="version-link missing"><span>{label}</span><span>Not yet available</span></div>'
    if not any(c in versions for c in ("release", "dev")) and "legacy" in versions:
        content += f'<a class="legacy-link" href="{quote(versions["legacy"]["path"], safe="/")}/index.html">Previous report ↗</a>'
    if comparison:
        note = (
            f"{comparison['flagged_targets']} targets flagged"
            if comparison["flags_enabled"]
            else "Context differs · flags off"
        )
        content += f'<a class="compare-link" href="{quote(comparison["path"], safe="/")}/index.html"><strong>Compare release &amp; dev →</strong><span>{escape(note)}</span></a>'
    unavailable = " unavailable" if not reports else ""
    return f'<div class="project-card{unavailable}">{content}</div>'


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


def write_landing(
    destination: Path,
    reports: list[dict],
    repository: str,
    *,
    comparisons: dict | None = None,
) -> None:
    assets = Path(__file__).resolve().parents[1] / "assets"
    destination.mkdir(parents=True, exist_ok=True)
    (destination / "assets").mkdir(exist_ok=True)
    shutil.copy2(assets / "landing.css", destination / "assets/landing.css")
    shutil.copy2(assets / "logo.svg", destination / "assets/logo.svg")
    packages = {
        p: [r for r in reports if r["kind"] == "package" and r["package"] == p]
        for p in PROJECTS
    }
    natives = {
        p: [r for r in reports if r["kind"] == "native" and r["project"] == p]
        for p in NATIVE_SHOWCASE
    }
    package_count = len(
        {
            (r["kind"], r.get("project", r.get("package")), r["channel"])
            for r in reports
            if r.get("channel") in ("release", "dev")
            and (
                (r["kind"] == "native" and r.get("project") in NATIVE_SHOWCASE)
                or (r["kind"] == "package" and r.get("package") in PYTHON_SHOWCASE)
            )
        }
    )
    sections = []
    for label, identity, projects, entries, prefix in (
        ("Native · Meson", "native-projects", MESON_SHOWCASE, natives, "native/"),
        ("Native · CMake", "cmake-projects", CMAKE_SHOWCASE, natives, "native/"),
        (
            "Python · meson-python",
            "python-projects",
            MESON_PYTHON_SHOWCASE,
            packages,
            "",
        ),
        (
            "Python · scikit-build-core",
            "scikit-build-projects",
            SCIKIT_BUILD_SHOWCASE,
            packages,
            "",
        ),
    ):
        if any(entries[p] for p in projects):
            cards = "\n".join(
                project_card(p, entries[p], (comparisons or {}).get(prefix + p))
                for p in projects
            )
            sections.append(
                f'<h3 class="group-title">{label}</h3><div class="project-grid" id="{identity}">{cards}</div>'
            )
    prs = [r for r in reports if r["kind"] == "pr"]
    # Keep prose/templates out of the publisher's artifact selection logic.
    # A self-contained CSS/SVG page also works from downloaded artifacts or file://.
    template = Template((assets / "landing.html").read_text())
    html = template.substitute(
        project_sections="\n".join(sections),
        package_count=package_count,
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

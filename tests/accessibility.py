"""Offline axe helper; confirmed violations fail independently of impact level."""

import json
from tools.accessibility_assets import checked_asset, MANIFEST

# The dedicated task must not turn green because a module, fixture or palette
# was skipped. Synthetic harness checks deliberately do not satisfy coverage.
REQUIRED_STATES = {
    "build/index",
    "build/timing-sorted",
    "build/extension",
    "comparison/changes",
    "versions/initial",
    "versions/expanded",
    "versions/narrow",
    "comparison/fft",
    "comparison/expanded",
    "comparison/narrow",
    "comparison/wheel",
    "comparison/sections",
    "elf/details",
    "wheel/light/initial",
    "wheel/light/directory",
    "wheel/light/empty",
    "wheel/dark/initial",
    "wheel/dark/directory",
    "wheel/dark/empty",
    "wheel/narrow",
}


def scan(page) -> dict:
    asset = checked_asset()
    version = json.loads(MANIFEST.read_text())["version"]
    if page.evaluate("() => window.axe?.version || null") != version:
        page.add_script_tag(path=str(asset))
    return page.evaluate("""async () => {
      // Navigation and focus can start header fades. Scan their settled colors,
      // not an intermediate animation frame; never wait for infinite effects.
      await Promise.all(document.getAnimations()
        .filter(a => Number.isFinite(a.effect?.getComputedTiming().endTime))
        .map(a => a.finished.catch(() => {})));
      const tags = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];
      if (axe.getRules().some(rule => rule.tags.includes('wcag22a'))) tags.push('wcag22a');
      const rules = axe.getRules(tags).filter(rule => rule.enabled);
      if (!rules.length || !rules.some(rule => rule.ruleId === 'color-contrast'))
        throw new Error('Empty WCAG selection or missing color-contrast rule');
      return await axe.run(document, {
        runOnly: {type: 'tag', values: tags},
        resultTypes: ['violations', 'incomplete'],
        preload: false
      });
    }""")


def describe(results: list[dict]) -> str:
    return "\n".join(
        f"{rule['id']} ({rule['impact']}): {node['target']}\n"
        f"  {node.get('failureSummary', rule['description'])}\n  {rule['helpUrl']}"
        for rule in results
        for node in rule["nodes"]
    )


def check(page, label: str, config=None) -> None:
    try:
        results = scan(page)
    except Exception as exc:
        raise AssertionError(
            f"Accessibility scanner failed for {label}: {exc}"
        ) from exc
    if results["incomplete"] and config is not None:
        if not hasattr(config, "accessibility_reviews"):
            config.accessibility_reviews = []
        config.accessibility_reviews.append((label, describe(results["incomplete"])))
    assert not results["violations"], (
        f"Accessibility violations — {label}\n{describe(results['violations'])}"
    )
    if config is not None:
        if not hasattr(config, "accessibility_scans"):
            config.accessibility_scans = set()
        config.accessibility_scans.add(label)

# Check report accessibility

Generated reports aim for WCAG 2.2 Level AA, including Level A. Automated scans
cover only the subset that axe can evaluate; a passing run is not a claim of full
WCAG conformance. Manual keyboard, visual and assistive-technology checks remain
necessary. The documentation and showcase landing page are outside this harness.

## Run the checks

```bash
pixi run -e browser-tests install-browser
pixi run -e browser-tests test-accessibility
pixi run -e browser-tests test-browser
```

The accessibility task prepares a pinned axe-core script, builds the editable
package and runs explicit Playwright tests. It uses the same Chromium fixture as
other browser tests, including the `BUILD_ANATOMY_CHROMIUM` override. It fails if
required scans are missing, the asset is absent or invalid, the scanner fails, or
any confirmed violation is found, regardless of impact. Ordinary browser tests
remain usable without axe.

The scans cover:

| Report | States and interactions |
| --- | --- |
| Build summary and command timings | Offline summary, keyboard sorting, retained focus and sort state |
| Extension details | Navigation from the extension list without reloading the document |
| PR comparison | Offline tables with signed increases and decreases |
| Wheel inspection | Light/dark palettes, keyboard directory navigation and return to Wheel root |
| Wheel comparison | Light/dark palettes, zero-match filtering, result status and clearing the filter |
| Narrow wheel inspection | 320 CSS pixels, page reflow and contained table scrolling |
| ELF analysis | Saved evidence, keyboard sorting, content breakdown, symbols, source files and expanded sections |

Tests use small deterministic fixtures, with no upstream builds or live showcase
crawls. Only loopback HTTP and local file loading are permitted. axe is injected
by tests; neither generated reports nor distributions contain the scanner.

Failures report the fixture/state, rule, impact, selector, explanation and help
URL. **Manual review** entries are axe's incomplete results, not confirmed passes
or violations. Inspect them separately, including empty tables after filtering,
non-text sort indicators and content beneath sticky headers. Don't suppress a
rule just to silence an incomplete result.

Fix shared templates or interaction code before adding exceptions. Avoid blanket
exclusions and accepted-violation baselines. If an upstream issue makes a narrow
exception unavoidable, record its exact rule, selector, reason and tracking issue.

## Update the scanner

`tools/axe-core.json` pins the npm release, tarball URL and published SHA-512
integrity, plus a checksum of the script extracted from that verified tarball.
`tools/accessibility_assets.py` uses Python's standard library; no npm install is
needed. It reads only `package/axe.min.js` and caches it under `.cache/axe-core/`.
Every reuse verifies the cached script. Downloads happen during preparation, not
inside tests.

To update:

1. Select an exact published version from `https://registry.npmjs.org/axe-core`.
   Copy that version's `dist.tarball` and `dist.integrity` into the manifest.
2. Download the tarball and verify its SHA-512 against the published integrity.
   Read only `package/axe.min.js` from the verified archive and record its SHA-512
   in the same `sha512-<base64 digest>` format as `script_integrity`.
3. Run preparation and the accessibility task. Review the selected rules and new
   findings before committing the manifest. The helper requires text contrast
   and selects WCAG 2.0/2.1 A/AA and 2.2 AA, plus 2.2 A if supplied by the release.
4. Commit the manifest, not the cached JavaScript. For a corrupt cache, remove the
   version's cached directory and rerun `prepare-accessibility`.

When changing the harness, temporarily remove a real report control's accessible
name and run the complete CI command. Check that it fails with the right state,
selector and rule, then revert the intentional defect. The separate synthetic
unnamed-button test checks basic detection on every run.

## Manual review checklist

Before release or after substantial UI changes:

- Navigate with Tab, Shift+Tab, Enter, Space and applicable arrow keys. Check that
  focus is visible, unobscured, follows changed content and never gets trapped.
- Check 200% text resizing, then reflow at 400% browser zoom starting from a
  1280-CSS-pixel viewport. Large tables may scroll inside their own regions;
  surrounding text and controls should reflow without horizontal page scrolling.
- Interpret charts without color or hover. Confirm that equivalent values and
  labels are available for timelines, composition bars and other visualizations.
- With a screen reader such as Orca or NVDA, follow headings, identify table
  headers and sort state, filter rows and hear the updated result count.
- Record the browser, assistive technology, pages, interactions actually checked,
  incomplete results reviewed and outstanding gaps in the PR or release notes.

The 320-pixel automated test is useful reflow coverage, but does not replace
browser zoom, text resizing or a screen-reader review. Keep those claims separate.

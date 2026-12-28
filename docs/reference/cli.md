# CLI reference

This inventory is generated from the checkout's actual Click commands at each
manual build. It describes development main; see [installation](../getting-started/installation.md)
for released versus unreleased functionality. Run `build-anatomy COMMAND --help`
to inspect the version you have installed.

## Choosing inputs and outputs

- `analyze`: a log path **or** `--build-dir`, or an exclusive `--run` archive.
  At least one input is required; when both live inputs are supplied, the build
  directory’s log takes precedence.
  `--top` defaults to 10.
- `report`: a build directory **or** `--run`. Default output is `./build_report`,
  default title `Build Report`, no server, preview port 8000, profile `auto`.
  Graph policy is automatic when dot is available. `--ninja-jobs` annotates the
  measured invocation; it does not change or run Ninja.
- `build`: source directory plus required new `--build-dir` and `--output-dir`.
  Default profile is `meson`, capture off, wheel isolation on. Native builds accept
  repeated `--target`; wheel profiles reject it. `--python`/`--no-isolation`
  are wheel-only. Omitted jobs use Ninja's default; zero means unlimited.
- `capture`: new `--output`, compiler selections, then `-- COMMAND ...`.
  Unspecified compilers use `CC`/`CXX`/`FC`; it does not infer a configured tree.
- `graph`: Ninja path or `--build-dir`, or exclusive `--run`. Defaults to SVG,
  unlimited dependency depth and no timing annotation. DOT requires no renderer.
- `save`: required live `--build-dir` and new `--output`; optional resources,
  wheel and profile (default `auto`). No HTML is rendered.
- `validate`: one normalized archive directory; no build tools or network access.

`report --run` rejects live wheel/resources/profile/job inputs. Explicit
`--config` can override saved presentation grouping. Other replay commands also
reject simultaneous live inputs. Rendering can change title/site URL/graph policy
without changing measurement identity.

Use the [quickstart](../getting-started/quickstart.md), [native build guides](../guides/meson.md),
[wheel guide](../guides/meson-python.md), [capture guide](../guides/compiler-resources.md)
and [archive guide](../guides/portable-archives.md) for complete examples.

<!-- CLI_HELP -->

Vendored from https://github.com/nico/ninjatracing at
fc2924576c9338ff0721f539e6dfa2f3983ae2db (upstream file `ninjatracing`).
The initial import matches that file exactly. This revision ships LICENSE
(Apache-2.0) and no NOTICE file. Preserve the copyright and license header.

Local modifications: document Ninja log v7, handle empty logs, and count command
executions consistently across appended invocations and multi-output edges.
The Python package wrapper exposes `log_to_dicts` for the report generator.

The reader can also retain input order for stable action identities.

"""Native target overview and details, sharing compiler-settings presentation."""
from __future__ import annotations

from html import escape

from .report import target_label
from .target_settings import render_target_settings


def _cell(value, scale=1, digits=1):
    return '<td data-sort="">—</td>' if value is None else f'<td data-sort="{value}">{value / scale:.{digits}f}</td>'


def render_targets(analysis):
    lines = ['# Build targets', '',
             '!!! info "Command work, not elapsed build time"',
             '    Direct work belongs to this target. Inclusive work includes its Ninja prerequisites, including ordering dependencies. '
             'Shared prerequisites appear in several inclusive totals: **do not add those totals**. Only commands in the selected build are measured.', '',
             'Compiler CPU and process peak RSS below cover inclusive work. Missing resource measurements and cleaned outputs are unknown. '
             'Output size describes build artifacts, not installed package size.', '',
             '<div class="header-controls"><label>Search targets <input type="search" data-filter-table="native-targets" placeholder="Name, kind, subproject or output"></label></div>',
             '<div class="size-table-scroll"><table id="native-targets"><thead><tr>',
             '<th>Target</th><th>Kind</th><th>Subproject</th><th>Direct work (s)</th><th>Inclusive work (s)</th><th>CPU (s)</th><th>Peak RSS (MiB)</th><th>Output size (MiB)</th>',
             '</tr></thead><tbody>']
    for t in (analysis or {}).get('targets', []):
        inc = t['inclusive']
        lines.append(f'<tr><td><a href="{t["filename"]}.html">{target_label(t["name"], full_path=", ".join(t["outputs"]))}</a>'
                     f'<small>{"<br>".join(target_label(o) for o in t["outputs"])}</small></td>'
                     f'<td>{escape(t["kind"])}</td><td>{escape(t["subproject"] or "—")}</td>'
                     + _cell(t['direct']['duration_s']) + _cell(inc['duration_s'])
                     + _cell(inc['cpu_s']).replace('</td>', f'<small>{inc["cpu_measured"]}/{inc["commands"]} measured</small></td>')
                     + _cell(inc['peak_process_rss_bytes'], 2**20, 0) + _cell(t['size_bytes'], 2**20))
        lines.append('</tr>')
    lines += ['</tbody></table></div>', '']
    if analysis:
        lines += [f'**{analysis["unassigned"]["commands"]} measured commands** have no unique logical owner. '
                  'Their work remains in build-wide totals and applicable inclusive totals.', '']
        lines.extend(target_label(n) + '\n' for n in analysis['notes'])
        if analysis['ambiguous_commands']:
            lines += ['??? warning "Shared commands with ambiguous direct ownership"', '']
            lines += ['    ' + target_label(', '.join(a['outputs'])) + '\n' for a in analysis['ambiguous_commands']]
    lines += ['[Download native-target data](native-targets.json).', '']
    return '\n'.join(lines)


def render_target(target, analysis, settings):
    # Zensical derives its HTML title from the first heading. Keep that heading
    # literal: theme title extraction can decode escaped markup in names.
    lines = ['# Build target', '', target_label(target['name']), '', '[← All build targets](../build_targets.html)', '',
             f'Kind: {target_label(target["kind"])} · Subproject: {target_label(target["subproject"] or "Main project")}', '',
             '## Measured work', '',
             '| Scope | Command duration | Compiler CPU | CPU coverage | Peak process RSS |',
             '|---|---:|---:|---:|---:|']
    for scope in ('direct', 'inclusive'):
        t = target[scope]
        cpu = '—' if t['cpu_s'] is None else f'{t["cpu_s"]:.1f}s'
        rss = '—' if t['peak_process_rss_bytes'] is None else f'{t["peak_process_rss_bytes"] / 2**20:.0f} MiB'
        lines.append(f'| {scope.title()} | {t["duration_s"]:.1f}s | {cpu} | {t["cpu_measured"]}/{t["commands"]} | {rss} |')
    lines += ['', 'Inclusive totals overlap between targets. CPU covers only matched compiler measurements; RSS is a maximum, never a sum.', '',
              '## Outputs', '', '| Build output | Size (MiB) |', '|---|---:|']
    for output in target['outputs']:
        size = target['output_sizes'].get(output)
        size = '—' if size is None else f'{size / 2**20:.1f}'
        lines.append(f'| {target_label(output)} | {size} |')
    lines += ['', 'Build-tree sizes are not installed package sizes. Missing files may have been cleaned.', '']
    if target['install_paths']:
        lines += ['Configured installation destinations: ' + ', '.join(target_label(p) for p in target['install_paths']), '']
    by_id = {t['id']: t for t in analysis['targets']}
    for key, title in [('prerequisites', 'Prerequisite targets'), ('consumers', 'Consumers')]:
        lines += ['## ' + title, '']
        for identity in target[key]:
            other = by_id[identity]
            lines.append(f'- [{target_label(other["name"])}]({other["filename"].split("/")[-1]}.html)')
        if not target[key]:
            lines.append('None identified in the Ninja graph.')
        lines.append('')
    lines += [render_target_settings(settings, target['filename'].split('/')[-1] + '.settings.json')]
    if target['sources'] and not target['compile_groups']:
        lines += ['', '## Sources', '', *['- ' + target_label(s) for s in target['sources']]]
    return '\n'.join(lines)

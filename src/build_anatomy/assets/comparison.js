// Scope controls to their table so PR, command and aggregate views stay independent.
(() => {
  for (const panel of document.querySelectorAll('[data-comparison-panel]')) {
    const table = panel.querySelector('table');
    if (!table) continue;
    const search = panel.querySelector('[data-comparison-search]');
    const view = panel.querySelector('[data-comparison-view]');
    const count = panel.querySelector('[data-comparison-count]');
    // Give an expanded target the table's full width. Keep its metric cells in
    // the DOM so sorting still uses the target totals, not its nested commands.
    for (const row of table.tBodies[0].rows) {
      const detail = row.cells[0].querySelector('.target-details');
      if (!detail) continue;
      const expand = () => {
        row.cells[0].colSpan = detail.open ? row.cells.length : 1;
        for (const cell of Array.from(row.cells).slice(1)) cell.hidden = detail.open;
      };
      detail.addEventListener('toggle', expand);
      expand();
    }
    function filter() {
      const query = search.value.toLocaleLowerCase();
      let visible = 0;
      for (const row of table.tBodies[0].rows) {
        row.hidden = (view.value !== 'all' && row.dataset[view.value] !== 'true') ||
          !row.dataset.search.toLocaleLowerCase().includes(query);
        if (!row.hidden) visible++;
      }
      count.textContent = table.id === "pr-targets"
        ? `${visible} matching targets. Expand a target for CPU measurements and contributing commands. Search also matches command paths.`
        : `${visible} matching targets. Expand a target name for values and details.`;
    }
    search.addEventListener('input', filter);
    view.addEventListener('change', filter);
    filter();
  }
})();

// Scope controls to their table so PR, command and aggregate views stay independent.
(() => {
  for (const panel of document.querySelectorAll('[data-comparison-panel]')) {
    const table = panel.querySelector('table');
    if (!table) continue;
    const search = panel.querySelector('[data-comparison-search]');
    const view = panel.querySelector('[data-comparison-view]');
    const count = panel.querySelector('[data-comparison-count]');
    function filter() {
      const query = search.value.toLocaleLowerCase();
      let visible = 0;
      for (const row of table.tBodies[0].rows) {
        row.hidden = (view.value !== 'all' && row.dataset[view.value] !== 'true') ||
          !row.dataset.search.toLocaleLowerCase().includes(query);
        if (!row.hidden) visible++;
      }
      count.textContent = `${visible} matching targets. Expand a target name for values and details.`;
    }
    search.addEventListener('input', filter);
    view.addEventListener('change', filter);
    filter();
  }
})();

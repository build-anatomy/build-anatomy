(() => {
  const table = document.getElementById('pr-targets');
  if (!table) return;
  const search = document.getElementById('target-search');
  const view = document.getElementById('target-view');
  const count = document.getElementById('target-count');
  function filter() {
    const query = search.value.toLocaleLowerCase();
    let visible = 0;
    for (const row of table.tBodies[0].rows) {
      row.hidden = (view.value === 'affected' && row.dataset.affected !== 'true') ||
        !row.dataset.search.toLocaleLowerCase().includes(query);
      if (!row.hidden) visible++;
    }
    count.textContent = `${visible} matching targets. Expand a target name for values, paths and evidence.`;
  }
  search.addEventListener('input', filter);
  view.addEventListener('change', filter);
  filter();
})();

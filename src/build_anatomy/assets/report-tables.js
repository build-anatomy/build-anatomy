/* Tablesort integration for Zensical, including instant page navigation. */
(() => {
  "use strict";

  const numericHeaders = new Set([
    "Duration", "CPU Time", "Peak RSS (MiB)", "Cumulative Time",
    "Work (s)", "Direct work (s)", "Inclusive work (s)", "CPU (s)", "Output size (MiB)", "Build targets",
    "File Size (MiB)", "Dependencies", "Count", "Measured work", "Outputs", "Copies",
    "Installed (MB)", "Wheel (MB)", "Repeated installed (MB)", "Headers", "Compilation units", "Associated CPU (s)", "Associated duration (s)", "Extensions"
  ]);
  const metricHeaders = new Map([
    ["Duration", "time"], ["CPU Time", "time"], ["Cumulative Time", "time"],
    ["Peak RSS (MiB)", "memory"], ["File Size (MiB)", "size"],
    ["Work (s)", "time"], ["CPU (s)", "time"], ["Output size (MiB)", "size"],
    ["Direct work (s)", "time"], ["Inclusive work (s)", "time"]
  ]);
  const number = value => {
    const parsed = Number.parseFloat(value);
    return Number.isNaN(parsed) ? -Infinity : parsed;
  };
  // Size tables display rounded values (including "<0.1") but retain exact
  // bytes in data-sort. Use the same values as Tablesort for missing detection.
  const cellNumber = cell => number(cell.getAttribute("data-sort") ?? cell.textContent);

  // Force numeric sorting for metric columns: Tablesort's automatic detection
  // can otherwise select text sorting when its sample includes missing values.
  // Units are fixed within each column (seconds or MiB), so parseFloat suffices.
  Tablesort.extend("report-number", () => false, (a, b) => {
    const left = number(a), right = number(b);
    return left === right ? 0 : right - left;
  });

  function initializeTables() {
    document.querySelectorAll("input[data-filter-table], input[data-filter-tables]").forEach(input => {
      if (input.dataset.ready) return;
      input.dataset.ready = "true";
      input.addEventListener("input", () => {
        const ids = (input.dataset.filterTables || input.dataset.filterTable).split(" ");
        for (const id of ids) {
          const table = document.getElementById(id);
          if (!table) continue;
          for (const row of table.tBodies[0].rows) {
            const searchable = row.textContent + " " + (row.dataset.search || "");
            row.hidden = !searchable.toLowerCase().includes(input.value.toLowerCase());
          }
        }
      });
    });
    document.querySelectorAll("select[data-target-scope]").forEach(select => {
      if (select.dataset.ready) return;
      select.dataset.ready = "true";
      const update = () => document.querySelectorAll("[data-work-scope]").forEach(panel => {
        panel.hidden = panel.dataset.workScope !== select.value;
      });
      select.addEventListener("change", update);
      update();
    });
    document.querySelectorAll("article table").forEach(table => {
      if (!table.tHead || table.dataset.sortableReady) return;
      table.dataset.sortableReady = "true";
      // The theme styles tables without a class attribute. Use a data
      // attribute so our additions retain its responsive table layout.
      table.dataset.reportTable = "true";
      const headers = Array.from(table.tHead.rows[0].cells);
      const rows = Array.from(table.tBodies).flatMap(body => Array.from(body.rows));
      let hasBars = false;
      headers.forEach((header, index) => {
        const label = header.textContent.trim();
        if (numericHeaders.has(label)) {
          header.dataset.sortMethod = "report-number";
        }
        // Comparison tables render their own signed change bars. Do not layer
        // the regular report's value shading behind those cells as well.
        const metric = table.dataset.cellBars === "false" ? undefined : metricHeaders.get(label);
        if (metric) {
          hasBars = true;
          const cells = rows.map(row => row.cells[index]).filter(Boolean);
          const maximum = cells.reduce((max, cell) => Math.max(max, cellNumber(cell)), 0);
          cells.forEach(cell => {
            const value = cellNumber(cell);
            cell.classList.add("report-metric", `report-metric--${metric}`);
            if (value === -Infinity) {
              cell.classList.add("report-missing");
              return;
            }
            // Bars are decorative and scale within this column, not across
            // unlike units. Zero and unknown values get no bar. Preserve the
            // original text for accessibility, copying, and Tablesort parsing.
            if (maximum > 0 && value > 0) {
              const bar = document.createElement("span");
              bar.className = "report-cell-bar";
              bar.setAttribute("aria-hidden", "true");
              bar.style.setProperty("--bar-ratio", String(value / maximum));
              const text = document.createElement("span");
              text.className = "report-cell-value";
              text.append(...cell.childNodes);
              cell.append(bar, text);
            }
          });
        }
        const indicator = document.createElement("span");
        indicator.className = "report-sort-indicator";
        indicator.setAttribute("aria-hidden", "true");
        indicator.textContent = "↕";
        header.append(indicator);
        header.tabIndex = 0;
        header.addEventListener("keydown", event => {
          if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            header.click();
          }
        });
      });

      if (hasBars) {
        const caption = table.createCaption();
        caption.textContent = "Bars scale to the largest value in each column.";
      }

      // Unknown measurements are not zero. Keep them at the bottom in either
      // direction, after Tablesort has sorted the measured rows numerically.
      table.addEventListener("afterSort", () => {
        headers.forEach(header => {
          const order = header.getAttribute("aria-sort");
          header.querySelector(".report-sort-indicator").textContent =
            order === "ascending" ? "↑" : order === "descending" ? "↓" : "↕";
        });
        const index = headers.findIndex(header => header.hasAttribute("aria-sort"));
        if (index < 0 || headers[index].dataset.sortMethod !== "report-number") return;
        Array.from(table.tBodies).forEach(body => {
          Array.from(body.rows).forEach(row => {
            if (cellNumber(row.cells[index]) === -Infinity) body.appendChild(row);
          });
        });
      });
      new Tablesort(table);
    });
  }

  // Zensical replaces the article during instant navigation. Subscribe to its
  // document stream rather than initializing only on the first page load.
  if (typeof document$ !== "undefined") {
    document$.subscribe(initializeTables);
  } else if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initializeTables);
  } else {
    initializeTables();
  }
})();

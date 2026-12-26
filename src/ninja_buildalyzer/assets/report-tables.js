/* Tablesort integration for Zensical, including instant page navigation. */
(() => {
  "use strict";

  const numericHeaders = new Set([
    "Duration", "CPU Time", "Peak RSS (MiB)", "Cumulative Time",
    "File Size (MiB)", "Dependencies", "Count"
  ]);
  const number = value => {
    const parsed = Number.parseFloat(value);
    return Number.isNaN(parsed) ? -Infinity : parsed;
  };

  // Force numeric sorting for metric columns: Tablesort's automatic detection
  // can otherwise select text sorting when its sample includes missing values.
  // Units are fixed within each column (seconds or MiB), so parseFloat suffices.
  Tablesort.extend("report-number", () => false, (a, b) => {
    const left = number(a), right = number(b);
    return left === right ? 0 : right - left;
  });

  function initializeTables() {
    document.querySelectorAll("article table").forEach(table => {
      if (!table.tHead || table.dataset.sortableReady) return;
      table.dataset.sortableReady = "true";
      const headers = Array.from(table.tHead.rows[0].cells);
      headers.forEach(header => {
        if (numericHeaders.has(header.textContent.trim())) {
          header.dataset.sortMethod = "report-number";
        }
        header.tabIndex = 0;
        header.addEventListener("keydown", event => {
          if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            header.click();
          }
        });
      });

      // Unknown measurements are not zero. Keep them at the bottom in either
      // direction, after Tablesort has sorted the measured rows numerically.
      table.addEventListener("afterSort", () => {
        const index = headers.findIndex(header => header.hasAttribute("aria-sort"));
        if (index < 0 || headers[index].dataset.sortMethod !== "report-number") return;
        Array.from(table.tBodies).forEach(body => {
          Array.from(body.rows).forEach(row => {
            if (number(row.cells[index].textContent) === -Infinity) body.appendChild(row);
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

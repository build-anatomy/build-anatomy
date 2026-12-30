/* Optional chart inspection, with no network or plotting-library dependency. */
(() => {
  "use strict";
  function initialize() {
    document.querySelectorAll(".parallelism-explorer").forEach(root => {
      if (root.dataset.ready) return;
      root.dataset.ready = "true";
      const data = JSON.parse(root.querySelector(".parallelism-data").textContent);
      const svg = root.querySelector("svg");
      const slider = root.querySelector("input");
      const cursor = root.querySelector(".parallelism-cursor");
      const readout = root.querySelector(".parallelism-readout");
      function inspect(time) {
        time = Math.max(0, Math.min(time, data.elapsed_s));
        // Half-open intervals: a job finishing at t is no longer active at t.
        let low = 0, high = data.segments.length;
        while (low < high) {
          const middle = Math.floor((low + high) / 2);
          if (data.segments[middle].end_s <= time) low = middle + 1;
          else high = middle;
        }
        const segment = data.segments[low];
        const command = data.path.find(c => c.start_ms <= time * 1000 && c.end_ms > time * 1000);
        readout.textContent = `${time.toFixed(1)}s · ${segment ? segment.jobs : 0} active jobs` +
          (command ? ` · Selected path: ${command.name}` : " · No selected-path command running");
        const x = 52 + 848 * time / (data.elapsed_s || 1);
        cursor.setAttribute("x1", x);
        cursor.setAttribute("x2", x);
        slider.value = time;
      }
      root.querySelector(".parallelism-canvas").addEventListener("pointermove", event => {
        const box = svg.getBoundingClientRect();
        inspect(((event.clientX - box.left) * 920 / box.width - 52) / 848 * data.elapsed_s);
      });
      slider.addEventListener("input", () => inspect(Number(slider.value)));
      inspect(0);
    });
  }
  if (typeof document$ !== "undefined") document$.subscribe(initialize);
  else if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", initialize);
  else initialize();
})();

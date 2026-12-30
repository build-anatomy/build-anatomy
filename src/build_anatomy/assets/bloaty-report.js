/* Optional evidence is data only: never fetch a binary, sidecar or tool. */
(() => {
  function initialize() {
    const root = document.getElementById("bloaty-analysis");
    if (!root || root.dataset.ready) return;
    root.dataset.ready = "true";
    const data = JSON.parse(document.getElementById("bloaty-data").textContent);
    const $ = (name) => root.querySelector(`[data-elf="${name}"]`);
    const B = (n) => BigInt(n ?? 0),
      abs = (n) => (n < 0n ? -n : n);
    const number = (n) => {
      const value = B(n),
        rounded = (abs(value) + 500n) / 1000n;
      return (
        (value < 0n && rounded ? "−" : "") + rounded.toLocaleString("en-US")
      );
    };
    const element = (tag, text) => {
      const node = document.createElement(tag);
      if (text !== undefined) node.textContent = text;
      return node;
    };
    function largest(records) {
      return [...records].sort((a, b) => {
        const size = (r) =>
          r.sections.rows.reduce((sum, row) => sum + B(row.vm_bytes), 0n);
        return size(a) > size(b)
          ? -1
          : size(a) < size(b)
            ? 1
            : a.path.localeCompare(b.path);
      })[0]?.id;
    }
    let selected =
      largest(data.records.filter((r) => r.sections.status === "ok")) ??
      data.records[0]?.id;
    const sizeColumns = [
      ["file_bytes", "File size (kB)"],
      ["vm_bytes", "VM size (kB)"],
    ];
    function distribution(rows) {
      const bar = element("div");
      bar.className = "bloaty-distribution";
      const total = rows.reduce((sum, row) => sum + B(row.file_bytes), 0n);
      bar.setAttribute("role", "img");
      bar.setAttribute(
        "aria-label",
        rows
          .map((row) => `${row.label}: ${number(row.file_bytes)} kB`)
          .join("; "),
      );
      bar.title = bar.getAttribute("aria-label");
      for (const row of rows) {
        if (!B(row.file_bytes) || !total) continue;
        const part = element("span");
        part.className = `bloaty-kind-${row.key}`;
        part.style.width = `${Number((B(row.file_bytes) * 10000n) / total) / 100}%`;
        bar.append(part);
      }
      return bar;
    }
    function overview() {
      for (const group of data.groups) {
        const total = group.composition.reduce(
          (sum, row) => sum + B(row.file_bytes),
          0n,
        );
        const panel = element("div"),
          legend = element("div");
        panel.className = "bloaty-overview";
        legend.className = "bloaty-legend";
        panel.append(
          element("strong", `${group.name} · analyzed files`),
          distribution(group.composition),
        );
        for (const row of group.composition) {
          const item = element("span"),
            swatch = element("span");
          swatch.className = `bloaty-swatch bloaty-kind-${row.key}`;
          item.append(
            swatch,
            document.createTextNode(
              `${row.label}: ${(Number(B(row.file_bytes) / 10000n) / 100).toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 })} MB (${total ? Number((B(row.file_bytes) * 1000n) / total) / 10 : 0}%)`,
            ),
          );
          legend.append(item);
        }
        panel.append(legend);
        $("overview").append(panel);
      }
    }
    function table(container, rows, columns, selectRow) {
      const pageSize = selectRow ? 12 : 20;
      let page = 0,
        sort = columns.some(([key]) => key === "vm_bytes")
          ? "vm_bytes"
          : "label",
        descending = true;
      function draw() {
        const sorted = [...rows].sort((a, b) => {
          const x = ["label", "status", "stage"].includes(sort)
            ? a[sort]
            : B(a[sort]);
          const y = ["label", "status", "stage"].includes(sort)
            ? b[sort]
            : B(b[sort]);
          return (
            (descending ? -1 : 1) * (x < y ? -1 : x > y ? 1 : 0) ||
            a.label.localeCompare(b.label)
          );
        });
        const wrapper = element("div"),
          grid = element("table"),
          head = element("thead"),
          heading = element("tr"),
          body = element("tbody");
        // Reuse report table styling, but keep sorting here: pagination and
        // exact byte values must be sorted together, not just the visible rows.
        grid.dataset.reportTable = "true";
        grid.dataset.sortableReady = "true";
        wrapper.className = "bloaty-scroll";
        wrapper.tabIndex = 0;
        wrapper.setAttribute("role", "region");
        wrapper.setAttribute("aria-label", `${columns[0][1]} table`);
        for (const [key, label] of columns) {
          const th = element("th"),
            button = element("button", label);
          th.scope = "col";
          if (key === "composition") {
            th.textContent = label;
            heading.append(th);
            continue;
          }
          if (key === sort)
            th.setAttribute(
              "aria-sort",
              descending ? "descending" : "ascending",
            );
          button.onclick = () => {
            descending = sort === key ? !descending : key !== "label";
            sort = key;
            page = 0;
            draw();
            // Sorting replaces the header. Preserve its keyboard position.
            container.querySelector("th[aria-sort] button").focus();
          };
          th.append(button);
          heading.append(th);
        }
        for (const row of sorted.slice(
          page * pageSize,
          (page + 1) * pageSize,
        )) {
          const tr = element("tr");
          for (const [key] of columns) {
            const td = element("td");
            if (key === "label" && selectRow) {
              const button = element("button", row.label);
              button.className = "bloaty-binary";
              button.title = row.label;
              button.onclick = () => selectRow(row.id);
              td.append(button);
            } else if (key === "composition") {
              td.className = "bloaty-composition-cell";
              if (row.composition) td.append(distribution(row.composition));
              else td.textContent = "Not measured";
            } else if (["label", "status", "stage"].includes(key))
              td.textContent = row[key];
            else {
              td.textContent = row[key] === null ? "—" : number(row[key]);
              td.title =
                row[key] === null ? "Not measured" : `${row[key]} bytes`;
            }
            tr.append(td);
          }
          body.append(tr);
        }
        head.append(heading);
        grid.append(head, body);
        wrapper.append(grid);
        container.replaceChildren(wrapper);
        if (rows.length > pageSize) {
          const nav = element("div"),
            previous = element("button", "Previous"),
            next = element("button", "Next");
          nav.className = "bloaty-pages";
          previous.disabled = !page;
          next.disabled = (page + 1) * pageSize >= rows.length;
          previous.onclick = () => {
            page--;
            draw();
          };
          next.onclick = () => {
            page++;
            draw();
          };
          nav.append(
            previous,
            element(
              "span",
              `${page + 1} / ${Math.ceil(rows.length / pageSize)}`,
            ),
            next,
          );
          container.append(nav);
        }
      }
      draw();
    }
    function details() {
      const record = data.records.find((r) => r.id === selected);
      $("sections").replaceChildren();
      $("symbols").replaceChildren();
      $("sources").replaceChildren();
      $("composition").replaceChildren();
      if (!record) {
        $("selected").textContent = "No selected binaries";
        $("path").textContent = "";
        $("note").textContent = "No supported candidates were selected.";
        return;
      }
      const result = record.sections;
      $("selected").textContent = "Section breakdown";
      $("path").textContent = record.path;
      $("note").textContent =
        (data.groups.length > 1 ? `${record.stage} · ` : "") +
        `${result.status}${result.reason ? ": " + result.reason : ""} · Bloaty ${result.tool.version || "unknown version"}`;
      if (result.status === "ok") {
        table($("composition"), record.composition, [
          ["label", "Contents"],
          ...sizeColumns,
        ]);
        table($("sections"), result.rows, [
          ["label", "Section"],
          ...sizeColumns,
        ]);
      }
      if (record.symbols) {
        const symbols = record.symbols;
        $("symbols").append(
          element("h4", "Functions and symbols"),
          element(
            "p",
            `Top groups selected by ${symbols.options.sort === "vm" ? "VM size" : "file size (older capture)"}. Other and unnamed buckets retain bytes that cannot be attributed to the displayed names. These measurements overlap the section view.`,
          ),
        );
        if (symbols.status === "ok") {
          if (!symbols.rows.some((row) => row.kind === "symbol"))
            $("symbols").append(
              element(
                "p",
                "No individual symbol names were reported. A stripped binary may retain only exported symbols or unnamed section buckets.",
              ),
            );
          const target = element("div");
          $("symbols").append(target);
          table(target, symbols.rows, [
            ["label", "Symbol / bucket"],
            ...sizeColumns,
          ]);
        } else
          $("symbols").append(
            element("p", `Symbol detail unavailable: ${symbols.reason}.`),
          );
      }
      $("sources").append(element("h4", "Source files"));
      const units = record.compileunits;
      if (units?.status === "ok") {
        $("sources").append(
          element(
            "p",
            "Compilation units ranked by VM size, using embedded debug information. This attributes binary bytes, not compiler time; templates and inlined code may be attributed to their including translation unit. Other contains the units outside this shortlist.",
          ),
        );
        if (!units.rows.some((row) => row.kind === "compileunit"))
          $("sources").append(
            element(
              "p",
              "The tool did not attribute bytes to named source files.",
            ),
          );
        const target = element("div");
        $("sources").append(target);
        table(target, units.rows, [
          ["label", "Source / bucket"],
          ...sizeColumns,
        ]);
      } else {
        const reasons = {
          no_debug_info:
            "No embedded debug information. Sections and any retained symbols remain useful; source-file attribution requires matching debug information.",
          unsupported_debug_format:
            "This Bloaty build cannot read the binary’s debug format. Sections and symbol-table analysis are still available.",
          sections_unavailable:
            "Source attribution was not attempted because section analysis is unavailable.",
        };
        $("sources").append(
          element(
            "p",
            units
              ? reasons[units.reason] ||
                  `Source attribution unavailable: ${units.reason}.`
              : "Source attribution was not captured in this run.",
          ),
        );
      }
    }

    function choose(id) {
      selected = id;
      details();
      $("selected").scrollIntoView({ block: "start" });
    }
    function inventory() {
      const query = $("filter").value.toLocaleLowerCase();
      const rows = data.records
        .filter((r) =>
          (r.path + " " + r.stage).toLocaleLowerCase().includes(query),
        )
        .map((r) => ({
          id: r.id,
          label: r.path,
          stage: r.stage,
          composition: r.sections.status === "ok" ? r.composition : null,
          status:
            r.sections.status +
            (r.sections.reason ? ": " + r.sections.reason : ""),
          file_bytes: r.sections.input_file_bytes,
          vm_bytes:
            r.sections.status === "ok"
              ? r.sections.rows.reduce((sum, row) => sum + B(row.vm_bytes), 0n)
              : null,
        }));
      table(
        $("binaries"),
        rows,
        [
          ["label", "Binary"],
          ...(data.groups.length > 1 ? [["stage", "Stage"]] : []),
          ["composition", "File composition"],
          ["file_bytes", "File (kB)"],
          ["vm_bytes", "VM (kB)"],
          ["status", "Status"],
        ],
        choose,
      );
    }
    $("filter").oninput = inventory;
    const hashId = window.location.hash.match(/^#binary-(\d+)$/)?.[1];
    if (hashId && data.records.some((r) => r.id === hashId)) selected = hashId;
    overview();
    inventory();
    details();
  }
  if (typeof document$ !== "undefined") document$.subscribe(initialize);
  else if (document.readyState === "loading")
    document.addEventListener("DOMContentLoaded", initialize);
  else initialize();
})();

/* Optional evidence is data only: never fetch a binary, sidecar or tool. */
(() => {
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
    return (value < 0n && rounded ? "−" : "") + rounded.toLocaleString("en-US");
  };
  const element = (tag, text) => {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    return node;
  };
  let metric = "file_bytes",
    selected =
      data.records.find((r) => r.sections.status === "ok")?.id ??
      data.records[0]?.id;
  function table(container, rows, columns, selectRow) {
    let page = 0,
      sort = columns[1]?.[0] ?? "label",
      descending = true;
    function draw() {
      const sorted = [...rows].sort((a, b) => {
        const x = sort === "label" || sort === "status" ? a[sort] : B(a[sort]);
        const y = sort === "label" || sort === "status" ? b[sort] : B(b[sort]);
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
      wrapper.className = "bloaty-scroll";
      wrapper.tabIndex = 0;
      for (const [key, label] of columns) {
        const th = element("th"),
          button = element("button", label);
        th.scope = "col";
        th.setAttribute(
          "aria-sort",
          key === sort ? (descending ? "descending" : "ascending") : "none",
        );
        button.onclick = () => {
          descending = sort === key ? !descending : key !== "label";
          sort = key;
          page = 0;
          draw();
        };
        th.append(button);
        heading.append(th);
      }
      for (const row of sorted.slice(page * 100, (page + 1) * 100)) {
        const tr = element("tr");
        for (const [key] of columns) {
          const td = element("td");
          if (key === "label" && selectRow) {
            const button = element("button", row.label);
            button.onclick = () => selectRow(row.id);
            td.append(button);
          } else if (key === "label" || key === "status")
            td.textContent = row[key];
          else {
            td.textContent = row[key] === null ? "—" : number(row[key]);
            td.title = row[key] === null ? "Not measured" : `${row[key]} bytes`;
          }
          tr.append(td);
        }
        body.append(tr);
      }
      head.append(heading);
      grid.append(head, body);
      wrapper.append(grid);
      container.replaceChildren(wrapper);
      if (rows.length > 100) {
        const nav = element("div"),
          previous = element("button", "Previous"),
          next = element("button", "Next");
        nav.className = "bloaty-pages";
        previous.disabled = !page;
        next.disabled = (page + 1) * 100 >= rows.length;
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
          element("span", `${page + 1} / ${Math.ceil(rows.length / 100)}`),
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
    if (!record) {
      $("selected").textContent = "No selected binaries";
      $("note").textContent = "No supported candidates were selected.";
      return;
    }
    const result = record.sections;
    $("selected").textContent = `${record.stage}: ${record.path}`;
    $("note").textContent =
      `${result.status}${result.reason ? ": " + result.reason : ""} · Bloaty ${result.tool.version || "unknown version"}`;
    if (result.status === "ok")
      table($("sections"), result.rows, [
        ["label", "Section"],
        [
          metric,
          `${record.delta ? "Change: " : ""}${metric === "file_bytes" ? "File size (kB)" : "VM size (kB)"}`,
        ],
      ]);
    if (record.symbols) {
      $("symbols").append(
        element("h4", "Tool-reported symbol groups"),
        element(
          "p",
          "Bounded detail ranked by file size; [Other] and synthetic buckets are not individual symbols. These bytes overlap the section view. Missing names do not establish removal.",
        ),
      );
      const target = element("div");
      $("symbols").append(target);
      if (record.symbols.status === "ok")
        table(target, record.symbols.rows, [
          ["label", "Symbol / bucket"],
          [
            metric,
            `${record.delta ? "Change: " : ""}${metric === "file_bytes" ? "File size (kB)" : "VM size (kB)"}`,
          ],
        ]);
      else
        target.textContent = `${record.symbols.status}: ${record.symbols.reason}`;
    }
  }
  function choose(id) {
    selected = id;
    details();
  }
  function inventory() {
    const query = $("filter").value.toLocaleLowerCase();
    const rows = data.records
      .filter((r) =>
        (r.path + " " + r.stage).toLocaleLowerCase().includes(query),
      )
      .map((r) => ({
        id: r.id,
        label: r.path + " · " + r.stage,
        status:
          r.sections.status +
          (r.sections.reason ? ": " + r.sections.reason : ""),
        file_bytes: r.delta
          ? r.delta.reduce((sum, row) => sum + B(row.file_bytes), 0n)
          : r.sections.input_file_bytes,
        vm_bytes:
          r.sections.status === "ok"
            ? (r.delta || r.sections.rows).reduce(
                (sum, row) => sum + B(row.vm_bytes),
                0n,
              )
            : null,
      }));
    table(
      $("binaries"),
      rows,
      [
        ["label", "Binary"],
        ["file_bytes", "Input (kB)"],
        ["vm_bytes", "VM (kB)"],
        ["status", "Status"],
      ],
      choose,
    );
  }
  function overview() {
    if (!data.comparison) return;
    const comparison = data.comparison;
    const target = $("overview");
    target.replaceChildren(element("h3", "Section changes"));
    target.append(
      element(
        "p",
        `Partial totals for ${comparison.comparable_pairs} comparable paired binaries. Added and removed files are excluded. Positive: size increase. Full wheel download change: ${number(comparison.wheel_download_delta)} kB; compressed changes cannot be attributed to ELF sections.`,
      ),
    );
    for (const warning of comparison.warnings)
      target.append(element("p", warning));
    if (comparison.aggregate_available) {
      const container = element("div");
      target.append(container);
      table(container, comparison.sections, [
        ["label", "Section"],
        [metric, "Change (kB)"],
      ]);
    }
    const pairs = element("div");
    target.append(element("h4", "Pairing and coverage"), pairs);
    table(
      pairs,
      comparison.pairs.map((p) => ({
        label: p.candidate_path || p.baseline_path,
        status: p.status,
      })),
      [
        ["label", "Binary"],
        ["status", "Comparison"],
      ],
    );
  }
  $("metric").onchange = () => {
    metric = $("metric").value;
    details();
    overview();
  };
  $("filter").oninput = inventory;
  document.addEventListener("click", (event) => {
    const link = event.target.closest("[data-bloaty-id]");
    if (link) {
      choose(link.dataset.bloatyId);
      root.scrollIntoView();
    }
  });
  const hashId = window.location.hash.match(/^#binary-(\d+)$/)?.[1];
  if (hashId && data.records.some((r) => r.id === hashId)) selected = hashId;
  overview();
  inventory();
  details();
})();

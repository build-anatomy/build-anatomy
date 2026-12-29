/* All data stays local. Member paths are labels, never URLs or HTML. */
(() => {
  "use strict";
  const data = JSON.parse(document.getElementById("wheel-data").textContent);
  const $ = (id) => document.getElementById(id);
  const B = (value) => BigInt(value ?? 0);
  const abs = (value) => (value < 0n ? -value : value);
  // Decimal kilobytes for display only. Sorts, deltas and chart proportions
  // continue to use exact bytes, including changes smaller than 1 kB.
  const rounded = (value) => (abs(B(value)) + 500n) / 1000n;
  const format = (value) => rounded(value).toLocaleString("en-US");
  const signed = (value) =>
    (rounded(value) ? (B(value) > 0n ? "+" : "−") : "") + format(value);
  const compare = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
  const ratio = (value, total) =>
    total ? Number((value * 1000000n) / total) / 1000000 : 0;
  const percent = (old, delta) =>
    old
      ? `${delta > 0n ? "+" : ""}${(Number((delta * 1000n) / old) / 10).toFixed(1)}%`
      : delta
        ? "new"
        : "—";
  const element = (tag, text, className) => {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (className) node.className = className;
    return node;
  };
  const isComparison = data.mode === "compare";
  let metric = "compressed_bytes",
    view = isComparison ? "overview" : "files",
    page = 0,
    sortKey = isComparison ? "delta" : "size",
    descending = true,
    prefix = [];
  const pageSize = 100;
  $("view").value = view;
  $("native-label").hidden = isComparison;
  $("category-section").hidden = isComparison;
  const label = (row) =>
    view === "categories" || view === "overview"
      ? data.category_labels[row.name] || row.name
      : row.path || row.name;
  function value(row, key) {
    if (key === "name") return label(row);
    if (key === "status") return row.status || "";
    if (key === "percent")
      return B(row.baseline[metric])
        ? Number((B(row.delta[metric]) * 1000000n) / B(row.baseline[metric]))
        : B(row.delta[metric])
          ? Infinity
          : 0;
    return isComparison ? B(row[key][metric]) : B(row[metric]);
  }
  function packageRows() {
    // Aggregate each side independently at the selected depth. Sibling rows
    // are disjoint; we never sum a directory together with its descendants.
    const groups = new Map();
    for (const side of ["baseline", "candidate"]) {
      for (const file of data.directories[side]) {
        const parts = file.path.split("/");
        if (!prefix.every((p, i) => parts[i] === p)) continue;
        const directory = parts.length > prefix.length + 1;
        const components = [
          ...prefix,
          directory ? parts[prefix.length] : "(directory files)",
        ];
        const name = components.join("/");
        if (!groups.has(name))
          groups.set(name, {
            name,
            directory,
            components,
            baseline: { compressed_bytes: 0n, uncompressed_bytes: 0n },
            candidate: { compressed_bytes: 0n, uncompressed_bytes: 0n },
            delta: {},
          });
        const row = groups.get(name);
        for (const key of ["compressed_bytes", "uncompressed_bytes"])
          row[side][key] += B(file[key]);
      }
    }
    for (const row of groups.values()) {
      for (const key of ["compressed_bytes", "uncompressed_bytes"])
        row.delta[key] = row.candidate[key] - row.baseline[key];
    }
    return [...groups.values()];
  }
  function rowsForView() {
    if (isComparison && view === "overview") {
      const key = metric === "compressed_bytes" ? "archive_bytes" : metric;
      const summary = data.summary[key];
      const total = {
        name:
          metric === "compressed_bytes"
            ? "Total download"
            : "Total unpacked payload",
        total: true,
        baseline: { [metric]: summary.baseline },
        candidate: { [metric]: summary.candidate },
        delta: { [metric]: summary.delta },
      };
      // Category rows plus ZIP overhead reconcile to the total. The total is
      // visually separated and must never be added to its own components.
      return [
        total,
        ...data.categories,
        ...(metric === "compressed_bytes" ? [data.overhead] : []),
      ];
    }
    return isComparison && view === "packages" ? packageRows() : data[view];
  }
  function directoryButton(row) {
    const button = element("button", label(row));
    button.setAttribute("aria-label", `Open directory ${row.name}`);
    button.onclick = () => {
      prefix = row.components;
      page = 0;
      render();
    };
    return button;
  }
  function table() {
    let rows = rowsForView();
    const query = $("filter").value.toLocaleLowerCase();
    rows = rows.filter(
      (row) =>
        (!query ||
          [
            label(row),
            row.baseline_path,
            row.candidate_path,
            row.category,
            row.package_path,
          ]
            .filter(Boolean)
            .join(" ")
            .toLocaleLowerCase()
            .includes(query)) &&
        (isComparison ||
          !$("native").checked ||
          view !== "files" ||
          row.native_candidate),
    );
    rows = [...rows].sort(
      (a, b) =>
        Number(Boolean(b.total)) - Number(Boolean(a.total)) ||
        (descending ? -1 : 1) * compare(value(a, sortKey), value(b, sortKey)) ||
        compare(label(a), label(b)),
    );
    page = Math.min(page, Math.max(0, Math.ceil(rows.length / pageSize) - 1));
    const columns = isComparison
      ? [
          ["name", "Name"],
          ...(view === "files" ? [["status", "Status"]] : []),
          ["baseline", "Baseline (kB)"],
          ["candidate", "Candidate (kB)"],
          ["delta", "Change (kB)"],
          ["percent", "Change (%)"],
        ]
      : [
          ["name", "Name"],
          [
            "size",
            metric === "compressed_bytes" ? "Compressed (kB)" : "Unpacked (kB)",
          ],
        ];
    const head = element("tr");
    for (const [key, title] of columns) {
      const th = element("th"),
        button = element("button", title);
      th.scope = "col";
      th.setAttribute(
        "aria-sort",
        sortKey === key ? (descending ? "descending" : "ascending") : "none",
      );
      button.onclick = () => {
        descending = sortKey === key ? !descending : key !== "name";
        sortKey = key;
        page = 0;
        table();
      };
      th.append(button);
      head.append(th);
    }
    $("table-head").replaceChildren(head);
    const body = document.createDocumentFragment();
    for (const row of rows.slice(page * pageSize, (page + 1) * pageSize)) {
      const tr = element("tr", undefined, row.total ? "total-row" : ""),
        name = element("td", label(row));
      name.title = label(row);
      if (row.directory) name.replaceChildren(directoryButton(row));
      if (
        row.baseline_path &&
        row.candidate_path &&
        row.baseline_path !== row.candidate_path
      )
        name.append(
          element("small", `From ${row.baseline_path} · ${row.match_rule}`),
        );
      else if (!isComparison && row.category)
        name.append(element("small", data.category_labels[row.category]));
      tr.append(name);
      for (const [key] of columns.slice(1)) {
        let text;
        if (key === "status") text = row.status || "aggregate";
        else if (key === "percent")
          text = percent(B(row.baseline[metric]), B(row.delta[metric]));
        else
          text =
            key === "delta" ? signed(value(row, key)) : format(value(row, key));
        tr.append(
          element(
            "td",
            text,
            key === "delta"
              ? value(row, key) > 0n
                ? "positive"
                : value(row, key) < 0n
                  ? "negative"
                  : ""
              : "",
          ),
        );
      }
      body.append(tr);
    }
    $("table-body").replaceChildren(body);
    $("table-count").textContent =
      `${rows.length.toLocaleString()} matching entries · ${metric === "compressed_bytes" ? "compressed" : "unpacked"} kB · up to ${pageSize} rows per page`;
    $("page-count").textContent =
      `Page ${page + 1} of ${Math.max(1, Math.ceil(rows.length / pageSize))}`;
    $("previous").disabled = page === 0;
    $("next").disabled = (page + 1) * pageSize >= rows.length;
  }
  function categories() {
    const nodes = data.categories.map((row) => {
      const node = element("div", undefined, "category");
      node.append(
        element("span", data.category_labels[row.name]),
        element("strong", format(row[metric])),
      );
      return node;
    });
    $("categories").replaceChildren(...nodes);
  }
  function treemap() {
    const groups = new Map();
    for (const file of data.files) {
      const parts = file.package_path.split("/");
      if (
        !prefix.every((p, i) => parts[i] === p) ||
        parts.length <= prefix.length
      )
        continue;
      const key = parts[prefix.length];
      if (!groups.has(key))
        groups.set(key, {
          name: key,
          size: 0n,
          path: [...prefix, key],
          directory: false,
        });
      const group = groups.get(key);
      group.size += B(file[metric]);
      group.directory ||= parts.length > prefix.length + 1;
    }
    let children = [...groups.values()]
      .filter((g) => g.size > 0n)
      .sort((a, b) => compare(b.size, a.size) || compare(a.name, b.name));
    const total = children.reduce((sum, g) => sum + g.size, 0n);
    if (children.length > 30)
      children = [
        ...children.slice(0, 30),
        {
          name: `Other ${children.length - 30} entries (see table)`,
          size: children.slice(30).reduce((s, g) => s + g.size, 0n),
          other: true,
        },
      ];
    const crumbs = [];
    for (let i = 0; i <= prefix.length; i++) {
      const button = element("button", i ? prefix[i - 1] : "Wheel root");
      if (i === prefix.length) button.setAttribute("aria-current", "location");
      button.onclick = () => {
        prefix = prefix.slice(0, i);
        treemap();
      };
      crumbs.push(button);
    }
    $("breadcrumbs").replaceChildren(...crumbs);
    const chart = $("chart");
    chart.className = "treemap";
    chart.replaceChildren();
    const colors = ["#dce8ff", "#d7f0eb", "#e9dff8", "#f9e3cb"];
    // Balanced binary partitions keep tiny rectangles out of the initial DOM.
    // Full inventories, including zero-byte entries, remain in the paged table.
    function place(items, x, y, w, h) {
      if (!items.length) return;
      if (items.length === 1) {
        const item = items[0],
          node = element(item.other ? "div" : "button", undefined, "tile");
        node.style.cssText = `left:${x}%;top:${y}%;width:${w}%;height:${h}%;background:${colors[chart.childElementCount % colors.length]}`;
        node.title = `${item.name}: ${format(item.size)} kB`;
        node.append(
          element("strong", item.name),
          element("span", `${format(item.size)} kB`),
        );
        if (!item.other)
          node.setAttribute(
            "aria-label",
            `${item.directory ? "Open directory" : "Show file"} ${item.path.join("/")}`,
          );
        if (!item.other)
          node.onclick = () => {
            if (item.directory) {
              prefix = item.path;
              treemap();
            } else {
              $("view").value = view = "files";
              $("filter").value = item.path.join("/");
              page = 0;
              table();
            }
          };
        chart.append(node);
        return;
      }
      const sum = items.reduce((s, g) => s + g.size, 0n);
      let split = 1,
        first = items[0].size;
      while (split < items.length - 1 && first < sum / 2n) {
        first += items[split].size;
        split++;
      }
      const fraction = ratio(first, sum);
      if (w > h) {
        place(items.slice(0, split), x, y, w * fraction, h);
        place(items.slice(split), x + w * fraction, y, w * (1 - fraction), h);
      } else {
        place(items.slice(0, split), x, y, w, h * fraction);
        place(items.slice(split), x, y + h * fraction, w, h * (1 - fraction));
      }
    }
    place(children, 0, 0, 100, 100);
    if (!children.length)
      chart.append(
        element(
          "p",
          "No nonzero payload in this directory. Empty files remain in the table.",
        ),
      );
    $("chart-note").textContent =
      `${format(total)} kB in ${prefix.join("/") || "wheel root"}. Select a directory to drill down; small and empty files remain searchable below.`;
  }
  function bars() {
    $("chart-title").textContent =
      view === "overview"
        ? "Size changes (kB)"
        : "Largest increases and decreases (kB)";
    $("breadcrumbs").replaceChildren();
    if (view === "packages") {
      for (let i = 0; i <= prefix.length; i++) {
        const button = element("button", i ? prefix[i - 1] : "Wheel root");
        if (i === prefix.length)
          button.setAttribute("aria-current", "location");
        button.onclick = () => {
          prefix = prefix.slice(0, i);
          page = 0;
          render();
        };
        $("breadcrumbs").append(button);
      }
    }
    const rows = rowsForView(),
      delta = (r) => B(r.delta[metric]);
    const increases = rows
      .filter((r) => !r.total && delta(r) > 0n)
      .sort(
        (a, b) => compare(delta(b), delta(a)) || compare(label(a), label(b)),
      );
    const decreases = rows
      .filter((r) => !r.total && delta(r) < 0n)
      .sort(
        (a, b) => compare(delta(a), delta(b)) || compare(label(a), label(b)),
      );
    const displayedIncreases = increases
      .filter((r) => rounded(delta(r)))
      .slice(0, Number(data.top));
    const displayedDecreases = decreases
      .filter((r) => rounded(delta(r)))
      .slice(0, Number(data.top));
    const selected = [
      ...rows.filter((r) => r.total),
      ...displayedIncreases,
      ...displayedDecreases,
    ];
    const max = selected.reduce(
        (m, r) => (abs(delta(r)) > m ? abs(delta(r)) : m),
        0n,
      ),
      chart = $("chart");
    chart.className = "";
    chart.replaceChildren();
    for (const row of selected) {
      const d = delta(row),
        node = element(
          "div",
          undefined,
          row.total ? "bar-row total-row" : "bar-row",
        ),
        name = element("span", label(row), "bar-label");
      name.title = label(row);
      if (row.directory) name.replaceChildren(directoryButton(row));
      const track = element("div", undefined, "bar-track"),
        fill = element(
          "div",
          undefined,
          "bar-fill" + (d < 0n ? " negative" : ""),
        ),
        width = ratio(abs(d), max) * 50;
      fill.style.width = `${width}%`;
      fill.style.left = `${d < 0n ? 50 - width : 50}%`;
      track.append(fill);
      track.setAttribute("aria-hidden", "true");
      node.append(
        name,
        track,
        element("strong", signed(d), d < 0n ? "negative" : "positive"),
      );
      chart.append(node);
    }
    if (!selected.length)
      chart.append(
        element(
          "p",
          "No changes at this display precision. All entries, including zero-byte files, remain in the table.",
        ),
      );
    $("chart-note").textContent =
      (view === "overview"
        ? "Total shown first, followed by its category changes. "
        : "") +
      "Positive: size increase";
  }
  function render() {
    if (isComparison) {
      bars();
      const summary =
        data.summary[metric === "compressed_bytes" ? "archive_bytes" : metric];
      $("gross-changes").textContent =
        `Growth +${format(summary.growth)} kB · shrinkage −${format(summary.shrinkage)} kB. Calculated from individual files${metric === "compressed_bytes" ? " and ZIP overhead" : ""}; grouped changes may cancel out.`;
      $("overhead").hidden =
        view === "overview" || metric !== "compressed_bytes";
      $("overhead").textContent =
        `ZIP overhead: ${format(data.overhead.baseline.compressed_bytes)} → ${format(data.overhead.candidate.compressed_bytes)} kB (${signed(data.overhead.delta.compressed_bytes)}). Included in total download size, excluded from these member breakdowns.`;
    } else {
      categories();
      treemap();
      $("overhead").textContent =
        `ZIP overhead: ${format(data.totals.overhead_bytes)} kB. Added to compressed member sizes to reach the download total; excluded from directory and category breakdowns.`;
    }
    table();
  }
  $("metric").onchange = () => {
    metric = $("metric").value;
    page = 0;
    render();
  };
  $("view").onchange = () => {
    view = $("view").value;
    page = 0;
    render();
  };
  $("filter").oninput = () => {
    page = 0;
    table();
  };
  $("native").onchange = () => {
    page = 0;
    table();
  };
  $("previous").onclick = () => {
    page--;
    table();
  };
  $("next").onclick = () => {
    page++;
    table();
  };
  render();
})();

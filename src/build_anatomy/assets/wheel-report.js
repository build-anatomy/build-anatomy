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
  if (isComparison) $("view").value = view;
  $("native-label").hidden = isComparison;
  $("category-section").hidden = isComparison;
  $("total-size").hidden = isComparison;
  const label = (row) =>
    view === "overview"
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
    if (view === "packages") return packageRows();
    return data[view];
  }
  function directoryButton(row) {
    const button = element("button", label(row));
    button.setAttribute("aria-label", `Open directory ${row.name}`);
    button.onclick = () => {
      prefix = row.components;
      page = 0;
      render();
      // The activating button was replaced; move focus into the new directory.
      $("breadcrumbs").querySelector('[aria-current="location"]').focus();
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
        $("table-head")
          .querySelector(
            'th[aria-sort="ascending"] button, th[aria-sort="descending"] button',
          )
          .focus();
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
    // Keep a stable order across wheels and metrics. This is presentation order,
    // independent of the precedence used to classify files into disjoint groups.
    const order = [
      "extensions",
      "bundled-libraries",
      "native",
      "python",
      "stubs",
      "tests",
      "development",
      "data",
      "metadata",
      "other",
    ];
    function row(name, count, size, total = false) {
      const tr = element("tr", undefined, total ? "total-row" : "");
      tr.append(
        element("td", name),
        element("td", count),
        element("td", format(size)),
      );
      return tr;
    }
    const groups = new Map(data.categories.map((group) => [group.name, group]));
    const rows = order
      .filter((key) => groups.has(key))
      .map((key) => {
        const group = groups.get(key);
        return row(
          data.category_labels[key],
          B(group.file_count).toLocaleString("en-US"),
          group[metric],
        );
      });
    const compressed = metric === "compressed_bytes";
    if (compressed)
      rows.push(row("ZIP overhead", "—", data.totals.overhead_bytes));
    $("categories").replaceChildren(...rows);
    const total = data.totals[compressed ? "archive_bytes" : metric];
    $("category-total").replaceChildren(
      row(
        "Total",
        B(data.totals.file_count).toLocaleString("en-US"),
        total,
        true,
      ),
    );
    // MB with one decimal place here; the table below keeps whole-kB precision.
    const tenths = (B(total) + 50000n) / 100000n;
    $("total-size").textContent =
      `Total size: ${(tenths / 10n).toLocaleString("en-US")}.${tenths % 10n} MB`;
  }
  function directoryRows() {
    const groups = new Map();
    for (const file of data.files) {
      const parts = file.package_path.split("/");
      if (
        !prefix.every((p, i) => parts[i] === p) ||
        parts.length <= prefix.length
      )
        continue;
      const components = [...prefix, parts[prefix.length]],
        name = components.join("/");
      if (!groups.has(name))
        groups.set(name, {
          name,
          components,
          directory: false,
          compressed_bytes: 0n,
          uncompressed_bytes: 0n,
        });
      const group = groups.get(name);
      for (const key of ["compressed_bytes", "uncompressed_bytes"])
        group[key] += B(file[key]);
      group.directory ||= parts.length > prefix.length + 1;
    }
    return [...groups.values()];
  }
  function breadcrumbs() {
    const crumbs = [];
    for (let i = 0; i <= prefix.length; i++) {
      const button = element("button", i ? prefix[i - 1] : "Wheel root");
      if (i === prefix.length) button.setAttribute("aria-current", "location");
      button.onclick = () => {
        prefix = prefix.slice(0, i);
        page = 0;
        render();
        $("breadcrumbs").querySelector('[aria-current="location"]').focus();
      };
      crumbs.push(button);
    }
    $("breadcrumbs").replaceChildren(...crumbs);
  }
  function directoryBars() {
    const children = directoryRows()
      .filter((row) => row[metric] > 0n)
      .sort((a, b) => compare(b[metric], a[metric]) || compare(a.name, b.name));
    const total = children.reduce((sum, row) => sum + row[metric], 0n);
    const selected = children.slice(0, Number(data.top));
    // Bound the chart's DOM work without losing any payload from the breakdown.
    // The full inventory, including tiny and empty files, stays in the table.
    if (children.length > selected.length)
      selected.push({
        name: `Other ${children.length - selected.length} entries`,
        other: true,
        [metric]: children
          .slice(selected.length)
          .reduce((sum, row) => sum + row[metric], 0n),
      });
    const max = selected.reduce(
      (largest, row) => (row[metric] > largest ? row[metric] : largest),
      0n,
    );
    breadcrumbs();
    const chart = $("chart");
    chart.className = "size-bars";
    chart.replaceChildren();
    for (const row of selected) {
      const node = element("div", undefined, "bar-row"),
        name = element("span", row.name, "bar-label");
      name.title = row.name;
      if (row.directory) name.replaceChildren(directoryButton(row));
      else if (!row.other) {
        const button = element("button", row.name);
        button.setAttribute("aria-label", `Show file ${row.name}`);
        button.onclick = () => {
          $("filter").value = row.name;
          page = 0;
          table();
        };
        name.replaceChildren(button);
      }
      const track = element("div", undefined, "bar-track"),
        fill = element("div", undefined, "bar-fill");
      fill.style.width = `${ratio(row[metric], max) * 100}%`;
      track.append(fill);
      track.setAttribute("aria-hidden", "true");
      node.append(name, track, element("strong", format(row[metric])));
      chart.append(node);
    }
    if (!selected.length)
      chart.append(
        element(
          "p",
          "No nonzero payload in this directory. Empty files remain in the table.",
        ),
      );
    $("chart-note").textContent =
      `${format(total)} kB in ${prefix.join("/") || "wheel root"}. Select a directory to drill down. Categories and directories are alternative breakdowns of the same files.`;
  }
  function bars() {
    $("chart-title").textContent =
      view === "overview"
        ? "Size changes (kB)"
        : "Largest increases and decreases (kB)";
    $("breadcrumbs").replaceChildren();
    if (view === "packages") breadcrumbs();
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
        : "") + "Positive: size increase";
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
      directoryBars();
      $("overhead").hidden = true;
    }
    table();
  }
  $("metric").onchange = () => {
    metric = $("metric").value;
    page = 0;
    render();
  };
  if (isComparison) {
    $("view").onchange = () => {
      view = $("view").value;
      page = 0;
      render();
    };
  }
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

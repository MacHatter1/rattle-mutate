(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const data = JSON.parse($("evidence").textContent);
  const rows = data.mutations;
  const labels = {
    survived: "Survived", rejected: "Rejected", timeout: "Timeout", compile_error: "Compile error",
    inconclusive: "Inconclusive", other_goal: "Other goal", not_run: "Not run",
  };
  const namespace = "http://www.w3.org/2000/svg";
  const node = (tag, cls = "", value = "") => {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    el.textContent = value;
    return el;
  };
  const svg = (tag, attributes) => {
    const el = document.createElementNS(namespace, tag);
    for (const [k, v] of Object.entries(attributes)) el.setAttribute(k, v);
    return el;
  };
  const icon = name => {
    const el = svg("svg", {class: "icon", "aria-hidden": "true"});
    el.append(svg("use", {href: "#" + name}));
    return el;
  };
  const action = (text, callback, cls = "") => {
    const el = node("button", cls, text);
    el.addEventListener("click", callback);
    return el;
  };
  function download(name, body, mime) {
    const link = node("a");
    link.download = name;
    link.href = URL.createObjectURL(new Blob([body], {type: mime}));
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 30000);
  }
  const number = n => String(n + 1).padStart(2, "0");
  const category = status => ["rejected", "survived"].includes(status) ? status : "unresolved";
  const symbol = status => ({rejected: "check", survived: "split"})[status] || "unknown";
  const locationOf = r => r.file + ":" + r.line + ":" + r.column;
  const duration = ms => ms < 1000 ? ms + " ms" : (ms / 1000).toFixed(1) + " s";
  const shortEdit = row => row.old.trim() + " → " + (row.new.trim() || "∅");
  const byHash = () => rows.findIndex(r => "#" + r.id === location.hash);
  let selected = byHash();
  if (selected < 0 && data.replay) {
    let maximum = 0;
    rows.forEach((r, i) => {
      if (r.status === "survived" && r.replay.differences.length > maximum) {
        maximum = r.replay.differences.length;
        selected = i;
      }
    });
  }
  if (selected < 0) selected = rows.findIndex(r => r.status === "survived");
  if (selected < 0) selected = 0;
  let indices = [], filter = "all";

  function evidence(run, title) {
    const box = node("details", "proof");
    const head = node("summary", "", title);
    const timing = run.elapsed_ms == null ? "" : duration(run.elapsed_ms);
    head.append(node("span", "time", timing));
    const body = node("div", "log");
    const status = run.code == null ? "No exit code" : "Exit " + run.code;
    body.append(node("p", "", status + " · " + run.reason));
    if (run.output) body.append(node("pre", "", run.output));
    box.append(head, body);
    return box;
  }

  function controls() {
    const button = $("controls");
    const status = data.blocked ? "Verification blocked" :
      !data.baseline ? "Preview only" : "Baseline passed · " + (data.probes.length === 1 ? "Probe rejected" : data.probes.length + " probes rejected");
    button.append(icon(data.blocked || !data.baseline ? "unknown" : "check"), node("span", "", status), icon("next"));
    button.onclick = () => $("checks").showModal();
    $("close").onclick = () => $("checks").close();
    const target = data.target || (data.driver === "preview" ? "No command ran" : "Custom verifier");
    $("runs").append(node("p", "", target + " · " + data.timeout_seconds + " s limit per call"));
    if (data.baseline) {
      $("runs").append(node("p", "", "A clean build must pass. A separate copy of each selected file must then fail on a deliberately false return goal. This checks that the verifier reads the file and runs proofs."));
      $("runs").append(evidence(data.baseline, "Clean baseline"));
      for (const check of data.probes) $("runs").append(evidence(check, "Probe in " + check.file));
      if (data.provenance) $("runs").append(node("p", "", data.provenance));
    }
    for (const [file, hash] of Object.entries(data.sources)) {
      $("runs").append(node("h3", "", file + " · SHA-256"), node("code", "", hash));
    }
  }

  function diff(row) {
    const box = node("div", "code");
    const bar = node("div", "codebar");
    const label = node("span", "", locationOf(row));
    const patch = action("Save patch", () => download(row.id + ".patch", row.diff, "text/plain"));
    patch.prepend(icon("download"));
    bar.append(label, patch);
    const contract = node("pre", "contract");
    const heading = node("span", "lock", "Unchanged signature and clauses");
    heading.prepend(icon("lock"));
    contract.append(heading, document.createTextNode(row.header));
    box.append(bar, contract);
    for (const [sign, text, value, cls] of [["−", row.before, row.old, "del"], ["+", row.after, row.new, "add"]]) {
      const line = node("div", "line " + cls);
      const before = Array.from(text).slice(0, row.column - 1).join("");
      const after = text.slice(before.length + value.length);
      const code = node("code");
      code.append(document.createTextNode(before), node("mark", "", value || "∅"), document.createTextNode(after));
      line.append(node("span", "", sign), code);
      box.append(line);
    }
    return box;
  }

  function replay(row) {
    const {before, after, differences} = row.replay;
    const box = node("div", "replay");
    const title = node("div", "plot-title");
    const count = differences.length;
    title.append(node("h3", "", "Volume replay"), node("span", "difference", count ? count + " of 256 outputs differ" : "All 256 outputs match"));
    const canvas = node("div", "plot");
    const chart = svg("svg", {viewBox: "0 0 512 110", preserveAspectRatio: "none", "aria-hidden": "true"});
    const top = Math.max(...before, ...after, 1);
    const y = value => 101 - value * 92 / top;
    for (const y of [9, 55, 101]) chart.append(svg("line", {x1:0,x2:512,y1:y,y2:y,class:"gridline"}));
    let area = "";
    for (const x of differences) area += "M" + (x * 2) + " " + y(before[x]) + "h2V" + y(after[x]) + "h-2Z";
    chart.append(svg("path", {d:area, fill:"#fff0d6"}));
    for (const [values, cls] of [[before, "original"], [after, "edited"]]) {
      const d = "M0 " + y(values[0]) + values.map(n => "V" + y(n) + "h2").join("");
      chart.append(svg("path", {d,class:cls,"vector-effect":"non-scaling-stroke",fill:"none"}));
    }
    const marker = svg("line", {y1:0,y2:110,class:"marker"});
    chart.append(marker);
    const axis = node("div", "axis");
    axis.append(node("span", "", top), node("span", "", 0));
    canvas.append(axis, chart);
    const slider = node("input");
    slider.type = "range";
    slider.setAttribute("aria-label", "Input volume");
    slider.min = 0;
    slider.max = 255;
    slider.value = count ? differences[Math.floor(count / 2)] : 128;
    const line = node("div", "measure");
    const input = node("strong"), original = node("strong"), edited = node("strong");
    for (const [label, field, cls] of [["Input",input,""],["Original",original,"blue"],["Edited",edited,"orange"]]) {
      const n = node("span", cls, label + " ");
      n.append(field);
      line.append(n);
    }
    const update = () => {
      const x = +slider.value;
      input.textContent = String(x);
      original.textContent = String(before[x]);
      edited.textContent = String(after[x]);
      slider.setAttribute("aria-valuetext", x + ", original " + before[x] + ", edited " + after[x]);
      for (const attr of ["x1","x2"]) marker.setAttribute(attr, x * 2 + 1);
    };
    slider.oninput = update;
    if (count) {
      const first = action("First difference", () => {
        slider.value = differences[0];
        update();
      });
      first.prepend(icon("reset"));
      line.append(first);
    }
    update();
    box.append(title, canvas, slider, line, node("p","method","Measured separately with rustc on the same function bodies, with contracts removed. Gate uses 0 for false and 1 for true."));
    return box;
  }

  function select(index, changeHash = true) {
    selected = index;
    const row = rows[index];
    const pos = indices.indexOf(index);
    const label = labels[row.status];
    $("mobile").value = String(index);
    $("fn").textContent = row.function;
    $("position").textContent = number(pos) + " / " + indices.length;
    $("back").disabled = pos <= 0;
    $("forward").disabled = pos + 1 === indices.length;
    $("status").className = "badge " + category(row.status);
    $("status").replaceChildren(icon(symbol(row.status)), document.createTextNode(label));
    const where = node("p", "reason", row.reason);
    const metadata = node("div", "meta");
    metadata.append(node("span", "", row.operator + " edit"), node("code", "", "goal " + row.expected_goal), node("code", "", row.id));
    $("content").replaceChildren(metadata, diff(row));
    if (row.replay) $("content").append(replay(row));
    else $("content").append(where);
    if (row.status !== "not_run") {
      const details = evidence(row, "Verifier output" + (row.goals.length ? " · " + row.goals.join(", ") : ""));
      if (!row.replay) details.open = true;
      $("content").append(details);
    }
    for (const b of $("list").children) {
      if (b.dataset.index === String(index)) {
        b.setAttribute("aria-current","true");
        if (b.offsetTop < $("list").scrollTop || b.offsetTop + b.offsetHeight > $("list").scrollTop + $("list").clientHeight)
          $("list").scrollTop = b.offsetTop - 70;
      } else b.removeAttribute("aria-current");
    }
    if (changeHash && location.hash !== "#" + row.id) location.hash = row.id;
    $("live").textContent = row.function + " · " + label + " · " + shortEdit(row);
  }

  function refresh() {
    const query = $("query").value.toLowerCase().trim();
    indices = [];
    $("list").replaceChildren();
    $("mobile").replaceChildren();
    for (const b of $("filters").children) b.setAttribute("aria-pressed", String(b.dataset.key === filter));
    rows.forEach((r, index) => {
      if (filter !== "all" && filter !== category(r.status)) return;
      if (![r.function, r.file, r.id, r.operator, shortEdit(r), labels[r.status], locationOf(r)].join(" ").toLowerCase().includes(query)) return;
      indices.push(index);
      const b = action("", () => select(index), "item " + category(r.status));
      b.dataset.index = index;
      const text = number(index) + " " + r.function + " " + shortEdit(r) + " · " + r.line + ":" + r.column + " · " + labels[r.status];
      b.title = text + " · " + locationOf(r);
      const option = node("option", "", text);
      option.value = String(index);
      b.append(node("span","num",number(index)), node("code","name",r.function), node("span","pos",r.line + ":" + r.column), node("code","edit",shortEdit(r)),
               icon(symbol(r.status)), node("span", "sr", labels[r.status] + " " + locationOf(r)));
      $("list").append(b);
      $("mobile").append(option);
    });
    $("detail").hidden = !indices.length;
    $("empty").hidden = Boolean(indices.length);
    $("mobile").disabled = !indices.length;
    if (indices.length) select(indices.includes(selected) ? selected : indices[0], false);
    else $("live").textContent = "No matching mutations";
  }

  $("project").textContent = data.project;
  $("save").onclick = () => download("mutations.json", JSON.stringify(data, null, 2) + "\n", "application/json");
  $("scope").textContent = rows.length + " of " + data.available + " edits selected · " + data.driver + " · v" + data.version;
  if (data.blocked || !data.baseline) {
    $("warning").hidden = false;
    $("warning").textContent = data.blocked || "Planning preview. The verifier has not run.";
  }
  for (const [key, label] of [["all","All edits"],["survived","Survived"],["rejected","Rejected"],["unresolved","Unresolved"]]) {
    const button = action("", () => {filter = key; refresh();}, key);
    button.dataset.key = key;
    if (key !== "all") button.append(icon(symbol(key)));
    button.append(node("span", "", label), node("b","",key === "all" ? rows.length : data.summary[key]));
    $("filters").append(button);
  }
  $("back").onclick = () => select(indices[indices.indexOf(selected) - 1]);
  $("forward").onclick = () => select(indices[indices.indexOf(selected) + 1]);
  $("query").oninput = refresh;
  $("mobile").onchange = e => select(+e.target.value);
  $("clear").onclick = () => {filter = "all"; $("query").value = ""; refresh(); $("query").focus();};
  window.addEventListener("hashchange", () => {
    const chosen = byHash();
    if (chosen >= 0 && chosen !== selected) {
      selected = chosen;
      if (!indices.includes(chosen)) { filter = "all"; $("query").value = ""; }
      refresh();
    }
  });
  controls();
  refresh();
})();

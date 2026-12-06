"use strict";

const byId = (id) => document.getElementById(id);
const canvas = byId("graph");
const ctx = canvas.getContext("2d");
const view = {
  project: null,
  selected: "",
  boxes: new Map(),
  scale: 1,
  x: 0,
  y: 0,
};
const maxNodes = 60;
const palette = { imports: "#82afff", calls: "#c5a0f8" };
let mouse;
let sourceRequest = 0;

async function api(url, options) {
  const response = await fetch(url, options);
  const body = await response.json();
  if (!response.ok)
    throw new Error(
      typeof body.detail === "string" ? body.detail : "Yêu cầu không hợp lệ.",
    );
  return body;
}

function status(message, error = false) {
  byId("status").textContent = message;
  byId("status").classList.toggle("error", error);
}

function fileButton(path) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = path;
  button.classList.toggle("selected", view.selected === path);
  button.addEventListener("click", () => select(path));
  return button;
}

function renderFiles() {
  const needle = byId("search").value.toLowerCase().trim();
  const files =
    view.project?.files.filter((file) => file.toLowerCase().includes(needle)) ??
    [];
  byId("files").replaceChildren(...files.map(fileButton));
}

function renderFindings() {
  const list = view.project.findings.map((finding) => {
    const card = document.createElement("article");
    card.className = "finding";
    const heading = document.createElement("h3");
    heading.textContent = finding.title;
    const evidence = document.createElement("p");
    evidence.className = "evidence";
    evidence.textContent = finding.evidence;
    const advice = document.createElement("p");
    advice.textContent = finding.action;
    const open = document.createElement("button");
    open.textContent = "Xem mã nguồn";
    open.addEventListener("click", () => select(finding.path));
    card.append(heading, evidence, advice, open);
    return card;
  });
  if (!list.length) {
    const empty = document.createElement("p");
    empty.textContent =
      "Chưa phát hiện vòng phụ thuộc hoặc tệp có nhiều kết nối theo các quy tắc hiện tại.";
    list.push(empty);
  }
  byId("findings").replaceChildren(...list);
}

function layout() {
  const graph = view.project;
  view.boxes.clear();
  if (!graph) return;
  const counts = new Map(graph.files.map((file) => [file, 0]));
  const neighbors = new Set();
  for (const { source, target } of graph.edges) {
    counts.set(source, counts.get(source) + 1);
    counts.set(target, counts.get(target) + 1);
    if (source === view.selected) neighbors.add(target);
    if (target === view.selected) neighbors.add(source);
  }
  const ranked = [...graph.files].sort(
    (a, b) => counts.get(b) - counts.get(a) || a.localeCompare(b),
  );
  const visible = [
    ...new Set([view.selected, ...neighbors, ...ranked].filter(Boolean)),
  ]
    .slice(0, maxNodes)
    .sort((a, b) => a.localeCompare(b));
  const columns = Math.min(
    5,
    Math.max(1, Math.ceil(Math.sqrt(visible.length))),
  );
  for (const [index, path] of visible.entries()) {
    view.boxes.set(path, {
      x: (index % columns) * 235,
      y: Math.floor(index / columns) * 82,
      w: 186,
      h: 45,
    });
  }
  byId("summary").textContent = [
    graph.files.length + " tệp",
    graph.edges.length + " quan hệ",
    graph.skipped ? "Bỏ qua " + graph.skipped + " tệp" : "",
    visible.length < graph.files.length
      ? "Hiển thị " + visible.length + " tệp trên sơ đồ"
      : "",
  ]
    .filter(Boolean)
    .join(" · ");
}

function fit() {
  const boxes = [...view.boxes.values()];
  if (!boxes.length) return draw();
  const width = Math.max(...boxes.map((box) => box.x + box.w));
  const height = Math.max(...boxes.map((box) => box.y + box.h));
  view.scale = Math.min(
    1.15,
    (canvas.clientWidth - 36) / width,
    (canvas.clientHeight - 36) / height,
  );
  view.x = (canvas.clientWidth - width * view.scale) / 2;
  view.y = (canvas.clientHeight - height * view.scale) / 2;
  draw();
}

function shorten(text, size) {
  return text.length <= size ? text : "…" + text.slice(1 - size);
}

function draw() {
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  const dpr = window.devicePixelRatio || 1;
  if (
    canvas.width !== Math.round(width * dpr) ||
    canvas.height !== Math.round(height * dpr)
  ) {
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
  }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, width, height);
  if (!view.project) return;
  ctx.translate(view.x, view.y);
  ctx.scale(view.scale, view.scale);
  for (const edge of view.project.edges) {
    const a = view.boxes.get(edge.source);
    const b = view.boxes.get(edge.target);
    if (!a || !b) continue;
    const down = b.y > a.y;
    const sameRow = b.y === a.y;
    const right = b.x > a.x;
    const lane = edge.kind === "calls" ? 5 : -5;
    const x1 = sameRow ? a.x + (right ? a.w : 0) : a.x + a.w / 2 + lane;
    const x2 = sameRow ? b.x + (right ? 0 : b.w) : b.x + b.w / 2 + lane;
    const y1 = sameRow ? a.y + a.h / 2 + lane : a.y + (down ? a.h : 0);
    const y2 = sameRow ? b.y + b.h / 2 + lane : b.y + (down ? 0 : b.h);
    const angle = Math.atan2(y2 - y1, x2 - x1);
    const focus =
      edge.source === view.selected || edge.target === view.selected;
    ctx.globalAlpha = view.selected ? (focus ? 0.95 : 0.2) : 0.58;
    ctx.strokeStyle = palette[edge.kind];
    ctx.lineWidth = focus ? 2.5 : 1.3;
    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.lineTo(x2, y2);
    ctx.moveTo(
      x2 - Math.cos(angle - 0.45) * 9,
      y2 - Math.sin(angle - 0.45) * 9,
    );
    ctx.lineTo(x2, y2);
    ctx.lineTo(
      x2 - Math.cos(angle + 0.45) * 9,
      y2 - Math.sin(angle + 0.45) * 9,
    );
    ctx.stroke();
  }
  ctx.globalAlpha = 1;
  for (const [path, box] of view.boxes) {
    const selected = path === view.selected;
    ctx.fillStyle = selected ? "#263d62" : "#1c2539";
    ctx.strokeStyle = selected ? "#a7c6ff" : "#4a5d7f";
    ctx.lineWidth = selected ? 2 : 1;
    ctx.beginPath();
    ctx.roundRect(box.x, box.y, box.w, box.h, 7);
    ctx.fill();
    ctx.stroke();
    const parts = path.split("/");
    ctx.font = "12px Consolas, monospace";
    ctx.fillStyle = "#eff4ff";
    ctx.fillText(shorten(parts.pop(), 23), box.x + 9, box.y + 18);
    ctx.font = "10px Consolas, monospace";
    ctx.fillStyle = "#aebcda";
    ctx.fillText(shorten(parts.join("/") || ".", 27), box.x + 9, box.y + 34);
  }
}

async function select(path) {
  view.selected = path;
  renderFiles();
  if (!view.boxes.has(path)) {
    layout();
    fit();
  } else {
    draw();
  }
  byId("source-title").textContent = path;
  const relations = view.project.edges.filter(
    (edge) => edge.source === path || edge.target === path,
  );
  byId("source-detail").textContent = relations.length + " quan hệ trong dự án";
  byId("code").textContent = "Đang tải mã nguồn…";
  const token = ++sourceRequest;
  try {
    const result = await api("/api/source?path=" + encodeURIComponent(path));
    if (token === sourceRequest) byId("code").textContent = result.source;
  } catch (error) {
    if (token === sourceRequest) byId("code").textContent = error.message;
  }
}

function show(graph) {
  if (!graph) return;
  view.project = graph;
  view.selected = "";
  sourceRequest++;
  byId("path").value = graph.root;
  byId("project").textContent = graph.name;
  byId("search").disabled = false;
  byId("search").value = "";
  byId("file-count").textContent = graph.files.length;
  byId("source-title").textContent = "Mã nguồn";
  byId("source-detail").textContent = "";
  byId("code").textContent = "Chọn một tệp để xem mã nguồn.";
  byId("legend").hidden = false;
  for (const id of ["minus", "plus", "fit", "report"])
    byId(id).disabled = false;
  renderFiles();
  renderFindings();
  layout();
  fit();
  status("Đã lập chỉ mục · CodeGraphContext");
}

function zoom(factor, x = canvas.clientWidth / 2, y = canvas.clientHeight / 2) {
  if (!view.project) return;
  const scale = Math.max(0.12, Math.min(3.5, view.scale * factor));
  const applied = scale / view.scale;
  view.x = x - (x - view.x) * applied;
  view.y = y - (y - view.y) * applied;
  view.scale = scale;
  draw();
}

byId("import").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = event.currentTarget.querySelector("button");
  button.disabled = true;
  status("Đang lập chỉ mục dự án…");
  try {
    const path = byId("path").value;
    show(
      await api("/api/import", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path }),
      }),
    );
  } catch (error) {
    status(error.message, true);
  } finally {
    button.disabled = false;
  }
});
byId("search").addEventListener("input", renderFiles);
byId("fit").addEventListener("click", fit);
byId("plus").addEventListener("click", () => zoom(1.25));
byId("minus").addEventListener("click", () => zoom(0.8));
byId("report").addEventListener("click", () => {
  const { name, files, edges, findings } = view.project;
  const blob = new Blob(
    [JSON.stringify({ name, files, edges, findings }, null, 2)],
    { type: "application/json" },
  );
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "architecture-report.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});
canvas.addEventListener(
  "wheel",
  (event) => {
    if (!view.project) return;
    event.preventDefault();
    zoom(event.deltaY < 0 ? 1.13 : 0.88, event.offsetX, event.offsetY);
  },
  { passive: false },
);
canvas.addEventListener("pointerdown", (event) => {
  if (!view.project || event.button !== 0) return;
  mouse = { x: event.clientX, y: event.clientY, viewX: view.x, viewY: view.y };
  canvas.setPointerCapture(event.pointerId);
});
canvas.addEventListener("pointermove", (event) => {
  if (!mouse) return;
  view.x = mouse.viewX + event.clientX - mouse.x;
  view.y = mouse.viewY + event.clientY - mouse.y;
  draw();
});
canvas.addEventListener("pointercancel", () => {
  mouse = undefined;
});
canvas.addEventListener("pointerup", (event) => {
  if (!mouse) return;
  if (Math.hypot(event.clientX - mouse.x, event.clientY - mouse.y) < 4) {
    const x = (event.offsetX - view.x) / view.scale;
    const y = (event.offsetY - view.y) / view.scale;
    for (const [path, b] of view.boxes) {
      if (x >= b.x && x <= b.x + b.w && y >= b.y && y <= b.y + b.h) {
        select(path);
        break;
      }
    }
  }
  mouse = undefined;
});
new ResizeObserver(fit).observe(canvas);
api("/api/project")
  .then(show)
  .catch((error) => status(error.message, true));

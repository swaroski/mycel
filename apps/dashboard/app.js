const crateGrid = document.getElementById("crate-grid");
for (const c of CRATES) {
  const card = document.createElement("div");
  card.className = "card";
  card.innerHTML = `<h3>${c.name}</h3><p>${c.desc}</p><div class="meta">${c.tests} tests passing</div>`;
  crateGrid.appendChild(card);
}

const heroStats = document.getElementById("hero-stats");
const total = CRATES.reduce((sum, c) => sum + c.tests, 0);
const phasesDone = PHASES.filter((p) => p.tag === "done").length;
heroStats.innerHTML = `
  <span><em>${CRATES.length}</em> crates</span>
  <span><em>${total}</em> tests</span>
  <span><em>${phasesDone}</em> phases shipped</span>`;

const ticker = document.getElementById("test-ticker");
for (const c of CRATES) {
  const row = document.createElement("div");
  row.className = "row";
  row.innerHTML = `<span>${c.name}</span><span class="n">${c.tests} ok</span>`;
  ticker.appendChild(row);
}
const totalRow = document.createElement("div");
totalRow.className = "row";
totalRow.innerHTML = `<span>total (${SNAPSHOT_DATE})</span><span class="n">${total} ok</span>`;
ticker.appendChild(totalRow);

const timeline = document.getElementById("activity-timeline");
for (const e of ACTIVITY) {
  const row = document.createElement("div");
  row.className = "tl-row";
  row.innerHTML = `
    <span class="tl-t">${e.t}</span>
    <span class="tl-dot" style="background:${KIND_COLOR[e.kind] ?? "#6b7280"}"></span>
    <span class="tl-agent">${e.agent}</span>
    <span class="tl-kind">${e.kind}</span>
    <span class="tl-label">${e.label}</span>`;
  timeline.appendChild(row);
}

// Live agent-collaboration graph (vis-network): agents spawn in as nodes the
// moment they first appear in ACTIVITY, edges pulse for each interaction
// that names a `peer`, then the whole trace loops.
const agentNames = [...new Set(ACTIVITY.map((e) => e.agent))];
const nodes = new vis.DataSet(
  agentNames.map((name) => ({
    id: name,
    label: name,
    hidden: true,
    color: { background: "#111318", border: "#5eead4" },
    font: { color: "#d8dbe0", face: "JetBrains Mono, monospace", size: 13 },
  })),
);
const edges = new vis.DataSet();
const graph = new vis.Network(
  document.getElementById("collab-graph"),
  { nodes, edges },
  {
    physics: { solver: "forceAtlas2Based", stabilization: false },
    interaction: { dragView: false, zoomView: false },
    edges: { smooth: { type: "dynamic" }, color: "#22262e", width: 1 },
  },
);

const caption = document.getElementById("collab-caption");
let step = 0;
function playStep() {
  const e = ACTIVITY[step % ACTIVITY.length];
  if (step % ACTIVITY.length === 0) {
    nodes.update(agentNames.map((name) => ({ id: name, hidden: true })));
    edges.clear();
  }
  nodes.update({ id: e.agent, hidden: false });
  caption.textContent = `${e.t} — ${e.agent}: ${e.label}`;
  if (e.peer) {
    nodes.update({ id: e.peer, hidden: false });
    const edgeId = `${e.agent}->${e.peer}@${step}`;
    edges.add({
      id: edgeId,
      from: e.agent,
      to: e.peer,
      color: KIND_COLOR[e.kind] ?? "#6b7280",
      width: 3,
    });
    setTimeout(() => edges.update({ id: edgeId, width: 1, color: "#22262e" }), 900);
  }
  step++;
}
playStep();
setInterval(playStep, 1300);

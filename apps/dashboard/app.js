const crateGrid = document.getElementById("crate-grid");
for (const c of CRATES) {
  const card = document.createElement("div");
  card.className = "card";
  card.innerHTML = `<h3>${c.name}</h3><p>${c.desc}</p><div class="meta">${c.tests} tests passing</div>`;
  crateGrid.appendChild(card);
}

const phaseList = document.getElementById("phase-list");
for (const p of PHASES) {
  const li = document.createElement("li");
  li.className = p.tag;
  const tagText = p.tag === "done" ? "done" : p.tag === "progress" ? "wip" : "later";
  li.innerHTML = `<span class="tag">${tagText}</span><span>${p.label}</span>`;
  phaseList.appendChild(li);
}

const ticker = document.getElementById("test-ticker");
const total = CRATES.reduce((sum, c) => sum + c.tests, 0);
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

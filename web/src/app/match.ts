/** Which solvers can use some files, judged by the names of their columns. Kept apart from the screens, so a check can load it. */
import type { SolverInfo } from '../lib/api';

export interface Table { name: string; columns: string[]; rows: number }
export interface Match { solver: string; summary: string; /** Role to file. */ files: Record<string, string>; /** What the files lack, as `role: column, column`. */ lacks: string[] }

const plain = (column: string) => column.trim().toLowerCase().replace(/[\s-]+/g, '_');

/** The heads of a CSV file and how many lines follow them. A quoted head may hold a comma. */
export function readTable(name: string, text: string): Table {
  const lines = text.replace(/^\uFEFF/, '').split(/\r?\n/).filter((l) => l.trim());
  const head = lines[0] ?? '';
  const by = [',', ';', '\t'].sort((a, b) => head.split(b).length - head.split(a).length)[0];
  const cells: string[] = [''];
  let quoted = false;
  for (const c of head) {
    if (c === '"') quoted = !quoted;
    else if (c === by && !quoted) cells.push('');
    else cells[cells.length - 1] += c;
  }
  return { name, columns: cells.map(plain).filter(Boolean), rows: Math.max(0, lines.length - 1) };
}

/** A column written the way much of Europe does, as solvers read it: 1.234,50 becomes 1234.50 and 18.02.2026 becomes 2026-02-18. It changes only what the whole column leaves no doubt about. */
function tidied(cells: string[]): string[] {
  const full = cells.map((c) => c.trim()).filter(Boolean);
  if (!full.length) return cells;
  const days = full.map((c) => /^(\d{1,2})([./-])(\d{1,2})\2(\d{4})$/.exec(c));
  if (days.every((d) => d !== null)) {
    const first = days.some((d) => +d[1] > 12 || d[2] === '.'), second = days.some((d) => +d[3] > 12);
    if (first === second) return cells;
    return cells.map((c) => { const [a, b, year] = c.trim().split(/[./-]/); return c.trim() ? `${year}-${(first ? b : a).padStart(2, '0')}-${(first ? a : b).padStart(2, '0')}` : ''; });
  }
  // One number whose comma cannot part thousands settles it for the column.
  const comma = full.every((c) => /^[-+]?[$£€]?\s?(\d{1,3}(\.\d{3})+|\d+)(,\d+)?\s?[$£€%]?$/.test(c)) && full.some((c) => /,\d{1,2}(\D|$)|,\d{4}|\.\d{3},|^\D*(\d{4,}|0),/.test(c));
  return comma ? cells.map((c) => c.replace(/\./g, '').replace(',', '.')) : cells;
}

/** The same file with commas between its cells and other heads, as solvers read it. `names` maps a head as `readTable` gives it. */
export function renamed(text: string, names: Record<string, string>): string {
  const body = text.replace(/^\uFEFF/, '').replace(/^\s*\n/, '');
  const head = body.split(/\r?\n/)[0];
  const by = [',', ';', '\t'].sort((a, b) => head.split(b).length - head.split(a).length)[0];
  const rows: string[][] = [['']];
  let quoted = false;
  for (let i = 0; i < body.length; i++) {
    const c = body[i], row = rows[rows.length - 1];
    if (quoted) {
      if (c !== '"') row[row.length - 1] += c;
      else if (body[i + 1] === '"') { row[row.length - 1] += c; i++; } else quoted = false;
    } else if (c === '"') quoted = true;
    else if (c === by) row.push('');
    else if (c === '\n') rows.push(['']);
    else if (c !== '\r') row[row.length - 1] += c;
  }
  const taken = new Set(Object.values(names));
  rows[0] = rows[0].map((h) => names[plain(h)] ?? (taken.has(plain(h)) ? `other ${plain(h)}` : plain(h)));
  const kept = rows.filter((r) => r.some((c) => c.trim()));
  kept[0].forEach((_, i) => tidied(kept.slice(1).map((r) => r[i] ?? '')).forEach((c, n) => { if (i < kept[n + 1].length) kept[n + 1][i] = c; }));
  return kept.map((r) => r.map((c) => (/[",\n]/.test(c) ? `"${c.replace(/"/g, '""')}"` : c)).join(',')).join('\n') + '\n';
}

/** Those that can start come first, then those that lack at most three columns. */
export function matches(tables: Table[], solvers: SolverInfo[]): Match[] {
  const found: (Match & { score: number })[] = [];
  for (const s of solvers.filter((x) => !x.missing)) {
    // A role without columns may want a zip or a program, so its description has to speak of a table.
    const roles = Object.entries(s.datasets).filter(([, d]) => !d.folder && (d.columns.length > 0 || /\bCSV\b|\btable\b|one row/i.test(d.description)));
    const files: Record<string, string> = {};
    const lacks: string[] = [];
    let hits = 0, short = 0;
    // The role with the most columns to recognize chooses first.
    const pairs = roles.flatMap(([role, d]) => tables.map((t) => {
      const wanted = d.columns.map(plain);
      const has = wanted.filter((c) => t.columns.includes(c)).length;
      const also = d.optional_columns.map(plain).filter((c) => t.columns.includes(c)).length;
      const named = plain(t.name.replace(/\.\w+$/, '')).includes(role) ? 1 : 0;
      return { role, t, has, all: wanted.length, score: has + also / 4 + named, required: d.required };
    })).filter((p) => p.has > 0 || (p.all === 0 && p.required)).sort((a, b) => b.has / (b.all || 1) - a.has / (a.all || 1) || b.score - a.score);
    for (const p of pairs) {
      if (files[p.role] || Object.values(files).includes(p.t.name)) continue;
      // A file that fits an optional table only in part is no reason to ask for the rest.
      if (p.has < p.all && !p.required) continue;
      if (p.has * 2 < p.all) continue;
      files[p.role] = p.t.name;
      hits += p.score;
      if (p.has < p.all) {
        const gone = s.datasets[p.role].columns.filter((c) => !p.t.columns.includes(plain(c)));
        short += gone.length;
        lacks.push(`${p.role}: ${gone.join(', ')}`);
      }
    }
    if (!Object.keys(files).length) continue;
    for (const [role, d] of Object.entries(s.datasets)) if (d.required && !files[role]) { short += Math.max(1, d.columns.length); lacks.push(`${role}: ${d.columns.join(', ') || 'a file'}`); }
    if (short <= 3) found.push({ solver: s.name, summary: s.summary, files, lacks, score: hits - 2 * short });
  }
  return found.sort((a, b) => +(a.lacks.length > 0) - +(b.lacks.length > 0) || b.score - a.score || a.solver.localeCompare(b.solver)).map((m) => ({ solver: m.solver, summary: m.summary, files: m.files, lacks: m.lacks }));
}

/** Rows of a CSV file as objects, by the names in its first row. Fields may be quoted and hold commas, quotes and line breaks. */
export function parseCsv(text: string): Record<string, string>[] {
  const rows: string[][] = [[]];
  let field = '';
  let quoted = false;
  const s = text.replace(/^\uFEFF/, '');
  const end = () => { rows[rows.length - 1].push(field); field = ''; };
  for (let i = 0; i < s.length; i++) {
    const c = s[i];
    if (quoted) {
      if (c !== '"') field += c;
      else if (s[i + 1] === '"') { field += '"'; i++; }
      else quoted = false;
    } else if (c === '"') quoted = true;
    else if (c === ',') end();
    else if (c === '\n') { end(); rows.push([]); }
    else if (c !== '\r') field += c;
  }
  end();
  const [head, ...body] = rows.filter((r) => r.some((f) => f.trim()));
  return (body ?? []).map((r) => Object.fromEntries(head.map((name, i) => [name.trim().toLowerCase(), (r[i] ?? '').trim()])));
}

/** Reads the tables in a file as CSV text: the file itself, or each sheet of an Excel workbook. Kept apart from the screens, so a check can load it. */
import { readTable, type Table } from './match.ts';

export type Loaded = Table & { text: string };

/** Excel on Windows still saves CSV in its own code page, and "Unicode text" in UTF-16. */
function decode(bytes: Uint8Array): string {
  if (bytes[0] === 0xff && bytes[1] === 0xfe) return new TextDecoder('utf-16le').decode(bytes);
  try {
    return new TextDecoder('utf-8', { fatal: true }).decode(bytes);
  } catch {
    return new TextDecoder('windows-1252').decode(bytes);
  }
}

/** The tables of a file. A workbook gives one for each sheet that holds something. */
export async function tablesIn(name: string, bytes: Uint8Array): Promise<Loaded[]> {
  if (bytes[0] === 0xd0 && bytes[1] === 0xcf) throw new Error(`${name} is an old or a locked Excel file. Save it as .xlsx without a password, or as CSV.`);
  const sheets = bytes[0] === 0x50 && bytes[1] === 0x4b ? await workbook(name, bytes) : [{ name, text: decode(bytes) }];
  return sheets.map(({ name: n, text }) => ({ ...readTable(n, text), text }));
}

/** The parts of a zip file, unpacked when asked for. */
function unzip(bytes: Uint8Array): (path: string) => Promise<string | null> {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  let end = bytes.length - 22;
  while (end >= 0 && view.getUint32(end, true) !== 0x06054b50) end--;
  if (end < 0) throw new Error('The file is cut off.');
  const parts = new Map<string, { at: number; size: number; packed: boolean }>();
  for (let i = 0, at = view.getUint32(end + 16, true); i < view.getUint16(end + 10, true); i++) {
    const long = view.getUint16(at + 28, true);
    parts.set(new TextDecoder().decode(bytes.subarray(at + 46, at + 46 + long)), { at: view.getUint32(at + 42, true), size: view.getUint32(at + 20, true), packed: view.getUint16(at + 10, true) !== 0 });
    at += 46 + long + view.getUint16(at + 30, true) + view.getUint16(at + 32, true);
  }
  return async (path) => {
    const part = parts.get(path);
    if (!part) return null;
    const from = part.at + 30 + view.getUint16(part.at + 26, true) + view.getUint16(part.at + 28, true);
    const raw = new Blob([bytes.slice(from, from + part.size)]);
    return new Response(part.packed ? raw.stream().pipeThrough(new DecompressionStream('deflate-raw')) : raw).text();
  };
}

const NAMED: Record<string, string> = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'" };
const plain = (xml: string) => xml.replace(/&(?:#x([\da-f]+)|#(\d+)|(\w+));/gi, (all, hex, dec, name) => (hex ? String.fromCodePoint(parseInt(hex, 16)) : dec ? String.fromCodePoint(+dec) : NAMED[name] ?? all));
/** Every element of that name, with its attributes and what is inside. The prefix before a name differs between programs. */
const each = (xml: string, tag: string) => [...xml.matchAll(new RegExp(`<(?:\\w+:)?${tag}(\\s[^>]*?)?(?:/>|>([\\s\\S]*?)</(?:\\w+:)?${tag}>)`, 'g'))].map((m) => ({ at: (name: string) => { const a = new RegExp(`\\s(?:\\w+:)?${name}="([^"]*)"`).exec(m[1] ?? ''); return a ? plain(a[1]) : null; }, inside: m[2] ?? '' }));
const words = (xml: string) => each(xml.replace(/<(?:\w+:)?rPh[\s>][\s\S]*?<\/(?:\w+:)?rPh>/g, ''), 't').map((t) => plain(t.inside)).join('');

/** A day as Excel counts it, from the last days of 1899 on. Days before March 1900 are one off, as Excel has a 29 February 1900. */
function day(serial: number, from1904: boolean): string {
  const at = new Date(Date.UTC(1899, 11, 30) + Math.round((serial + (from1904 ? 1462 : 0)) * 86400) * 1000).toISOString();
  return serial < 1 ? at.slice(11, 19) : serial % 1 ? at.slice(0, 19).replace('T', ' ') : at.slice(0, 10);
}

async function workbook(file: string, bytes: Uint8Array): Promise<{ name: string; text: string }[]> {
  const read = unzip(bytes);
  const book = await read('xl/workbook.xml');
  if (!book) throw new Error(`${file} is no Excel workbook.`);
  const links = new Map(each((await read('xl/_rels/workbook.xml.rels')) ?? '', 'Relationship').map((r) => [r.at('Id'), r.at('Target') ?? '']));
  const shared = each((await read('xl/sharedStrings.xml')) ?? '', 'si').map((s) => words(s.inside));
  const styles = (await read('xl/styles.xml')) ?? '';
  const own = new Map(each(styles, 'numFmt').map((f) => [f.at('numFmtId'), f.at('formatCode') ?? '']));
  // Which looks of a cell show a number as a date or a time.
  const dated = each(each(styles, 'cellXfs')[0]?.inside ?? '', 'xf').map((x) => {
    const id = Number(x.at('numFmtId'));
    const code = own.get(String(id));
    return code === undefined ? (id >= 14 && id <= 22) || (id >= 27 && id <= 36) || (id >= 45 && id <= 47) || (id >= 50 && id <= 58) : /[ymdhs]/i.test(code.replace(/"[^"]*"|\\.|\[(?!h+\]|m+\]|s+\])[^\]]*\]/gi, ''));
  });
  const from1904 = /date1904="(1|true)"/.test(book);
  const out: { name: string; text: string }[] = [];
  const sheets = each(book, 'sheet');
  for (const sheet of sheets) {
    const target = links.get(sheet.at('id')) ?? '';
    const xml = await read(target.startsWith('/') ? target.slice(1) : 'xl/' + target);
    if (!xml) continue;
    const rows = each(xml, 'row').map((r) => {
      const cells: string[] = [];
      for (const c of each(r.inside, 'c')) {
        const column = [...(c.at('r') ?? '').replace(/\d/g, '')].reduce((n, l) => n * 26 + l.charCodeAt(0) - 64, 0) - 1;
        const kind = c.at('t') ?? 'n', v = plain(each(c.inside, 'v')[0]?.inside ?? '');
        cells[column < 0 ? cells.length : column] = kind === 's' ? shared[+v] ?? '' : kind === 'inlineStr' ? words(c.inside) : kind === 'b' ? (v === '1' ? 'true' : 'false') : kind !== 'n' || v === '' ? v
          : dated[Number(c.at('s') ?? 0)] ? day(+v, from1904) : String(Number(Number(v).toPrecision(15)));
      }
      return Array.from(cells, (c) => c ?? '');
    });
    // A title often stands above the table. The heads are the first row with two cells that hold something.
    const head = rows.findIndex((r) => r.filter((c) => c.trim()).length > 1);
    if (head < 0) continue;
    const width = rows[head].length;
    const text = rows.slice(head).filter((r) => r.some((c) => c.trim())).map((r) => Array.from({ length: Math.max(width, r.length) }, (_, i) => r[i] ?? '').map((c) => (/[",;\t\r\n]/.test(c) ? `"${c.replace(/"/g, '""')}"` : c)).join(',')).join('\n') + '\n';
    out.push({ name: `${file.replace(/\.\w+$/, '')}${sheets.length > 1 ? `-${sheet.at('name')}` : ''}.csv`.replace(/[\\/]/g, '-'), text });
  }
  return out;
}

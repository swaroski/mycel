/** Words and numbers for solves. Kept apart from the screens, so a check can load it. */
import type { Tone } from '../components/ui';

/** `order_up_to` and `document-audit` as words. */
export const title = (name: string) => name.replace(/[-_]+/g, ' ').replace(/^./, (c) => c.toUpperCase());

/** What a status means to the person who asked. */
export const VERDICTS: Record<string, { short: string; long: string }> = {
  running: { short: 'Running', long: 'Working' },
  solved: { short: 'Solved and checked', long: 'Solved, and checked' },
  unverified: { short: 'Did not pass', long: 'A draft that did not pass its checks' },
  infeasible: { short: 'Impossible', long: 'No answer keeps every limit' },
  needs_input: { short: 'Needs more', long: 'It needs something from you first' },
  too_large: { short: 'Too large', long: 'Too large to finish here' },
  exists: { short: 'Exists', long: 'There is a solver for that' },
  proven: { short: 'Passed its tests', long: 'A new solver that passed its tests' },
  unproven: { short: 'Failed tests', long: 'A draft that failed some of its tests' },
  failed: { short: 'Failed', long: 'It failed' },
  cancelled: { short: 'Cancelled', long: 'Cancelled' },
};

export const verdictTone = (status: string): Tone => (({ running: 'active', solved: 'done', proven: 'done', exists: 'done', unproven: 'waiting', unverified: 'waiting', infeasible: 'waiting', needs_input: 'waiting', cancelled: 'idle' }) as Record<string, Tone>)[status] ?? 'failed';

const SHARE = /(^|_)(level|coverage|value_matched|matched_value|share|gap|service|normally|served|pattern_error|chance_of_deadline|chance_of_budget|share_near)$/;

/** A metric as a person reads it. Shares are kept as fractions in results. */
export function metricText(name: string, value: unknown): string {
  if (value === null || value === undefined || value === '') return '–';
  if (typeof value === 'boolean') return value ? 'yes' : 'no';
  if (typeof value !== 'number') return String(value);
  if (SHARE.test(name) && Math.abs(value) <= 1) return (value * 100).toFixed(value === 1 || value === 0 ? 0 : 1) + '%';
  if (value && Math.abs(value) < 0.01) return value.toLocaleString('en-US', { maximumSignificantDigits: 2 });
  return value.toLocaleString('en-US', { maximumFractionDigits: Math.abs(value) >= 1000 ? 0 : 2 });
}

/** Rows as CSV, for a download. Text that a spreadsheet would run as a formula is defused. */
export function csv(rows: Record<string, unknown>[]): string {
  const heads = [...new Set(rows.flatMap((r) => Object.keys(r)))];
  const cell = (v: unknown) => {
    let text = v === null || v === undefined ? '' : typeof v === 'object' ? JSON.stringify(v) : String(v);
    if (typeof v === 'string' && /^[=+\-@\t\r]/.test(text) && Number.isNaN(Number(text))) text = "'" + text;
    return /[",\n\r]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
  };
  return [heads.map(cell).join(','), ...rows.map((r) => heads.map((h) => cell(r[h])).join(','))].join('\n') + '\n';
}

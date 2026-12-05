import { getLang, t } from './i18n'
import { type AddedField, type AddedPart, PART_TYPES, type Row, type Status } from './types'

/** Which rows the list shows: what the pipeline wasn't sure of, what it was sure of, what a person decided. */
export type Filter = 'check' | 'ok' | 'done' | 'rejected' | 'all'

export interface Reason {
  level: 'warn' | 'info' | 'fehler'
  text: string
}

/** The pipeline was not sure of this row: its validator could not confirm it from the sheet. */
export function unsure(row: Row): boolean {
  return row.Check === 'review'
}

/** Still to be looked at by a person, and the pipeline was not sure of it. */
export function toCheck(row: Row): boolean {
  return row.state.status === 'open' && unsure(row)
}

/** Still undecided, but the pipeline confirmed it from the sheet: a person only has to agree. */
export function looksRight(row: Row): boolean {
  return row.state.status === 'open' && !unsure(row)
}

/** A number where the reading may hold a placeholder string instead. */
export function numeric(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

// The validator's notes, said plainly (the English key is translated in i18n). Anything not listed is shown as written.
const PLAIN: [RegExp, string | null][] = [
  [/^the reader's own confidence is low$/i, 'The reading was unsure about this row.'],
  [/^the reader's own confidence is medium$/i, 'The reading was only fairly sure about this row.'],
  [/^a second independent reading did not (list this part|find this length)$/i, 'A second reading did not find this.'],
  [/^only the second reading (found|listed)/i, 'Only one of two readings found this.'],
  [/^no drawn lines to check against$/i, 'There is no drawn line to measure it against.'],
  [/^no drawn line measures this length in a main view$/i, 'No drawn line has this length in a main view.'],
  [/^a line measures this length, but no second line/i, 'Only one drawn line has this length, so it may not be a profile.'],
  [/^one edge measures it, and the other is partly hidden or split/i, 'One edge of the piece has this length; the other is hidden or split.'],
  [/^uses values not printed as a dimension: \[(.*)\]$/i, 'The length uses {v}, which is not printed as a dimension.'],
  [/^size (.*) is neither printed nor measured on this sheet$/i, 'The size {v} is not printed or drawn on this sheet.'],
  [/^measured from the drawing, not printed$/i, 'The length is measured on the drawing, not printed. Check it before ordering.'],
  [/^the reader says these aren't printed for this piece/i, null], // said by the line above
  [/^total length worked out, not printed$/i, 'The total length is worked out from the listed profiles, not printed. Check it before ordering.'],
  [/^the reader gave a total length, but it doesn't add up/i, 'The reading gave a total length that does not add up from the listed profiles, so it is not shown.'],
  [/^quantity worked out, not printed:?/i, 'The quantity is counted from the drawing, not printed.'],
  [/^quantity (\d+) was called printed, but the sheet doesn't show it/i, 'The quantity {v} is not printed on the sheet.'],
  [/^no length proposed$/i, 'No length was found.'],
  [/^part type not recognised$/i, 'Part type not recognised.'],
  [/^quantity not printed$/i, 'Quantity not printed.'],
  [/^printed in a note with no leader/i, 'Printed in a note with no leader, so it is not tied to a place on the drawing.'],
  [/^length or size not linked$/i, 'No length was found.'],
  [/^both edges of the profile measure it$/i, null], // a reason it was confirmed, not to check
  [/3D(-STEP)?-?Modell|3D model/i, null], // said once for the whole drawing, at the top
]

export function plainNote(part: string): string | null {
  const raw = part.trim().replace(/\.$/, '')
  if (!raw) return null
  for (const [re, key] of PLAIN) {
    const m = raw.match(re)
    if (m) return key === null ? null : t(key, { v: m[1] ?? '' })
  }
  return raw.charAt(0).toUpperCase() + raw.slice(1) + '.'
}

/** Why a row may need a person, in plain words, worst first. Built only from what the reading and validator say. */
export function reasons(row: Row): Reason[] {
  const out: Reason[] = []
  if (unsure(row)) {
    const whole = wholeMeasured(row)
    const parts = String(row['Check note'] || '').split(';').filter((p) => !(whole && /^\s*uses values not printed/i.test(p))).map(plainNote).filter((x): x is string => !!x)
    for (const text of [...new Set(parts)].slice(0, 3)) out.push({ level: 'warn', text })
    if (!out.length) out.push({ level: 'warn', text: t('The pipeline could not confirm this row from the sheet.') })
  }
  const basis = (row['Length basis'] || '').toLowerCase()
  if (row.Type === 'profile') {
    if (basis === 'not found' && !out.some((r) => r.text === t('No length was found.')))
      out.push({ level: 'fehler', text: t('No length was found on the sheet.') })
    else if (basis.includes('lines') && !measured(row) && !out.some((r) => r.text.toLowerCase().includes('line') || r.text.includes('Linie')))
      out.push({ level: 'warn', text: t('Part of the length is measured from the drawing, not printed.') })
  }
  if ((row['Qty check'] || '').toLowerCase().includes('not found')) out.push({ level: 'fehler', text: t('The quantity is not printed where the reading said.') })
  return dedupe(out)
}

function dedupe(reasons: Reason[]): Reason[] {
  const seen = new Set<string>()
  return reasons.filter((r) => !seen.has(r.text) && seen.add(r.text))
}

/** Higher needs a person sooner. Undecided rows always come before decided ones. */
export function attention(row: Row): number {
  if (row.state.status !== 'open') return -1
  let score = unsure(row) ? 50 : 10
  for (const r of reasons(row)) score += r.level === 'fehler' ? 15 : r.level === 'warn' ? 8 : 2
  return score
}

export function filterRows(rows: Row[], filter: Filter, query: string): Row[] {
  const q = query.trim().toLowerCase()
  let out = rows.filter((r) => {
    if (filter === 'check' && !toCheck(r)) return false
    if (filter === 'ok' && !looksRight(r)) return false
    if (filter === 'done' && !(r.state.status === 'confirmed' || r.state.status === 'corrected')) return false
    if (filter === 'rejected' && r.state.status !== 'rejected') return false
    if (!q) return true
    const hay = [r.Pos, r.state.values['Part name'], r.state.values['Part number'], r.state.values['Length mm'], r.Type, r.state.values.Dimensions]
      .join(' ')
      .toLowerCase()
    return hay.includes(q)
  })
  if (filter === 'check') out = [...out].sort((a, b) => attention(b) - attention(a) || a.Pos - b.Pos)
  return out
}

export function counts(rows: Row[]): Record<Filter, number> {
  return {
    check: rows.filter(toCheck).length,
    ok: rows.filter(looksRight).length,
    done: rows.filter((r) => r.state.status === 'confirmed' || r.state.status === 'corrected').length,
    rejected: rows.filter((r) => r.state.status === 'rejected').length,
    all: rows.length,
  }
}

const STATUS_KEYS: Record<Status, string> = {
  open: 'Not checked',
  confirmed: 'Confirmed',
  corrected: 'Corrected',
  rejected: 'Rejected',
}

export function statusText(s: Status): string {
  return t(STATUS_KEYS[s])
}

export function fmt(value: unknown): string {
  if (value === null || value === undefined || value === '') return '–'
  if (typeof value === 'number') return Number.isInteger(value) ? String(value) : value.toFixed(1)
  return String(value)
}

/** A length or count for display: placeholders like "NOT PROVIDED IN DRAWING" show as –. */
export function fmtNum(value: unknown): string {
  const n = numeric(value)
  return n === null ? '–' : fmt(n)
}

export function when(iso: string): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  // Day before month and a 24-hour clock in both languages, as on the drawings: "10 Nov, 00:51" / "10. Nov., 00:51".
  return d.toLocaleString(getLang() === 'de' ? 'de-DE' : 'en-GB', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' })
}

/** The next undecided row after `pos`: the unsure ones first, then the rest. */
export function nextOpen(rows: Row[], currentPos: number | null): Row | null {
  const open = [...filterRows(rows, 'check', ''), ...filterRows(rows, 'ok', '')]
  if (!open.length) return null
  const i = open.findIndex((r) => r.Pos === currentPos)
  return open[(i + 1) % open.length] ?? open[0]
}

/** Parse a number typed by a person ("1 306", "12,5"). Null for empty; NaN for nonsense. */
export function parseNumber(text: string): number | null {
  const v = text.replace(/\s/g, '').replace(',', '.')
  if (!v) return null
  return /^\d+(\.\d+)?$/.test(v) ? Number(v) : NaN
}

/** What is wrong with a part a person is adding, per field, as the sentence to show. Empty when it can be saved. */
export function partErrors(values: Record<AddedField, string>): Partial<Record<AddedField, string>> {
  const errors: Partial<Record<AddedField, string>> = {}
  if (!values['Part name'].trim()) errors['Part name'] = 'Give the part a name'
  if (!PART_TYPES.includes(values.Type)) errors.Type = 'Choose what kind of part it is'
  const length = parseNumber(values['Length mm'])
  if (length !== null && Number.isNaN(length)) errors['Length mm'] = 'Enter a number'
  const qty = parseNumber(values.Qty)
  if (qty !== null && (Number.isNaN(qty) || !Number.isInteger(qty))) errors.Qty = 'Enter a whole number'
  return errors
}

/** An added part in the shape of a row, so the cut list can draw it with the reading's profiles. A person entered
 *  it, so nothing about it is "as read": it counts as checked, and its Check says where it came from. */
export function asRow(part: AddedPart, drawing: string): Row {
  const values = {
    'Part name': part.values['Part name'],
    'Part number': part.values['Part number'],
    Dimensions: part.values.Dimensions,
    'Length mm': part.values['Length mm'],
    Qty: part.values.Qty,
  }
  return {
    Drawing: drawing,
    Pos: part.item,
    'Part name': String(values['Part name'] ?? ''),
    'Part number': values['Part number'] as string | null,
    Type: String(part.values.Type ?? ''),
    Dimensions: values.Dimensions as string | null,
    'Length mm': values['Length mm'],
    Qty: values.Qty,
    Check: 'added',
    state: { status: 'confirmed', values, changed: {}, note: '', by: part.by, at: part.at, history: [] },
  }
}

export function union(boxes: number[][]): [number, number, number, number] | null {
  if (!boxes.length) return null
  return [
    Math.min(...boxes.map((b) => b[0])),
    Math.min(...boxes.map((b) => b[1])),
    Math.max(...boxes.map((b) => b[2])),
    Math.max(...boxes.map((b) => b[3])),
  ]
}

/** View ids (V1, V12) in a text, replaced by the view's name on the sheet. */
export function withViewNames(text: string, views: Record<string, string> | undefined): string {
  if (!views) return text
  // "top view V4" reads as "top view (the view at the bottom left)", not as two views run together.
  return text.replace(/((?:views?|isometric|section|detail|elevation|Ansicht|Schnitt)\s+)?\bV\d+\b/gi, (found: string, lead?: string) => {
    const name = views[found.slice(lead?.length ?? 0)]
    return name ? (lead ? `${lead}(${name})` : name) : found
  })
}

/** The rules' count of a piece drawn but not printed: the most copies seen in any one view, a lower bound.
 *  Kept out of the quantity until a person takes it. */
export function drawnCount(row: Row): number | null {
  if (numeric(row.state.values.Qty) !== null) return null
  const n = numeric(typeof row['At least'] === 'string' ? Number(row['At least']) : row['At least'])
  return n !== null && n >= 1 && Number.isInteger(n) ? n : null
}

/** How the quantity was found, said plainly. */
export function qtyBasis(row: Row, views?: Record<string, string>): string {
  const basis = String(row['Qty basis'] || '').trim()
  const check = String(row['Qty check'] || '').toLowerCase()
  if (check.startsWith('printed')) return t('printed on the drawing')
  if (/^called printed/i.test(basis) || basis === 'printed') return t('printed on the drawing')
  if (/^not printed/i.test(basis)) return t('not printed; counted from the drawing')
  if (!basis) return check.includes('worked out') ? t('counted from the drawing') : ''
  return t('counted: {how}', { how: withViewNames(basis, views).replace(/^Page 1[,:]\s*/i, '') })
}

/** Nothing printed stands behind this length, or behind one term of it: it was read from the drawn lines at the
 *  view's scale. Shown with ≈ until a person changes it. */
export function measured(row: Row): boolean {
  if (row.state.changed['Length mm'] || numeric(row.state.values['Length mm']) === null) return false
  return /measured from the drawing, not printed/i.test(String(row['Check note'] || ''))
}

/** A cover strip or seal, cut to length along the profiles: its Length mm is a total over the listed profiles. */
export function total(row: Row): boolean {
  return row['Length kind'] === 'total'
}

/** The total is still the one the reading worked out: nobody printed it, and no person has changed it. */
export function totalWorked(row: Row): boolean {
  return total(row) && !row.state.changed['Length mm'] && numeric(row.state.values['Length mm']) !== null
}

/** The row has a length to show: a profile piece, or a part with a worked-out total. */
export function hasLength(row: Row): boolean {
  return row.Type === 'profile' || total(row)
}

/** The whole length is one measurement, with no printed number in it. */
export function wholeMeasured(row: Row): boolean {
  return measured(row) && /^\s*\d+(?:[.,]\d+)?\s*$/.test(String(row.Working || row['Length mm'] || ''))
}

/** A length for display: ≈ before one that was measured, not printed. */
export function fmtLength(row: Row): string {
  const text = fmtNum(row.state.values['Length mm'])
  return measured(row) || totalWorked(row) ? `≈ ${text}` : text
}

/** How the length was found, said plainly. */
export function lengthBasis(row: Row): string {
  const b = String(row['Length basis'] || '').toLowerCase()
  if (total(row)) return t('total, worked out from the listed profiles')
  if (wholeMeasured(row)) return t('measured on the drawing, not printed')
  if (b.startsWith('printed in the part name')) return t('printed in the part name')
  if (b === 'printed') return t('printed on the drawing')
  if (b.startsWith('derived')) return t('worked out from the printed dimensions')
  if (b.includes('lines') || b.includes('measured')) return t('partly measured from the drawing')
  if (b.startsWith('matched')) return t('matched to a printed value')
  if (b === 'not found') return t('not found on the sheet')
  return b
}

/** The working as a person writes it: "1080 - 60 - 60" becomes "1080 − 60 − 60". */
export function working(row: Row): string {
  const w = String(row.Working || '').trim()
  if (!w || w === String(row['Length mm']) || /[a-z]{4,}/i.test(w)) return ''
  return w.replace(/\s*-\s*/g, ' − ').replace(/\s*\+\s*/g, ' + ').replace(/\s*[x*]\s*/gi, ' × ')
}

/** The working split into pieces: ["2590", "−", "60", "−", "60"]. Empty when there is no sum. */
export function workingParts(row: Row): string[] {
  const w = working(row)
  return w ? w.split(' ').filter(Boolean) : []
}

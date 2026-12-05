import { describe, expect, it } from 'vitest'
import { asRow, attention, counts, filterRows, fmtLength, hasLength, lengthBasis, nextOpen, parseNumber, partErrors, plainNote, qtyBasis, reasons, total, totalWorked, withViewNames, working } from './logic'
import type { Row, Status } from './types'

function row(pos: number, check: string, status: Status = 'open', extra: Partial<Row> = {}): Row {
  return {
    Drawing: 'D',
    Pos: pos,
    'Part name': `Part ${pos}`,
    Type: 'profile',
    'Length mm': 100 * pos,
    Qty: 1,
    Check: check,
    ...extra,
    state: {
      status,
      values: { 'Part name': `Part ${pos}`, 'Part number': '', Dimensions: '', 'Length mm': 100 * pos, Qty: 1 },
      changed: {},
      note: '',
      by: '',
      at: '',
      history: [],
    },
  } as Row
}

describe('review order', () => {
  it('lists only rows the pipeline was unsure of to check; confirmed ones wait apart', () => {
    const rows = [row(1, 'confirmed'), row(2, 'review'), row(3, 'review', 'confirmed'), row(4, 'confirmed', 'open', { 'Length basis': 'uses values read from the lines' }), row(5, 'review', 'rejected')]
    expect(filterRows(rows, 'check', '').map((r) => r.Pos)).toEqual([2])
    expect(filterRows(rows, 'ok', '').map((r) => r.Pos)).toEqual([1, 4])
    expect(attention(rows[2])).toBe(-1)
    expect(counts(rows)).toEqual({ check: 1, ok: 2, done: 1, rejected: 1, all: 5 })
  })

  it('moves to the next open row and wraps around', () => {
    const rows = [row(1, 'review'), row(2, 'review'), row(3, 'confirmed', 'confirmed')]
    expect(nextOpen(rows, 1)?.Pos).toBe(2)
    expect(nextOpen(rows, 2)?.Pos).toBe(1)
    expect(nextOpen([row(1, 'confirmed'), row(2, 'review')], 2)?.Pos).toBe(1) // unsure first, then the rest
    expect(nextOpen([row(1, 'review', 'confirmed')], 1)).toBeNull()
  })

  it('searches name, length and pos', () => {
    const rows = [row(1, 'review'), row(2, 'review')]
    expect(filterRows(rows, 'all', '200').map((r) => r.Pos)).toEqual([2])
  })
})

describe('plain reasons', () => {
  it('says why a row needs checking in plain words, and leaves the 3D model to the drawing', () => {
    const r = row(1, 'review', 'open', { 'Check note': "the reader's own confidence is low; uses values not printed as a dimension: [40.0]; the sheet says 'nach 3D-STEP-Modell', so check", 'Length basis': 'uses values read from the lines', '3D model': 'cross-check with the 3D model' })
    const text = reasons(r).map((x) => x.text)
    expect(text).toContain('The reading was unsure about this row.')
    expect(text).toContain('The length uses 40.0, which is not printed as a dimension.')
    expect(text.join(' ')).not.toContain('3D')
    expect(reasons(row(2, 'confirmed'))).toEqual([])
  })
  it('keeps notes it has no plain words for, as written', () => {
    expect(plainNote('the sheet also prints 1984, 8 mm from this length')).toBe('The sheet also prints 1984, 8 mm from this length.')
    expect(plainNote('both edges of the profile measure it')).toBeNull()
  })
  it('names views instead of ids, and writes the working as a sum', () => {
    expect(withViewNames('Page 1, V3 and V12.', { V3: 'the view at the top left' })).toBe('Page 1, the view at the top left and V12.')
    expect(withViewNames('in top view V4 and V3', { V3: 'the view at the top left', V4: 'the view at the bottom left' }))
      .toBe('in top view (the view at the bottom left) and the view at the top left')
    expect(withViewNames('view V9', {})).toBe('view V9')
    expect(qtyBasis(row(1, 'confirmed', 'open', { 'Qty basis': 'Page 1, V3.' }), { V3: 'the section at the right' })).toBe('counted: the section at the right.')
    expect(working(row(10, 'confirmed', 'open', { Working: '1080-30-30' }))).toBe('1080 − 30 − 30')
    expect(working(row(10, 'confirmed', 'open', { Working: 'Strebenprofil_60x60x1000' }))).toBe('')
  })
})

describe('typed numbers', () => {
  it('accepts comma decimals and spaces, refuses words', () => {
    expect(parseNumber('1 306')).toBe(1306)
    expect(parseNumber('12,5')).toBe(12.5)
    expect(parseNumber('')).toBeNull()
    expect(Number.isNaN(parseNumber('abc') as number)).toBe(true)
  })
})

describe('cut list', () => {
  it('groups profiles by size and fills 6 m stock bars, longest first', async () => {
    const { cutGroups, stockBars } = await import('./components/CutList')
    const p = (pos: number, len: number, qty: number, dim: string, status: Status = 'open') => {
      const r = row(pos, 'confirmed', status, { Type: 'profile' })
      r.state.values = { ...r.state.values, 'Length mm': len, Qty: qty, Dimensions: dim }
      return r
    }
    const groups = cutGroups([p(1, 2353, 1, '80x80'), p(2, 300, 2, '80x80'), p(3, 90, 2, '40x40'), p(4, 999, 1, '80x80', 'rejected')])
    expect(groups.map((g) => g.size)).toEqual(['80x80', '40x40'])
    expect(groups[0].total).toBe(2953) // the rejected row is left out
    expect(stockBars(groups[0].pieces)).toEqual([[2353, 300, 300]])
    expect(stockBars([{ row: groups[0].pieces[0].row, length: 4000, qty: 2 }])).toEqual([[4000], [4000]])
  })
})

describe('quantity step', () => {
  it('never counts the views of one piece as pieces', async () => {
    const { buildSteps } = await import('./components/HowFound')
    const r = row(1, 'confirmed', 'open', { Type: 'profile', 'Qty basis': 'printed' })
    r.state.values = { ...r.state.values, 'Length mm': 299, Qty: 1 }
    const three: [number, number, number, number][] = [[0, 0, 1, 1], [5, 5, 6, 6], [9, 9, 10, 10]]
    const qty = buildSteps(r, undefined, three).find((s) => s.id === 'qty')!
    // Every part gets balloons where it is drawn, but the 3 views of the one piece are places, not the count.
    expect(qty.where).toBe('sheet')
    expect(qty.count).toHaveLength(3)
    expect(qty.numbered).toBe(false)
    expect(qty.text).toMatch(/not the count/)
    expect(buildSteps(r, undefined, []).find((s) => s.id === 'qty')!.where).toBe('cut') // no place found: no balloon
    r.state.values.Qty = 3
    const counted = buildSteps(r, undefined, three).find((s) => s.id === 'qty')!
    expect(counted.numbered).toBe(true) // three places for three pieces are counted 1, 2, 3
  })
})

describe('drawn count', () => {
  it('offers the rules count only when no quantity is printed, never as the quantity itself', async () => {
    const { drawnCount } = await import('./logic')
    const r = row(6, 'review', 'open', { Type: 'profile', 'At least': 2 })
    r.state.values = { ...r.state.values, Qty: null }
    expect(drawnCount(r)).toBe(2)
    r.state.values.Qty = 2
    expect(drawnCount(r)).toBeNull() // a printed or entered quantity wins
    expect(drawnCount(row(7, 'review', 'open', { 'At least': '' }))).toBeNull()
  })
})

describe('measured length', () => {
  it('shows a length measured on the drawing with ≈ and one plain reason, until a person changes it', async () => {
    const { fmtLength, lengthBasis, measured } = await import('./logic')
    const note = "measured from the drawing, not printed; uses values not printed as a dimension: [1788.0]; the reader says these aren't printed for this piece: 1788"
    const r = row(8, 'review', 'open', { Working: '1788', 'Length basis': 'uses values read from the lines', 'Check note': note })
    r.state.values['Length mm'] = 1788
    expect(measured(r)).toBe(true)
    expect(fmtLength(r)).toBe('≈ 1788')
    expect(lengthBasis(r)).toBe('measured on the drawing, not printed')
    expect(reasons(r).map((x) => x.text)).toEqual(['The length is measured on the drawing, not printed. Check it before ordering.'])
    r.state.changed = { 'Length mm': { read: 1788 } } as any
    r.state.values['Length mm'] = 1790
    expect(fmtLength(r)).toBe('1790') // a person's value is not a measurement
    expect(fmtLength(row(9, 'confirmed'))).toBe('900')
  })
})

describe('a cover strip with a worked-out total', () => {
  const strip = (changed = false) => {
    const r = row(8, 'review', 'open', { Type: 'cover_profile', 'Length mm': 12158, Working: '6 * 1788 + 2 * 715', 'Length kind': 'total', 'Length basis': 'total length worked out, not printed', 'Check note': 'total length worked out, not printed', Qty: '' })
    r.state.values['Length mm'] = changed ? 14338 : 12158
    r.state.values.Qty = null
    if (changed) r.state.changed['Length mm'] = { read: 12158, now: 14338 }
    return r
  }
  it('shows the total with ≈ and says plainly that it is worked out', () => {
    const r = strip()
    expect(total(r) && totalWorked(r) && hasLength(r)).toBe(true)
    expect(fmtLength(r)).toMatch(/^≈ 12.?158$/)
    expect(working(r)).toBe('6 × 1788 + 2 × 715')
    expect(lengthBasis(r)).toBe('total, worked out from the listed profiles')
    expect(reasons(r).map((x) => x.text)).toEqual(['The total length is worked out from the listed profiles, not printed. Check it before ordering.'])
  })
  it('drops the ≈ once a person has changed it, and leaves other parts without a length', () => {
    expect(fmtLength(strip(true))).toMatch(/^14.?338$/)
    expect(totalWorked(strip(true))).toBe(false)
    expect(hasLength(row(9, 'confirmed', 'open', { Type: 'foot' }))).toBe(false)
  })
})

describe('a part added by hand', () => {
  const blank = { 'Part name': '', 'Part number': '', Type: '', Dimensions: '', 'Length mm': '', Qty: '' }

  it('needs a name and a kind, and numbers where numbers go', () => {
    expect(partErrors(blank)).toEqual({ 'Part name': 'Give the part a name', Type: 'Choose what kind of part it is' })
    expect(partErrors({ ...blank, 'Part name': 'Stellfuss', Type: 'foot' })).toEqual({}) // length and quantity may stay empty
    expect(partErrors({ ...blank, 'Part name': 'Profil', Type: 'profile', 'Length mm': '1 250,5', Qty: '2' })).toEqual({})
    expect(partErrors({ ...blank, 'Part name': 'Profil', Type: 'profile', 'Length mm': 'long', Qty: '2.5' })).toEqual({
      'Length mm': 'Enter a number',
      Qty: 'Enter a whole number',
    })
    expect(partErrors({ ...blank, 'Part name': 'x', Type: 'something else' }).Type).toBeTruthy()
  })

  it('joins the cut list as a row of its own kind, never as a read row', async () => {
    const part = {
      id: 'ab12', item: 9, place: null, at: '2026-11-10T10:00:00', by: 'Anna',
      values: { 'Part name': 'Profil 8 40x40', 'Part number': '', Type: 'profile', Dimensions: '40x40', 'Length mm': 1250.5, Qty: 2 },
    }
    const r = asRow(part, 'frame')
    expect(r.Pos).toBe(9)
    expect(r.Check).toBe('added')
    expect(r.state.status).toBe('confirmed')
    expect(r.state.changed).toEqual({})
    const { cutGroups } = await import('./components/CutList')
    const groups = cutGroups([r])
    expect(groups.map((g) => [g.size, g.total])).toEqual([['40x40', 2501]])
    expect(counts([r]).check).toBe(0) // nothing left to check on it
  })
})

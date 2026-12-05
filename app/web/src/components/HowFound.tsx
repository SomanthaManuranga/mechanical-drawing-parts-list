import { useEffect, useMemo, useState } from 'react'
import { Check, Play, ZoomIn } from 'lucide-react'
import { api } from '../api'
import { t, useLang } from '../i18n'
import type { Mark, Row, RowGeometry } from '../types'
import { drawnCount, fmtLength, fmtNum, lengthBasis, numeric, qtyBasis, total, working, workingParts } from '../logic'

type Box = [number, number, number, number]

interface Step {
  id: 'piece' | 'dims' | 'length' | 'label' | 'leader' | 'qty'
  title: string
  text: string
  terms?: string[] // the working, revealed piece by piece with its dimensions ("2590", "−", "60", …)
  where: 'cut' | 'sheet'
  marks: number[] // indices into geo.marks first shown in this step, in the order they appear
  count?: Box[] // places on the sheet shown one by one in this step
  numbered?: boolean // the places are the counted pieces; otherwise only where it is drawn
}

interface Props {
  row: Row
  geo: RowGeometry | undefined
  geoStatus: string
  pieces: Box[] // where this row's piece or label sits on the whole sheet
  views?: Record<string, string>
  page: { width: number; height: number } | undefined
  reviewId: string
  index: number
  autoplay?: boolean
  onZoom?: () => void
  width?: number
}

// A calm pace: each step holds long enough to read, each mark or count gets its own beat.
const STEP_MS = 2600
const ITEM_MS = 620
const TAIL_MS = 1300

/** The steps that show how the pipeline got this row's length and quantity, from the marks the snips use. */
export function buildSteps(row: Row, geo: RowGeometry | undefined, pieces: Box[], views?: Record<string, string>): Step[] {
  const steps: Step[] = []
  const marks = geo?.marks ?? []
  const v = row.state.values
  const idx = (kinds: Mark['kind'][]) => marks.map((m, i) => (kinds.includes(m.kind) ? i : -1)).filter((i) => i >= 0)
  const len = numeric(v['Length mm'])

  if (row.Type === 'profile') {
    const piece = idx(['piece'])
    if (piece.length) steps.push({ id: 'piece', title: t('The piece'), text: t('This is the drawn profile, {len} mm long.', { len: fmtNum(len) }), where: 'cut', marks: piece })
    const terms = workingParts(row)
    let dims = idx(['dimension'])
    if (dims.length) {
      if (terms.length) {
        // Reveal each printed dimension with its place in the sum: the mark for "2590" appears as "2590" does.
        const free = [...dims]
        const ordered: number[] = []
        for (const term of terms) {
          const at = free.findIndex((i) => marks[i].label === term)
          if (at >= 0) ordered.push(...free.splice(at, 1))
        }
        dims = [...ordered, ...free]
        steps.push({ id: 'dims', title: t('Printed dimensions'), text: t('The length is put together from the printed dimensions:'), terms, where: 'cut', marks: dims })
      } else {
        const values = [...new Set(dims.map((i) => marks[i].label).filter(Boolean))]
        steps.push({
          id: 'dims',
          title: dims.length > 1 ? t('Printed dimensions') : t('Printed dimension'),
          text: values.length ? t('Printed on the drawing: {v} mm', { v: values.join(', ') }) : '',
          where: 'cut',
          marks: dims,
        })
      }
    }
    const sum = working(row)
    steps.push({
      id: 'length',
      title: t('Length'),
      text: len === null ? t('No length was found on the drawing.') : sum ? `${sum} = ${fmtNum(len)} mm · ${lengthBasis(row)}` : `${fmtLength(row)} mm · ${lengthBasis(row) || t('as read')}`,
      where: 'cut',
      marks: [],
    })
  } else {
    const labels = idx(['label'])
    const leaders = idx(['leader'])
    const names = (geo?.plain ?? geo?.caption ?? []).map((c) => c.match(/'([^']+)'/)?.[1]).filter(Boolean) as string[]
    if (labels.length) steps.push({ id: 'label', title: t('Named on the drawing'), text: names.length ? names.slice(0, 2).join(' · ') : t('The label that names this part.'), where: 'cut', marks: labels })
    if (leaders.length) steps.push({ id: 'leader', title: t('Where it points'), text: t('The label points to the part here.'), where: 'cut', marks: leaders })
    if (total(row) && len !== null) {
      // A cover strip: the sum over the listed profiles it runs along, built up term by term like a profile's.
      const sum = working(row)
      steps.push({ id: 'length', title: t('Total length'), text: `${sum ? `${sum} = ` : ''}${fmtLength(row)} mm · ${lengthBasis(row)}`, where: 'cut', marks: [] })
    }
  }

  // Quantity. The places on the sheet are where a piece of this length is drawn, and one piece is often drawn in
  // several views (front, side, section), so the number of places is not the quantity. They are shown, and
  // counted, only when they match the quantity; otherwise the quantity is said as found, with nothing counted.
  const qty = numeric(v.Qty)
  const numbered = qty !== null && qty >= 1 && pieces.length === qty
  const drawn = drawnCount(row)
  const text = qty !== null ? qtyBasis(row, views)
    : drawn !== null ? t('Not printed. Counted on the drawing: at least {n}.', { n: drawn })
    : total(row) ? t('Cut to length, so there is no count. Order the total length.')
    : t('Not found on the drawing: enter it with Correct.')
  // Every part with a place on the sheet gets balloons there: filled and numbered 1, 2, 3 when the places are the
  // count; outlined, with the item number, when they only show where the part is drawn or named.
  const where = pieces.length > 0
  const places = !where || numbered ? ''
    : pieces.length === 1 ? t('The balloon shows where it is on the sheet.')
    : t('The balloons show the {n} places where it is drawn. The places are not the count.', { n: pieces.length })
  steps.push({ id: 'qty', title: t('Quantity'), text: [text, places].filter(Boolean).join(' '), where: where ? 'sheet' : 'cut', marks: [], count: where ? pieces : undefined, numbered })
  return steps
}

/**
 * A short animation of how this row was found: the piece is drawn in, the printed dimensions appear one by one
 * while the sum builds up, then the result, then the quantity is counted on the sheet. Numbered steps show where
 * it is; it plays once, stays on the last picture, and can be replayed or stepped through by hand.
 */
export default function HowFound({ row, geo, geoStatus, pieces, views, page, reviewId, index, autoplay = true, onZoom, width = 460 }: Props) {
  const lang = useLang() // the steps' texts are rebuilt when the language changes
  const steps = useMemo(() => buildSteps(row, geo, pieces, views), [row, geo, pieces, views, lang])
  const still = typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
  const [step, setStep] = useState(autoplay && !still ? 0 : steps.length - 1)
  const [run, setRun] = useState(0)
  const [tick, setTick] = useState(0) // items shown so far inside the current step
  const [manual, setManual] = useState(false) // a clicked step stays until Replay

  useEffect(() => {
    setStep(autoplay && !still ? 0 : steps.length - 1)
    setTick(autoplay && !still ? 0 : 99)
    setManual(false)
  }, [row.Pos, row.Drawing, run]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const h = window.setInterval(() => setTick((x) => (x > 40 ? x : x + 1)), ITEM_MS)
    return () => window.clearInterval(h)
  }, [step, run])
  useEffect(() => {
    if (manual || step >= steps.length - 1) return
    const s = steps[step]
    const items = Math.max(s.marks.length, s.count?.length ?? 0)
    const h = window.setTimeout(() => {
      setStep((x) => x + 1)
      setTick(0)
    }, Math.max(STEP_MS, items * ITEM_MS + TAIL_MS))
    return () => window.clearTimeout(h)
  }, [step, steps, run, manual])

  if (geoStatus !== 'ready') {
    return (
      <div className="hf leer">
        {geoStatus === 'no pdf' ? t('The drawing’s PDF wasn’t found, so it can’t be shown.') : geoStatus === 'failed' ? t('This drawing couldn’t be placed on the sheet.') : (<><div className="lader" />{t('Finding this row on the sheet…')}</>)}
      </div>
    )
  }
  const current = steps[Math.min(step, steps.length - 1)]
  const sheetView = current.where === 'sheet' && page
  const f = geo?.focus
  if (!f && !sheetView) {
    return (
      <div className="hf">
        <div className="hf-bild leer">{t('Not marked on the drawing: the pipeline found no drawn piece or printed number for it.')}</div>
        <Caption row={row} steps={steps} step={step} tick={99} onStep={(x) => { setManual(true); setStep(x) }} onReplay={() => setRun((r) => r + 1)} />
      </div>
    )
  }

  // The cut-out, a little wider than the marks so they have room, but never past the sheet's edge.
  const box: Box = sheetView ? [0, 0, page!.width, page!.height] : pad(f!, 0.08, page)
  const w = box[2] - box[0]
  const h = box[3] - box[1]
  const unit = Math.max(w, h) / 100
  const shownBefore = new Set(steps.slice(0, step).flatMap((s) => s.marks))
  const height = Math.min(sheetView ? 300 : 280, Math.max(150, (h / w) * width))
  const counted = current.count ?? []

  return (
    <div className="hf" style={{ width: '100%' }}>
      <div
        className={`hf-bild ${onZoom ? 'klickbar' : ''}`}
        style={{ height }}
        onClick={onZoom}
        role={onZoom ? 'button' : undefined}
        tabIndex={onZoom ? 0 : undefined}
        onKeyDown={(e) => onZoom && e.key === 'Enter' && onZoom()}
        title={onZoom ? t('Show this on the drawing') : undefined}
      >
        <img
          key={sheetView ? 'sheet' : 'cut'}
          src={sheetView ? api.pageUrl(reviewId, index, 0, 1000) : api.regionUrl(reviewId, index, box, Math.min(1400, width * 2))}
          alt={sheetView ? t('The whole sheet') : t('Cut-out of the drawing for this row')}
          draggable={false}
        />
        <svg viewBox={`${box[0]} ${box[1]} ${w} ${h}`} preserveAspectRatio="xMidYMid meet">
          {!sheetView &&
            (geo?.marks ?? []).map((m, i) => {
              const now = current.marks.indexOf(i)
              const visible = shownBefore.has(i) || (now >= 0 && now < tick + 1)
              if (!visible) return null
              const fresh = now >= 0
              if (m.kind === 'leader') {
                return <circle key={`${run}-${i}`} className={`hf-mk leader ${fresh ? 'neu' : ''}`} cx={(m.box[0] + m.box[2]) / 2} cy={(m.box[1] + m.box[3]) / 2} r={unit * 2.2} pathLength={100} />
              }
              const p = unit * 0.5
              return (
                <g key={`${run}-${i}`} className={`hf-mk ${m.kind} ${fresh ? 'neu' : ''}`}>
                  <rect x={m.box[0] - p} y={m.box[1] - p} width={m.box[2] - m.box[0] + 2 * p} height={m.box[3] - m.box[1] + 2 * p} rx={unit * 0.4} pathLength={100} />
                  {m.label && m.kind === 'piece' && (
                    <text x={clamp((m.box[0] + m.box[2]) / 2, box[0] + unit * 9, box[2] - unit * 9)} y={Math.max(m.box[1] - p * 3, box[1] + unit * 4)} textAnchor="middle" fontSize={unit * 3.6} strokeWidth={unit * 0.9}>
                      {`${m.label} mm`}
                    </text>
                  )}
                  {m.label && m.kind === 'dimension' && fresh && (
                    <text className="dim" x={clamp((m.box[0] + m.box[2]) / 2, box[0] + unit * 7, box[2] - unit * 7)} y={Math.min(m.box[3] + unit * 4.2, box[3] - unit * 1.2)} textAnchor="middle" fontSize={unit * 3.4} strokeWidth={unit * 0.9}>
                      {m.label}
                    </text>
                  )}
                </g>
              )
            })}
          {sheetView &&
            counted.slice(0, tick + 1).map((b, i) => {
              const r = unit * 2.1
              // A counted piece carries its number in the middle; a "here it is" balloon sits at the corner, off the text.
              const cx = current.numbered ? (b[0] + b[2]) / 2 : clamp(b[0] - r * 0.7, box[0] + r * 1.2, box[2] - r * 1.2)
              const cy = current.numbered ? (b[1] + b[3]) / 2 : clamp(b[1] - r * 0.7, box[1] + r * 1.2, box[3] - r * 1.2)
              const label = current.numbered ? String(i + 1) : String(row.Pos)
              return (
                <g key={`${run}-c${i}`} className={`hf-zahl ${current.numbered ? '' : 'wo'}`}>
                  <rect className="hf-ort" x={b[0] - unit * 0.4} y={b[1] - unit * 0.4} width={b[2] - b[0] + unit * 0.8} height={b[3] - b[1] + unit * 0.8} />
                  <circle cx={cx} cy={cy} r={r} />
                  <text x={cx} y={cy + r * 0.38} fontSize={r * (label.length > 1 ? 0.95 : 1.15)} textAnchor="middle">{label}</text>
                </g>
              )
            })}
        </svg>
        {onZoom && <span className="lupe"><ZoomIn size={12} /> {t('show on drawing')}</span>}
      </div>
      <Caption row={row} steps={steps} step={step} tick={tick} onStep={(x) => { setManual(true); setStep(x); setTick(99) }} onReplay={() => setRun((r) => r + 1)} />
    </div>
  )
}

/** Numbered steps, a check on the ones already shown, and the current step's words. The sum grows with its marks. */
function Caption({ row, steps, step, tick, onStep, onReplay }: { row: Row; steps: Step[]; step: number; tick: number; onStep: (s: number) => void; onReplay: () => void }) {
  const at = Math.min(step, steps.length - 1)
  const s = steps[at]
  let text = s.text
  if (s.terms?.length) {
    // "2590", then "2590 − 60", … one more number for each revealed mark; the whole sum once every mark is shown.
    const numbers = Math.min(tick + 1, Math.max(s.marks.length, 1))
    const upto = Math.min(numbers * 2 - 1, s.terms.length)
    text = `${s.text} ${s.terms.slice(0, upto).join(' ')}`
  }
  const qty = s.id === 'qty' ? numeric(row.state.values.Qty) : null
  return (
    <div className="hf-text">
      <div className="hf-schritte" role="tablist" aria-label={t('Steps')}>
        {steps.map((x, i) => (
          <button key={i} role="tab" aria-selected={i === at} className={`hf-chip ${i === at ? 'an' : ''} ${i < at ? 'war' : ''}`} onClick={(e) => { e.stopPropagation(); onStep(i) }} title={x.title}>
            {i < at ? <Check size={11} strokeWidth={3} /> : i === at ? <span className="tt">{x.title}</span> : <span className="nr">{i + 1}</span>}
          </button>
        ))}
        <span className="grow" />
        <button className="knopf flach klein" onClick={(e) => { e.stopPropagation(); onReplay() }} title={t('Play again')}><Play size={12} /> {t('Replay')}</button>
      </div>
      <div className="hf-zeile" key={`${at}-${text.length}`}>
        {qty !== null ? <b className="menge-chip">×{fmtNum(qty)}</b> : <b>{s.title}</b>}
        <span>{text}</span>
      </div>
    </div>
  )
}

function clamp(v: number, lo: number, hi: number): number {
  return Math.min(Math.max(v, lo), hi)
}

/** The area a little wider, kept on the sheet: the server cuts the picture to the sheet, so the marks must match it. */
function pad(b: Box, share: number, page?: { width: number; height: number }): Box {
  const w = b[2] - b[0]
  const h = b[3] - b[1]
  const m = Math.max(w, h) * share
  const W = page?.width ?? Infinity
  const H = page?.height ?? Infinity
  return [Math.max(0, b[0] - m), Math.max(0, b[1] - m), Math.min(W, b[2] + m), Math.min(H, b[3] + m)]
}

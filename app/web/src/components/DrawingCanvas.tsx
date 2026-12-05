import { forwardRef, useCallback, useEffect, useImperativeHandle, useLayoutEffect, useRef, useState } from 'react'
import { Crosshair, Eye, EyeOff, MapPin, Maximize, Minus, Plus, SunDim } from 'lucide-react'
import { api } from '../api'
import { t, useLang, typeName } from '../i18n'
import type { AddedPart, Geometry, Place, Row } from '../types'
import { fmtNum } from '../logic'

type Box = [number, number, number, number]
interface View {
  x: number
  y: number
  k: number
}

export interface CanvasHandle {
  focus: (box: Box | null) => void
  fit: () => void
  zoom: (factor: number) => void
}

interface Props {
  reviewId: string
  index: number
  page: number
  geometry: Geometry
  rows: Row[]
  selected: number | null
  hover: number | null
  onSelect: (pos: number) => void
  onHover: (pos: number | null) => void
  /** The final check: every part of the list wears its item number on the sheet, coloured by what was decided. */
  check?: boolean
  /** Parts a person added by hand: in the final check each wears its number where the person marked it. */
  added?: AddedPart[]
  /** The part in the add-a-part form: its number, and the place marked for it so far. */
  draft?: { id: string | null; item: number; place: Place | null } | null
  /** The next click on the sheet marks the place of the part in the form. */
  pick?: boolean
  onPick?: (x: number, y: number) => void
}

const BASE_PX = 3000 // the whole page is drawn this wide; closer views get a sharp render of just what is visible
const MAX_K = 14

const DrawingCanvas = forwardRef<CanvasHandle, Props>(function DrawingCanvas({ reviewId, index, page, geometry, rows, selected, hover, onSelect, onHover, check = false, added, draft, pick = false, onPick }, ref) {
  useLang()
  const wrap = useRef<HTMLDivElement>(null)
  const size = geometry.pages[page]
  const W = size.width
  const H = size.height
  const [view, setView] = useState<View>({ x: 0, y: 0, k: 0.3 })
  const viewRef = useRef(view)
  viewRef.current = view
  const [dragging, setDragging] = useState(false)
  const [showAll, setShowAll] = useState(false) // a clean sheet; every listed piece only on request (A)
  const [pale, setPale] = useState(false)
  const [sharp, setSharp] = useState<{ box: Box; url: string } | null>(null)
  const all = showAll || check
  // Added parts with a place on this page. The one in the form is drawn from the form instead.
  const byHand = check ? (added ?? []).filter((p) => p.place && p.place.page === page && p.id !== draft?.id) : []
  const [tip, setTip] = useState<{ x: number; y: number; pos: number } | null>(null)
  const anim = useRef<number | null>(null)
  const [pulse, setPulse] = useState(0)

  const fitView = useCallback((): View => {
    const el = wrap.current
    if (!el) return { x: 0, y: 0, k: 0.3 }
    const cw = el.clientWidth
    const ch = el.clientHeight
    const k = Math.min(cw / W, ch / H) * 0.94
    return { k, x: (cw - W * k) / 2, y: (ch - H * k) / 2 }
  }, [W, H])

  const animateTo = useCallback((target: View) => {
    if (anim.current) cancelAnimationFrame(anim.current)
    const from = { ...viewRef.current }
    const t0 = performance.now()
    const dur = 380
    const step = (t: number) => {
      const p = Math.min(1, (t - t0) / dur)
      const e = 1 - Math.pow(1 - p, 3)
      // zoom in log space, so the move feels even
      const k = Math.exp(Math.log(from.k) + (Math.log(target.k) - Math.log(from.k)) * e)
      setView({ x: from.x + (target.x - from.x) * e, y: from.y + (target.y - from.y) * e, k })
      if (p < 1) anim.current = requestAnimationFrame(step)
    }
    anim.current = requestAnimationFrame(step)
  }, [])

  const focusBox = useCallback(
    (box: Box | null) => {
      const el = wrap.current
      if (!el) return
      if (!box) return animateTo(fitView())
      const cw = el.clientWidth
      const ch = el.clientHeight
      const bw = Math.max(box[2] - box[0], 40)
      const bh = Math.max(box[3] - box[1], 40)
      const k = Math.min(MAX_K, Math.min(cw / bw, ch / bh) * 0.62)
      const cx = (box[0] + box[2]) / 2
      const cy = (box[1] + box[3]) / 2
      animateTo({ k, x: cw / 2 - cx * k, y: ch / 2 - cy * k })
      setPulse((n) => n + 1)
    },
    [animateTo, fitView],
  )

  const zoomAt = useCallback((factor: number, sx?: number, sy?: number) => {
    const el = wrap.current
    if (!el) return
    const v = viewRef.current
    const px = sx ?? el.clientWidth / 2
    const py = sy ?? el.clientHeight / 2
    const k = Math.min(MAX_K, Math.max(0.05, v.k * factor))
    const f = k / v.k
    setView({ k, x: px - (px - v.x) * f, y: py - (py - v.y) * f })
  }, [])

  useImperativeHandle(ref, () => ({ focus: focusBox, fit: () => animateTo(fitView()), zoom: (f) => zoomAt(f) }), [focusBox, animateTo, fitView, zoomAt])

  // Fit the page when a drawing opens, and keep it fitted to the window until the person moves it.
  useLayoutEffect(() => {
    setView(fitView())
    setSharp(null)
  }, [index, page, fitView])

  // Wheel zoom about the pointer (non-passive, so the page doesn't scroll).
  useEffect(() => {
    const el = wrap.current
    if (!el) return
    const wheel = (e: WheelEvent) => {
      e.preventDefault()
      const r = el.getBoundingClientRect()
      zoomAt(Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0018)), e.clientX - r.left, e.clientY - r.top)
    }
    el.addEventListener('wheel', wheel, { passive: false })
    return () => el.removeEventListener('wheel', wheel)
  }, [zoomAt])

  // Drag to pan. A click without movement on empty paper does nothing.
  const drag = useRef<{ x: number; y: number; vx: number; vy: number; moved: boolean } | null>(null)
  const onPointerDown = (e: React.PointerEvent) => {
    if (e.button !== 0) return
    if (anim.current) cancelAnimationFrame(anim.current)
    drag.current = { x: e.clientX, y: e.clientY, vx: view.x, vy: view.y, moved: false }
    ;(e.currentTarget as HTMLElement).setPointerCapture(e.pointerId)
  }
  const onPointerMove = (e: React.PointerEvent) => {
    const d = drag.current
    if (!d) return
    const dx = e.clientX - d.x
    const dy = e.clientY - d.y
    if (!d.moved && Math.hypot(dx, dy) > 3) {
      d.moved = true
      setDragging(true)
      setTip(null)
    }
    if (d.moved) setView((v) => ({ ...v, x: d.vx + dx, y: d.vy + dy }))
  }
  const onPointerUp = (e: React.PointerEvent) => {
    const d = drag.current
    drag.current = null
    setDragging(false)
    if (d && !d.moved) {
      // A click: select the listed piece under the pointer, if any (top-most = smallest box).
      const el = wrap.current!
      const r = el.getBoundingClientRect()
      const sx = (e.clientX - r.left - view.x) / view.k
      const sy = (e.clientY - r.top - view.y) / view.k
      if (pick) {
        if (sx >= 0 && sx <= W && sy >= 0 && sy <= H) onPick?.(sx, sy)
        return
      }
      const hit = hitTest(sx, sy)
      if (hit !== null) onSelect(hit)
    }
  }

  const hitTest = (sx: number, sy: number): number | null => {
    const pad = 6 / viewRef.current.k
    let best: { pos: number; area: number } | null = null
    const consider = (pos: number, b: number[]) => {
      if (sx >= b[0] - pad && sx <= b[2] + pad && sy >= b[1] - pad && sy <= b[3] + pad) {
        const area = (b[2] - b[0] + 2 * pad) * (b[3] - b[1] + 2 * pad)
        if (!best || area < best.area) best = { pos, area }
      }
    }
    if (all) {
      const tag = 13 / viewRef.current.k
      geometry.overview.forEach((o, i) => {
        consider(o.pos, o.box)
        if (check) {
          const r = 12 / viewRef.current.k
          const at = balloons(11 / viewRef.current.k)[i]
          if (at) consider(o.pos, [at[0] - r, at[1] - r, at[0] + r, at[1] + r])
          return
        }
        // its Pos tag, drawn above the box's top-left corner
        const x0 = o.box[0] - 3 / viewRef.current.k
        const y1 = o.box[1] - 3 / viewRef.current.k
        consider(o.pos, [x0, y1 - tag * 1.35, x0 + tag * (0.75 + 0.62 * String(o.pos).length), y1])
      })
    }
    if (selected !== null) geometry.rows[String(selected)]?.marks.forEach((m) => consider(selected, m.box))
    const r = 12 / viewRef.current.k
    for (const p of byHand) consider(p.item, [p.place!.x - r, p.place!.y - r, p.place!.x + r, p.place!.y + r])
    return best ? (best as { pos: number }).pos : null
  }

  const onHoverMove = (e: React.MouseEvent) => {
    if (drag.current) return
    if (pick) {
      if (tip) setTip(null)
      if (hover !== null) onHover(null)
      return
    }
    const el = wrap.current!
    const r = el.getBoundingClientRect()
    const sx = (e.clientX - r.left - view.x) / view.k
    const sy = (e.clientY - r.top - view.y) / view.k
    const hit = hitTest(sx, sy)
    if (hit !== hover) onHover(hit)
    setTip(hit !== null ? { x: e.clientX - r.left, y: e.clientY - r.top, pos: hit } : null)
  }

  // A sharp picture of what is visible, once the view rests and the page is shown larger than its base picture.
  useEffect(() => {
    const el = wrap.current
    if (!el || dragging) return
    if (W * view.k * (window.devicePixelRatio || 1) <= BASE_PX * 1.05) {
      setSharp(null)
      return
    }
    const t = window.setTimeout(() => {
      const x0 = Math.max(0, -view.x / view.k)
      const y0 = Math.max(0, -view.y / view.k)
      const x1 = Math.min(W, (el.clientWidth - view.x) / view.k)
      const y1 = Math.min(H, (el.clientHeight - view.y) / view.k)
      if (x1 <= x0 || y1 <= y0) return
      const px = Math.min(2400, (x1 - x0) * view.k * (window.devicePixelRatio || 1))
      const box: Box = [x0, y0, x1, y1]
      const url = api.regionUrl(reviewId, index, box, px, page)
      const img = new Image()
      img.onload = () => setSharp({ box, url })
      img.src = url
    }, 220)
    return () => window.clearTimeout(t)
  }, [view, dragging, W, H, reviewId, index, page])

  const hasPiece = new Set(geometry.overview.filter((o) => o.kind !== 'label').map((o) => o.pos))
  /**
   * Where each part's number sits in the final check: on the corner of a drawn piece, just left of a printed
   * label so its words stay readable, kept on the sheet, and never on top of another number.
   * One number per place; a part drawn as a piece isn't numbered again at its printed label.
   */
  const balloons = (r: number): ([number, number] | null)[] => {
    const placed: [number, number][] = []
    return geometry.overview.map((o) => {
      const label = o.kind === 'label'
      if (label && hasPiece.has(o.pos)) return null
      const [x0, y0, x1, y1] = o.box
      const wide = x1 - x0 >= y1 - y0
      let x = label ? x0 - r * 1.25 : x0
      let y = label ? (y0 + y1) / 2 : y0
      for (let n = 0; n < 12; n++) {
        x = Math.min(W - r, Math.max(r, x))
        y = Math.min(H - r, Math.max(r, y))
        if (!placed.some((p) => Math.hypot(p[0] - x, p[1] - y) < r * 1.9)) break
        // taken: a label's number steps further left, a piece's along its long edge
        if (label) x -= r * 2.1
        else if (wide) x += r * 2.1
        else y += r * 2.1
      }
      placed.push([x, y])
      return [x, y]
    })
  }
  const statusOf = (pos: number) => rows.find((r) => r.Pos === pos)?.state.status
  const rowOf = (pos: number) => rows.find((r) => r.Pos === pos)
  const k = view.k
  const sel = selected !== null ? geometry.rows[String(selected)] : undefined
  const hov = hover !== null && hover !== selected ? geometry.rows[String(hover)] : undefined
  const tagSize = 13 / k
  const spots = check ? balloons(11 / k) : null
  const markPad = 3 / k

  return (
    <div
      ref={wrap}
      className={`leinwand ${dragging ? 'zieht' : ''} ${pick ? 'waehlt' : ''}`}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onMouseMove={onHoverMove}
      onMouseLeave={() => {
        setTip(null)
        onHover(null)
      }}
      onDoubleClick={(e) => {
        const r = wrap.current!.getBoundingClientRect()
        zoomAt(2, e.clientX - r.left, e.clientY - r.top)
      }}
      aria-label={t('Drawing. Drag to move, scroll to zoom, click a marked piece to select its row.')}
      role="application"
    >
      <div className={`blatt ${pale ? 'blass' : ''}`} style={{ width: W, height: H, transform: `translate(${view.x}px, ${view.y}px) scale(${k})` }}>
        <img className="basis" src={api.pageUrl(reviewId, index, page, BASE_PX)} alt="" draggable={false} />
        {sharp && (
          <img
            className="scharf"
            src={sharp.url}
            alt=""
            draggable={false}
            style={{ left: sharp.box[0], top: sharp.box[1], width: sharp.box[2] - sharp.box[0], height: sharp.box[3] - sharp.box[1], opacity: pale ? 0.55 : 1 }}
          />
        )}
        <svg className="ueberlage" viewBox={`0 0 ${W} ${H}`} width={W} height={H}>
          {all &&
            geometry.overview.map((o, i) => {
              const st = statusOf(o.pos)
              const cls = `${o.kind === 'label' ? 'label' : ''} ${st === 'confirmed' || st === 'corrected' ? 'erledigt' : ''} ${st === 'rejected' ? 'verworfen' : ''} ${hover === o.pos ? 'schwebt' : ''}`
              if (o.pos === selected && !check) return null
              if (check) {
                const r = 11 / k
                const at = spots![i]
                return (
                  <g key={i}>
                    <rect className={`ov-box ${cls}`} x={o.box[0] - markPad} y={o.box[1] - markPad} width={o.box[2] - o.box[0] + 2 * markPad} height={o.box[3] - o.box[1] + 2 * markPad} strokeWidth={hover === o.pos ? 3 : 1.5} />
                    {at && (
                      <g className={`ov-ballon ${cls}`}>
                        <circle cx={at[0]} cy={at[1]} r={hover === o.pos ? r * 1.35 : r} />
                        <text x={at[0]} y={at[1]} fontSize={(String(o.pos).length > 2 ? 9.5 : 12) / k} textAnchor="middle" dominantBaseline="central">{o.pos}</text>
                      </g>
                    )}
                  </g>
                )
              }
              return (
                <g key={i}>
                  <rect className={`ov-box ${cls}`} x={o.box[0] - markPad} y={o.box[1] - markPad} width={o.box[2] - o.box[0] + 2 * markPad} height={o.box[3] - o.box[1] + 2 * markPad} strokeWidth={1.5} />
                  <g className={`ov-tag ${cls}`} transform={`translate(${o.box[0] - markPad}, ${o.box[1] - markPad - tagSize * 1.35})`}>
                    <rect width={tagSize * (0.75 + 0.62 * String(o.pos).length)} height={tagSize * 1.35} rx={tagSize * 0.25} />
                    <text x={tagSize * 0.38} y={tagSize * 1.02} fontSize={tagSize}>{o.pos}</text>
                  </g>
                </g>
              )
            })}
          {byHand.map((p) => (
            <g key={p.id} className="ov-ballon hand">
              <circle cx={p.place!.x} cy={p.place!.y} r={(hover === p.item ? 14.85 : 11) / k} />
              <text x={p.place!.x} y={p.place!.y} fontSize={(String(p.item).length > 2 ? 9.5 : 12) / k} textAnchor="middle" dominantBaseline="central">{p.item}</text>
            </g>
          ))}
          {check && draft?.place && draft.place.page === page && (
            <g className="ov-ballon hand entwurf">
              <circle className="hof" cx={draft.place.x} cy={draft.place.y} r={20 / k} />
              <circle cx={draft.place.x} cy={draft.place.y} r={13 / k} />
              <text x={draft.place.x} y={draft.place.y} fontSize={(String(draft.item).length > 2 ? 9.5 : 12) / k} textAnchor="middle" dominantBaseline="central">{draft.item}</text>
            </g>
          )}
          {hov &&
            hov.marks.map((m, i) => (
              <rect key={`h${i}`} className={`mk ${m.kind}`} x={m.box[0] - markPad} y={m.box[1] - markPad} width={m.box[2] - m.box[0] + 2 * markPad} height={m.box[3] - m.box[1] + 2 * markPad} strokeWidth={2} opacity={0.7} />
            ))}
          {sel &&
            sel.marks.map((m, i) =>
              m.kind === 'leader' ? (
                <circle key={i} className="mk leader" cx={(m.box[0] + m.box[2]) / 2} cy={(m.box[1] + m.box[3]) / 2} r={7 / k} strokeWidth={3} />
              ) : (
                <g key={i}>
                  <rect className={`mk ${m.kind}`} x={m.box[0] - markPad} y={m.box[1] - markPad} width={m.box[2] - m.box[0] + 2 * markPad} height={m.box[3] - m.box[1] + 2 * markPad} strokeWidth={3.5} />
                  {m.kind === 'dimension' && m.label && (
                    <text className="mk-text" x={m.box[0] - markPad} y={m.box[1] - markPad - 4 / k} fontSize={15 / k} strokeWidth={4 / k} fill="var(--mark-blau)">
                      {m.label}
                    </text>
                  )}
                  {m.kind === 'piece' && (
                    <text className="mk-text" x={m.box[2] + markPad + 4 / k} y={m.box[1] + 14 / k} fontSize={15 / k} strokeWidth={4 / k} fill="var(--mark-orange)">
                      {m.label} mm
                    </text>
                  )}
                </g>
              ),
            )}
          {sel?.focus && (
            <rect key={pulse} className="mk-puls" x={sel.focus[0]} y={sel.focus[1]} width={sel.focus[2] - sel.focus[0]} height={sel.focus[3] - sel.focus[1]} rx={6 / k} />
          )}
        </svg>
      </div>

      {(sel || hov || all || geometry.message) && (
        <div className="legende" onPointerDown={(e) => e.stopPropagation()}>
          {check && <span><i className="rund" style={{ background: 'var(--mark-orange)', borderColor: 'var(--mark-orange)' }} />{t('not checked yet')}</span>}
          {check && <span><i className="rund" style={{ background: 'var(--gut)', borderColor: 'var(--gut)' }} />{t('checked (legend)')}</span>}
          {check && <span><i className="rund" style={{ background: '#8a8a8a', borderColor: '#8a8a8a' }} />{t('rejected (legend)')}</span>}
          {check && (byHand.length > 0 || !!draft) && <span><i className="rund" style={{ background: 'var(--mark-hand)', borderColor: 'var(--mark-hand)' }} />{t('added by hand')}</span>}
          {!check && (sel || hov || showAll) && <span><i style={{ borderColor: 'var(--mark-orange)' }} />{t('the piece')}</span>}
          {!check && (sel || hov || showAll) && <span><i style={{ borderColor: 'var(--mark-blau)' }} />{t('printed number / label')}</span>}
          {!check && showAll && <span><i style={{ borderColor: 'var(--gut)' }} />{t('checked (legend)')}</span>}
          {geometry.message && <span className="muted">{geometry.message}</span>}
        </div>
      )}

      {pick && (
        <div className="waehl-hinweis" role="status">
          <MapPin size={15} /> {t('Click the place of the missing part. Drag to move the sheet, Esc to cancel.')}
        </div>
      )}

      <div className="werkzeug" onPointerDown={(e) => e.stopPropagation()} onDoubleClick={(e) => e.stopPropagation()}>
        <button className="knopf" onClick={() => zoomAt(1.4)} title={t('Zoom in (+)')} aria-label={t('Zoom in (+)')}><Plus size={16} /></button>
        <button className="knopf" onClick={() => zoomAt(1 / 1.4)} title={t('Zoom out (−)')} aria-label={t('Zoom out (−)')}><Minus size={16} /></button>
        <button className="knopf" onClick={() => animateTo(fitView())} title={t('Whole sheet (F)')} aria-label={t('Whole sheet (F)')}><Maximize size={16} /></button>
        <button className="knopf" disabled={!sel?.focus} onClick={() => sel?.focus && focusBox(sel.focus)} title={t('Zoom to the selected row (Z)')} aria-label={t('Zoom to the selected row (Z)')}><Crosshair size={16} /></button>
        <hr />
        <button className={`knopf ${all ? 'an' : ''}`} disabled={check} onClick={() => setShowAll((s) => !s)} title={t('Show every listed piece on the drawing (A). What has no box is not in the part list.')} aria-pressed={showAll} aria-label={t('Show every listed piece on the drawing (A). What has no box is not in the part list.')}>
          {all ? <Eye size={16} /> : <EyeOff size={16} />}
        </button>
        <button className={`knopf ${pale ? 'an' : ''}`} onClick={() => setPale((s) => !s)} title={t('Pale drawing, so the marks stand out')} aria-pressed={pale} aria-label={t('Pale drawing, so the marks stand out')}><SunDim size={16} /></button>
      </div>

      <MiniMap reviewId={reviewId} index={index} page={page} W={W} H={H} view={view} wrap={wrap} onJump={(sx, sy) => {
        const el = wrap.current!
        animateTo({ k: view.k, x: el.clientWidth / 2 - sx * view.k, y: el.clientHeight / 2 - sy * view.k })
      }} />
      <div className="zoomwert" aria-hidden="true">{Math.round((k / fitView().k) * 100)}%</div>

      {tip && !dragging && (() => {
        const r = rowOf(tip.pos)
        const p = r ? undefined : byHand.find((x) => x.item === tip.pos)
        if (p) {
          return (
            <div className="tooltip" style={{ left: tip.x + 14, top: tip.y + 14 }}>
              <b>{t('Item')} {p.item}</b> · {p.values['Part name']}
              <br />
              {[p.values.Type === 'profile' && typeof p.values['Length mm'] === 'number' ? `${fmtNum(p.values['Length mm'])} mm` : typeName(p.values.Type), typeof p.values.Qty === 'number' ? `×${fmtNum(p.values.Qty)}` : '', t('added by hand')].filter(Boolean).join(' · ')}
            </div>
          )
        }
        if (!r) return null
        return (
          <div className="tooltip" style={{ left: tip.x + 14, top: tip.y + 14 }}>
            <b>{t('Item')} {r.Pos}</b> · {r.state.values['Part name']}
            <br />
            {r.Type === 'profile' ? `${fmtNum(r.state.values['Length mm'])} mm` : typeName(r.Type)} · ×{fmtNum(r.state.values.Qty)}
          </div>
        )
      })()}
    </div>
  )
})

function MiniMap({ reviewId, index, page, W, H, view, wrap, onJump }: { reviewId: string; index: number; page: number; W: number; H: number; view: View; wrap: React.RefObject<HTMLDivElement | null>; onJump: (sx: number, sy: number) => void }) {
  const w = 170
  const h = (H / W) * w
  const s = w / W
  const el = wrap.current
  const vx0 = Math.max(0, -view.x / view.k)
  const vy0 = Math.max(0, -view.y / view.k)
  const vx1 = el ? Math.min(W, (el.clientWidth - view.x) / view.k) : W
  const vy1 = el ? Math.min(H, (el.clientHeight - view.y) / view.k) : H
  const whole = vx0 <= 1 && vy0 <= 1 && vx1 >= W - 1 && vy1 >= H - 1
  if (whole) return null // the whole sheet is in view: no map needed
  return (
    <div
      className="karte-klein"
      style={{ width: w, height: h }}
      title={t('Sheet map: click to move there')}
      onPointerDown={(e) => {
        e.stopPropagation()
        const r = (e.currentTarget as HTMLElement).getBoundingClientRect()
        onJump((e.clientX - r.left) / s, (e.clientY - r.top) / s)
      }}
    >
      <img src={api.pageUrl(reviewId, index, page, 400)} alt="" draggable={false} />
      {<div className="sicht" style={{ left: vx0 * s, top: vy0 * s, width: Math.max(4, (vx1 - vx0) * s), height: Math.max(4, (vy1 - vy0) * s) }} />}
    </div>
  )
}

export default DrawingCanvas

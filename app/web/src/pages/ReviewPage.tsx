import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ArrowLeft, Box, CheckCheck, ChevronLeft, ChevronRight, FileSpreadsheet, FileText, Keyboard, MousePointer2, ScanSearch, Search, Sparkles, UserPlus } from 'lucide-react'
import { api } from '../api'
import { useApp } from '../App'
import { Brand, LangButton, Person, Ring, ThemeButton } from '../components/common'
import DrawingCanvas, { type CanvasHandle } from '../components/DrawingCanvas'
import CutList from '../components/CutList'
import FinalCheck from '../components/FinalCheck'
import HowFound from '../components/HowFound'
import Inspector, { type Mode, StatusIcon } from '../components/Inspector'
import { DrawingInfo, ExportDialog, KeysDialog } from '../components/Panels'
import { t, useLang, typeName } from '../i18n'
import type { AddedField, AddedPart, Editable, Geometry, PartDraft, Place, Review, Row, RowState } from '../types'
import { asRow, counts, drawnCount, type Filter, filterRows, fmtLength, fmtNum, hasLength, nextOpen, numeric, partErrors, toCheck, total } from '../logic'

type GeoState = Geometry | { status: string; error?: string }
type Box4 = [number, number, number, number]

const TABS: [Filter, string, string][] = [
  ['check', 'To check', 'Rows the pipeline was not sure of'],
  ['ok', 'Looks right', 'Rows the pipeline confirmed from the drawing; they only need your OK'],
  ['done', 'Done', 'Rows you confirmed or corrected'],
  ['rejected', 'Rejected', 'Rows you rejected'],
  ['all', 'All', 'Every row'],
]
const HOVER_MS = 320
const EMPTY_PART: Record<AddedField, string> = { 'Part name': '', 'Part number': '', Type: '', Dimensions: '', 'Length mm': '', Qty: '' }

function load(key: string, fallback: number): number {
  try {
    const v = Number(localStorage.getItem(key))
    return v > 0 ? v : fallback
  } catch {
    return fallback
  }
}

export default function ReviewPage({ id }: { id: string }) {
  useLang()
  const { toast, status, go } = useApp()
  const [review, setReview] = useState<Review | null>(null)
  const [error, setError] = useState('')
  const [index, setIndex] = useState(0)
  const [geo, setGeo] = useState<Record<number, GeoState>>({})
  const [selected, setSelected] = useState<number | null>(null)
  const [hover, setHover] = useState<number | null>(null)
  const [peek, setPeek] = useState<{ pos: number; top: number } | null>(null)
  const [filter, setFilter] = useState<Filter>('check')
  const [query, setQuery] = useState('')
  const [mode, setMode] = useState<Mode>('view')
  const [info, setInfo] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [keys, setKeys] = useState(false)
  const [title, setTitle] = useState('')
  const [busy, setBusy] = useState(false)
  const [view, setView] = useState<'list' | 'cut' | 'final'>('list')
  const [draft, setDraft] = useState<PartDraft | null>(null) // the add-a-part form of the final check
  const [saving, setSaving] = useState(false)
  const [panel, setPanel] = useState(() => load('panelWidth', 520))
  const canvas = useRef<CanvasHandle>(null)
  const list = useRef<HTMLDivElement>(null)
  const peekTimer = useRef<number | null>(null)
  const selectedRef = useRef<number | null>(null)
  selectedRef.current = selected

  useEffect(() => {
    api.review(id).then((r) => {
      setReview(r)
      setTitle(r.title)
      const first = r.drawings.findIndex((d) => d.rows.some((x) => x.state.status === 'open'))
      setIndex(first >= 0 ? first : 0)
    }).catch((e) => setError(e.message))
  }, [id])

  const drawing = review?.drawings[index]
  const g = geo[index]
  const geometry = g && g.status === 'ready' ? (g as Geometry) : null

  // Fetch the drawing's geometry; while the pipeline works it out, ask again every 1.5 s.
  useEffect(() => {
    if (!review || !drawing) return
    if (drawing.geometry.status === 'no pdf') {
      setGeo((m) => ({ ...m, [index]: { status: 'no pdf' } }))
      return
    }
    if (geo[index]?.status === 'ready') return
    let stop = false
    const ask = async () => {
      try {
        const r = await api.geometry(review.id, index)
        if (stop) return
        setGeo((m) => ({ ...m, [index]: r }))
        if (r.status !== 'ready' && r.status !== 'failed' && r.status !== 'no pdf') window.setTimeout(ask, 1500)
      } catch (e: any) {
        if (!stop) setGeo((m) => ({ ...m, [index]: { status: 'failed', error: e.message } }))
      }
    }
    ask()
    return () => {
      stop = true
    }
  }, [review?.id, index]) // eslint-disable-line react-hooks/exhaustive-deps

  const rows = drawing?.rows ?? []
  const shown = useMemo(() => filterRows(rows, filter, query), [rows, filter, query])
  const tally = useMemo(() => counts(rows), [rows])
  const row = rows.find((r) => r.Pos === selected) ?? null
  // Parts a person added by hand. Their item numbers follow the reading's last one, so they never meet a row's.
  const added = useMemo(() => drawing?.added ?? [], [drawing])
  const cutRows = useMemo(() => (drawing ? [...rows, ...added.map((p) => asRow(p, drawing.name))] : rows), [rows, added, drawing])
  const draftItem = draft?.id
    ? added.find((p) => p.id === draft.id)?.item ?? 0
    : (added.length ? added[added.length - 1].item : Math.max(0, ...rows.map((r) => r.Pos))) + 1
  const pieces = useCallback((pos: number): Box4[] => (geometry?.overview ?? []).filter((o) => o.pos === pos).map((o) => o.box), [geometry])

  // A drawing opens on the whole sheet with nothing selected, on the tab that has work in it.
  useEffect(() => {
    if (!drawing) return
    setMode('view')
    setView('list')
    setDraft(null)
    const c = counts(drawing.rows)
    setFilter(c.check ? 'check' : c.ok ? 'ok' : 'all')
    // One at a time: the first row to check is open from the start, so the review begins at once.
    const first = filterRows(drawing.rows, 'check', '')[0]
    setSelected(first ? first.Pos : null)
  }, [drawing?.name]) // eslint-disable-line react-hooks/exhaustive-deps

  const select = useCallback(
    (pos: number | null, zoom = true) => {
      setSelected(pos)
      setMode('view')
      setPeek(null)
      if (peekTimer.current) window.clearTimeout(peekTimer.current)
      if (pos !== null && zoom && geometry) {
        const f = geometry.rows[String(pos)]?.focus
        if (f) canvas.current?.focus(f)
      }
      if (pos === null) canvas.current?.fit()
      window.setTimeout(() => list.current?.querySelector('.zeile.gewaehlt')?.scrollIntoView({ block: 'nearest', behavior: 'smooth' }), 30)
    },
    [geometry],
  )

  // When the drawing's geometry arrives, zoom once to the row already open.
  const zoomedFor = useRef('')
  useEffect(() => {
    if (!geometry || selected === null || !drawing) return
    const k = `${drawing.name}#${selected}`
    if (zoomedFor.current === k) return
    zoomedFor.current = k
    const f = geometry.rows[String(selected)]?.focus
    if (f) window.setTimeout(() => canvas.current?.focus(f), 60)
  }, [geometry, selected, drawing])

  const applyState = useCallback((drawingName: string, pos: number, state: RowState) => {
    setReview((r) => {
      if (!r) return r
      const drawings = r.drawings.map((d) => (d.name !== drawingName ? d : { ...d, rows: d.rows.map((x) => (x.Pos === pos ? { ...x, state } : x)) }))
      const all = drawings.flatMap((d) => d.rows.map((x) => x.state.status))
      return {
        ...r,
        drawings,
        progress: {
          rows: all.length,
          open: all.filter((s) => s === 'open').length,
          confirmed: all.filter((s) => s === 'confirmed').length,
          corrected: all.filter((s) => s === 'corrected').length,
          rejected: all.filter((s) => s === 'rejected').length,
        },
      }
    })
  }, [])

  const decide = useCallback(
    async (target: Row, action: string, changes?: Partial<Record<Editable, string | number | null>>, note?: string): Promise<boolean> => {
      if (!review || !drawing) return false
      const before = target.state
      try {
        const state = await api.decide(review.id, { drawing: drawing.name, pos: target.Pos, action, changes, note })
        applyState(drawing.name, target.Pos, state)
        if (action !== 'reopen') {
          const key = state.status === 'corrected' ? 'Corrected item {n}' : state.status === 'rejected' ? 'Rejected item {n}' : 'Confirmed item {n}'
          const undoValues = Object.fromEntries(Object.keys(changes || {}).map((f) => [f, before.values[f as Editable]]))
          toast(t(key, { n: target.Pos }), {
            action: {
              label: t('Undo'),
              run: async () => {
                const s = await api.decide(review.id, { drawing: drawing.name, pos: target.Pos, action: 'reopen', changes: undoValues, note: 'undone' })
                applyState(drawing.name, target.Pos, s)
                select(target.Pos)
              },
            },
          })
          // On to the next row that needs a person.
          const updated = drawing.rows.map((x) => (x.Pos === target.Pos ? { ...x, state } : x))
          const next = nextOpen(updated, target.Pos)
          if (next && next.Pos !== target.Pos) select(next.Pos)
          else if (!next) {
            // Nothing left to decide: on to the last look at the whole sheet.
            select(null)
            setView('final')
          }
        }
        return true
      } catch (e: any) {
        toast(e.message, { kind: 'fehler' })
        return false
      }
    },
    [review, drawing, applyState, toast, select],
  )

  /** The drawing was read again after this review was opened: open the new reading as its own review. The decisions
   *  made here stay with the reading they were made on. */
  const openNewer = useCallback(async () => {
    if (!review || !drawing) return
    setBusy(true)
    try {
      go(`#/review/${await api.createReview(review.source, [drawing.name])}`)
    } catch (e: any) {
      toast(e.message, { kind: 'fehler' })
    } finally {
      setBusy(false)
    }
  }, [review, drawing, go, toast])

  /** Confirm every row the pipeline confirmed and nobody has decided yet: one click after looking them over. */
  const confirmAll = useCallback(async () => {
    if (!review || !drawing) return
    const todo = drawing.rows.filter((r) => r.state.status === 'open' && r.Check !== 'review')
    if (!todo.length) return
    setBusy(true)
    const done: number[] = []
    try {
      for (const r of todo) {
        const state = await api.decide(review.id, { drawing: drawing.name, pos: r.Pos, action: 'confirm', note: 'confirmed with the rows the pipeline confirmed' })
        applyState(drawing.name, r.Pos, state)
        done.push(r.Pos)
      }
      toast(t('Confirmed {n} rows', { n: done.length }), {
        action: {
          label: t('Undo'),
          run: async () => {
            for (const pos of done) applyState(drawing.name, pos, await api.decide(review.id, { drawing: drawing.name, pos, action: 'reopen', note: 'undone' }))
          },
        },
      })
      setFilter(counts(drawing.rows).check ? 'check' : 'all')
    } catch (e: any) {
      toast(e.message, { kind: 'fehler' })
    } finally {
      setBusy(false)
    }
  }, [review, drawing, applyState, toast])

  /** The final check: the whole sheet, every part of the list numbered on it. */
  const finalCheck = useCallback(() => {
    select(null)
    setView('final')
  }, [select])

  /** Bring every place of one part into view. */
  const showPlaces = useCallback(
    (pos: number) => {
      const b = pieces(pos)
      if (!b.length) return
      const pad = 60
      canvas.current?.focus([Math.min(...b.map((x) => x[0])) - pad, Math.min(...b.map((x) => x[1])) - pad, Math.max(...b.map((x) => x[2])) + pad, Math.max(...b.map((x) => x[3])) + pad])
    },
    [pieces],
  )
  const showPlace = useCallback((place: Place) => canvas.current?.focus([place.x - 320, place.y - 230, place.x + 320, place.y + 230]), [])

  const applyAdded = useCallback((drawingName: string, list: AddedPart[]) => {
    setReview((r) => (r ? { ...r, drawings: r.drawings.map((d) => (d.name !== drawingName ? d : { ...d, added: list })) } : r))
  }, [])

  /** Open the form on a part a person added, in the final check where its number is on the sheet. */
  const editAdded = useCallback(
    (part: AddedPart) => {
      const values = Object.fromEntries(Object.keys(EMPTY_PART).map((f) => [f, String(part.values[f as AddedField] ?? '')])) as Record<AddedField, string>
      setSelected(null)
      setMode('view')
      setView('final')
      setDraft({ id: part.id, values, place: part.place, picking: false, tried: false })
      if (part.place) showPlace(part.place)
    },
    [showPlace],
  )

  const removeAdded = useCallback(
    async (part: AddedPart) => {
      if (!review || !drawing) return
      setSaving(true)
      try {
        applyAdded(drawing.name, await api.removePart(review.id, part.id))
        setDraft((d) => (d?.id === part.id ? null : d))
        toast(t('Removed item {n}', { n: part.item }), {
          action: { label: t('Undo'), run: async () => applyAdded(drawing.name, await api.restorePart(review.id, part.id)) },
        })
      } catch (e: any) {
        toast(t(e.message), { kind: 'fehler' })
      } finally {
        setSaving(false)
      }
    },
    [review, drawing, applyAdded, toast],
  )

  /** Store the part in the form: a new one, or the changes to one added before. */
  const savePart = useCallback(async () => {
    if (!review || !drawing || !draft) return
    if (Object.keys(partErrors(draft.values)).length) {
      setDraft({ ...draft, tried: true })
      return
    }
    setSaving(true)
    try {
      if (draft.id) {
        const list = await api.editPart(review.id, draft.id, { values: draft.values, place: draft.place })
        applyAdded(drawing.name, list)
        toast(t('Saved item {n}', { n: list.find((p) => p.id === draft.id)?.item ?? '' }))
      } else {
        const list = await api.addPart(review.id, { drawing: drawing.name, values: draft.values, place: draft.place })
        applyAdded(drawing.name, list)
        const part = list[list.length - 1]
        toast(t('Added item {n} to the part list', { n: part.item }), {
          action: { label: t('Undo'), run: async () => applyAdded(drawing.name, await api.removePart(review.id, part.id)) },
        })
      }
      setDraft(null)
    } catch (e: any) {
      toast(t(e.message), { kind: 'fehler' })
    } finally {
      setSaving(false)
    }
  }, [review, drawing, draft, applyAdded, toast])

  const openRow = useCallback(
    (pos: number) => {
      const byHand = added.find((p) => p.item === pos)
      if (byHand) return editAdded(byHand)
      setView('list')
      setFilter('all')
      window.setTimeout(() => select(pos), 0)
    },
    [select, added, editAdded],
  )

  // Rest the pointer on a row: after a moment, a preview shows how it was found.
  const startPeek = (pos: number, el: HTMLElement) => {
    setHover(pos)
    if (peekTimer.current) window.clearTimeout(peekTimer.current)
    if (pos === selected || mode !== 'view') return
    peekTimer.current = window.setTimeout(() => {
      if (selectedRef.current === pos || !el.isConnected) return
      const r = el.getBoundingClientRect()
      setPeek({ pos, top: r.top })
    }, HOVER_MS)
  }
  const endPeek = () => {
    setHover(null)
    if (peekTimer.current) window.clearTimeout(peekTimer.current)
    setPeek(null)
  }

  // Keyboard: the whole review can be done without the mouse.
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement
      if (el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.tagName === 'SELECT' || el.isContentEditable)) {
        if (e.key === 'Escape') {
          setMode('view')
          el.blur()
        }
        return
      }
      if (e.ctrlKey || e.metaKey || e.altKey || info || exporting || keys) return
      if (draft && view === 'final') {
        // The add-a-part form is open: only the sheet's own keys work, so a stray letter can't leave the form.
        if (e.key === 'Escape' && draft.picking) setDraft({ ...draft, picking: false })
        else if (e.key === 'f') canvas.current?.fit()
        else if (e.key === '+' || e.key === '=') canvas.current?.zoom(1.4)
        else if (e.key === '-') canvas.current?.zoom(1 / 1.4)
        return
      }
      const i = shown.findIndex((r) => r.Pos === selected)
      const k = e.key
      // A shortcut key must not also be typed into the field it opens.
      if (['c', 'e', 'r', 'n', 'z', 'f', 'i', 'a', 'g', '[', ']', '?', '+', '=', '-', 'j', 'k'].includes(k)) e.preventDefault()
      setPeek(null)
      if (k === 'ArrowDown' || k === 'j') {
        e.preventDefault()
        const n = shown[Math.min(shown.length - 1, i + 1)]
        if (n) select(n.Pos)
      } else if (k === 'ArrowUp' || k === 'k') {
        e.preventDefault()
        const n = shown[Math.max(0, i - 1)]
        if (n) select(n.Pos)
      } else if (k === 'n') {
        const n = nextOpen(rows, selected)
        if (n) select(n.Pos)
      } else if (k === 'c' && row && row.state.status === 'open') decide(row, 'confirm')
      else if (k === 'e' && row) setMode('edit')
      else if (k === 'r' && row && row.state.status !== 'rejected') setMode('reject')
      else if (k === 'Escape') mode !== 'view' ? setMode('view') : select(null)
      else if (k === 'z' && geometry && selected !== null) canvas.current?.focus(geometry.rows[String(selected)]?.focus ?? null)
      else if (k === 'f') canvas.current?.fit()
      else if (k === '+' || k === '=') canvas.current?.zoom(1.4)
      else if (k === '-') canvas.current?.zoom(1 / 1.4)
      else if (k === '[' && review) setIndex((x) => Math.max(0, x - 1))
      else if (k === ']' && review) setIndex((x) => Math.min(review.drawings.length - 1, x + 1))
      else if (k === 'g') view === 'final' ? setView('list') : finalCheck()
      else if (k === 'i') setInfo(true)
      else if (k === '?') setKeys(true)
      else if (k === 'a') document.querySelector<HTMLButtonElement>('.werkzeug button[aria-pressed]')?.click()
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [shown, selected, rows, row, decide, select, geometry, review, info, exporting, keys, mode, view, finalCheck, draft])

  // Resizable side panel.
  const resize = (e: React.PointerEvent) => {
    const start = e.clientX
    const w0 = panel
    let last = w0
    const move = (ev: PointerEvent) => {
      last = Math.max(380, Math.min(900, w0 - (ev.clientX - start)))
      setPanel(last)
    }
    const up = () => {
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
      try {
        localStorage.setItem('panelWidth', String(last))
      } catch {
        /* a convenience only */
      }
    }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
  }

  if (error) {
    return (
      <div className="leer-buehne"><div className="box"><p>{error}</p><a className="knopf" href="#/"><ArrowLeft size={16} /> {t('Start page')}</a></div></div>
    )
  }
  if (!review || !drawing) {
    return <div className="leer-buehne"><div className="box"><div className="lader" />{t('Opening the review…')}</div></div>
  }

  const p = review.progress
  const decided = p.rows - p.open
  const pct = (n: number) => `${p.rows ? (100 * n) / p.rows : 0}%`
  const peekRow = peek ? rows.find((r) => r.Pos === peek.pos) : null
  // Added parts close the whole list ("All"), under their own heading; the search finds them by name or number.
  const q = query.trim().toLowerCase()
  const addedShown = filter !== 'all' ? [] : added.filter((p) => !q || [p.item, p.values['Part name'], p.values['Part number'], p.values.Type, p.values.Dimensions, p.values['Length mm']].join(' ').toLowerCase().includes(q))
  const PEEK_H = 420

  return (
    <div className="arbeit">
      <div className="leiste">
        <Brand />
        <span className="trenner" />
        <input
          className="titel-feld"
          value={title}
          aria-label={t('Name of this review')}
          onChange={(e) => setTitle(e.target.value)}
          onBlur={() => title.trim() && title !== review.title && api.renameReview(review.id, title.trim()).then(() => setReview({ ...review, title: title.trim() }))}
          onKeyDown={(e) => e.key === 'Enter' && (e.target as HTMLInputElement).blur()}
        />
        <div className="fortschritt" title={`${p.confirmed} ${t('confirmed, ')}${p.corrected} ${t('corrected, ')}${p.rejected} ${t('rejected, ')}${p.open} ${t('not checked')}`}>
          <div className="balken" aria-hidden="true">
            <span className="b-gut" style={{ width: pct(p.confirmed) }} />
            <span className="b-korr" style={{ width: pct(p.corrected) }} />
            <span className="b-fehler" style={{ width: pct(p.rejected) }} />
          </div>
          <span className="small" style={{ whiteSpace: 'nowrap' }}><b>{decided}</b> {t('of')} {p.rows} {t('checked')}</span>
        </div>
        <div className="grow" />
        <button className="knopf flach icon" onClick={() => setKeys(true)} title={`${t('Keyboard')} (?)`} aria-label={t('Keyboard shortcuts')}><Keyboard size={17} /></button>
        <LangButton />
        <ThemeButton />
        {status?.user && <Person name={status.user} />}
        <button className="knopf primaer" onClick={() => setExporting(true)}><FileSpreadsheet size={16} /> {t('Export to Excel')}</button>
      </div>

      {review.drawings.length > 1 && (
        <nav className="reiter-leiste" aria-label={t('Drawings in this review')}>
          <button className="reiter" onClick={() => setIndex(Math.max(0, index - 1))} disabled={index === 0} aria-label={t('Previous drawing ([)')}><ChevronLeft size={16} /></button>
          {review.drawings.map((d, i) => {
            const done = d.rows.filter((r) => r.state.status === 'confirmed' || r.state.status === 'rejected').length
            const corr = d.rows.filter((r) => r.state.status === 'corrected').length
            return (
              <button key={d.name} className={`reiter ${i === index ? 'aktiv' : ''}`} onClick={() => setIndex(i)} title={`${d.name}: ${done + corr} ${t('of')} ${d.rows.length} ${t('checked')}`} aria-current={i === index ? 'page' : undefined}>
                <Ring done={done} corrected={corr} total={d.rows.length} />
                <span className="n">{d.name}</span>
                {d.model_note && <Box size={13} color="var(--warn)" aria-label={t('refers to a 3D model')} />}
              </button>
            )
          })}
          <button className="reiter" onClick={() => setIndex(Math.min(review.drawings.length - 1, index + 1))} disabled={index === review.drawings.length - 1} aria-label={t('Next drawing (])')}><ChevronRight size={16} /></button>
        </nav>
      )}

      <div className="haupt">
        <div className="buehne">
          {geometry ? (
            <DrawingCanvas
              ref={canvas}
              reviewId={review.id}
              index={index}
              page={0}
              geometry={geometry}
              rows={rows}
              selected={selected}
              hover={hover}
              onSelect={(pos) => (view === 'final' ? openRow(pos) : select(pos, false))}
              onHover={setHover}
              check={view === 'final'}
              added={added}
              draft={draft && view === 'final' ? { id: draft.id, item: draftItem, place: draft.place } : null}
              pick={view === 'final' && !!draft?.picking}
              onPick={(x, y) => setDraft((d) => (d ? { ...d, place: { page: 0, x: Math.round(x * 10) / 10, y: Math.round(y * 10) / 10 }, picking: false } : d))}
            />
          ) : (
            <div className="leer-buehne">
              <div className="box">
                {g?.status === 'no pdf' ? (
                  <>
                    <FileText size={30} />
                    <p><b>{t('The drawing’s PDF wasn’t found.')}</b><br />{t('The app looks for the very file that was read in the drawing folders. You can still check the rows on the right.')}</p>
                  </>
                ) : g?.status === 'failed' ? (
                  <p><b>{t('This drawing couldn’t be placed on the sheet.')}</b><br />{(g as { error?: string }).error}</p>
                ) : (
                  <>
                    <div className="lader" />
                    <p><b>{t('Placing the rows on the drawing…')}</b><br />{t('The first time a drawing is opened, its lines and text are read on this computer. This can take a minute; after that it opens at once.')}</p>
                  </>
                )}
              </div>
            </div>
          )}
        </div>
        <div className="trenngriff" onPointerDown={resize} role="separator" aria-orientation="vertical" aria-label={t('Resize the part list')} />
        <aside className="seite" style={{ width: panel }}>
          <div className="seite-kopf">
            <div className="row">
              <b className="grow" style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={drawing.name}>{drawing.name}</b>
              <button className="knopf klein" onClick={() => setInfo(true)} title={t('The drawing’s notes as printed, and how it was read (I)')}>
                <FileText size={14} /> {t('Drawing notes')} {drawing.notes.length > 0 && <span className="chip neutral" style={{ height: 18 }}>{drawing.notes.length}</span>}
              </button>
            </div>
            {drawing.model_note && (
              <div className="hinweis warn" style={{ padding: '6px 10px' }}>
                <Box size={15} />
                <div className="text small"><b>{t('Cross-check with the 3D model')}</b> {t('for every row: the drawing refers to one.')}</div>
              </div>
            )}
            {drawing.newer_run && (
              <div className="hinweis info" style={{ padding: '6px 10px', alignItems: 'center' }}>
                <Sparkles size={15} />
                <div className="text small grow"><b>{t('This drawing was read again.')}</b> {t('You are looking at the earlier reading.')}</div>
                <button className="knopf primaer klein" disabled={busy} onClick={openNewer}>{t('Open the new reading')}</button>
              </div>
            )}
            <div className="ansicht-wahl" role="tablist" aria-label={t('View')}>
              <button role="tab" aria-selected={view === 'list'} className={view === 'list' ? 'an' : ''} onClick={() => setView('list')}>{t('Part list')}</button>
              <button role="tab" aria-selected={view === 'cut'} className={view === 'cut' ? 'an' : ''} onClick={() => setView('cut')}>{t('Cut list')}</button>
              <button role="tab" aria-selected={view === 'final'} className={view === 'final' ? 'an' : ''} onClick={finalCheck} title={t('The whole sheet with every part of the list numbered on it: see at a glance whether anything is missing (G)')}>
                <ScanSearch size={14} /> {t('Final check')}
              </button>
            </div>
            {view === 'list' && <div className="segmente" role="tablist" aria-label={t('Which rows')}>
              {TABS.map(([f, label, tip]) => (
                <button key={f} role="tab" aria-selected={filter === f} className={filter === f ? 'an' : ''} onClick={() => setFilter(f)} title={t(tip)}>
                  {t(label)} <span className={`zahl ${f === 'check' && tally.check ? 'warn' : f === 'ok' && tally.ok ? 'gut' : ''}`}>{tally[f] + (f === 'all' ? added.length : 0)}</span>
                </button>
              ))}
            </div>}
            {view === 'list' && filter === 'ok' && tally.ok > 0 && (
              <div className="hinweis gut sammel">
                <MousePointer2 size={15} />
                <div className="text small grow">{t('The pipeline confirmed these from the drawing. Rest the pointer on a row to see how it was found.')}</div>
                <button className="knopf gut klein" disabled={busy} onClick={confirmAll}><CheckCheck size={15} /> {t('Confirm all {n}', { n: tally.ok })}</button>
              </div>
            )}
            {view === 'list' && <div className="suche">
              <Search size={15} />
              <input className="feld" placeholder={t('Search name, length, item…')} value={query} onChange={(e) => setQuery(e.target.value)} aria-label={t('Search rows')} />
            </div>}
          </div>
          {view === 'cut' && (
            <div className="zeilen">
              <CutList rows={cutRows} onPick={openRow} />
            </div>
          )}
          {view === 'final' && (
            <div className="zeilen">
              <FinalCheck
                rows={rows}
                geometry={geometry}
                geoStatus={g?.status ?? 'queued'}
                hover={hover}
                onHover={setHover}
                onShow={showPlaces}
                onOpen={openRow}
                onWhole={() => canvas.current?.fit()}
                onExport={() => setExporting(true)}
                added={added}
                draft={draft}
                setDraft={setDraft}
                draftItem={draftItem}
                saving={saving}
                onAdd={() => setDraft({ id: null, values: EMPTY_PART, place: null, picking: false, tried: false })}
                onSave={savePart}
                onEdit={editAdded}
                onRemove={removeAdded}
                onShowPlace={showPlace}
              />
            </div>
          )}
          {view === 'list' && <div className="zeilen" ref={list} role="listbox" aria-label={t('Part list')} onScroll={() => setPeek(null)}>
            {shown.length === 0 && addedShown.length === 0 && (
              <div className="leer-liste">
                {(filter === 'check' || filter === 'ok') && !query ? (
                  <>
                    <Sparkles size={26} />
                    <div><b>{filter === 'check' ? t('Nothing the pipeline was unsure of.') : t('Nothing left here.')}</b></div>
                    {filter === 'check' && tally.ok > 0 ? (
                      <button className="knopf primaer" style={{ marginTop: 12 }} onClick={() => setFilter('ok')}>{t('See the {n} rows that look right', { n: tally.ok })} <ChevronRight size={16} /></button>
                    ) : review.drawings.some((d, i) => i !== index && d.rows.some((r) => r.state.status === 'open')) ? (
                      <button className="knopf primaer" style={{ marginTop: 12 }} onClick={() => setIndex(review.drawings.findIndex((d, i) => i !== index && d.rows.some((r) => r.state.status === 'open')))}>
                        {t('Next drawing')} <ChevronRight size={16} />
                      </button>
                    ) : (
                      <div className="row" style={{ marginTop: 12, justifyContent: 'center' }}>
                        <button className="knopf primaer" onClick={finalCheck}><ScanSearch size={16} /> {t('Final check on the drawing')}</button>
                        <button className="knopf" onClick={() => setExporting(true)}><FileSpreadsheet size={16} /> {t('Export to Excel')}</button>
                      </div>
                    )}
                  </>
                ) : (
                  t('No rows match.')
                )}
              </div>
            )}
            {shown.map((r) => (
              <div key={r.Pos}>
                <button
                  className={`zeile ${r.Pos === selected ? 'gewaehlt' : ''} ${r.Pos === hover ? 'schwebt' : ''} ${r.state.status === 'rejected' ? 'verworfen' : ''}`}
                  onClick={() => select(r.Pos === selected ? null : r.Pos)}
                  onMouseEnter={(e) => startPeek(r.Pos, e.currentTarget)}
                  onMouseLeave={endPeek}
                  role="option"
                  aria-selected={r.Pos === selected}
                >
                  <StatusIcon row={r} />
                  <span className="pos">{r.Pos}</span>
                  <span className="nm">
                    {r.state.values['Part name'] || t('(no name)')}
                    {(r.Type !== 'profile' || r.state.values['Part number']) && (
                      <small>{[r.Type !== 'profile' ? typeName(r.Type) : '', r.state.values['Part number'] || ''].filter(Boolean).join(' · ')}</small>
                    )}
                  </span>
                  <span className="laenge" style={r.state.changed['Length mm'] ? { color: 'var(--korr)' } : undefined}>
                    {hasLength(r) && (
                      <>
                        {fmtLength(r)}
                        <span className="muted small"> mm</span>
                      </>
                    )}
                  </span>
                  <span className="menge" style={r.state.changed.Qty ? { color: 'var(--korr)' } : undefined} title={drawnCount(r) !== null ? t('Not printed. Counted on the drawing: at least {n}.', { n: drawnCount(r)! }) : undefined}>
                    {drawnCount(r) !== null ? <span className="muted">≥{drawnCount(r)}</span>
                      : total(r) && numeric(r.state.values.Qty) === null ? <span className="muted small">{t('in total')}</span>
                      : <>×{fmtNum(r.state.values.Qty)}</>}
                  </span>
                </button>
                {r.Pos === selected && row && (
                  <Inspector
                    queue={toCheck(row) ? { at: filterRows(rows, 'check', '').findIndex((x) => x.Pos === row.Pos) + 1, of: tally.check } : undefined}
                    row={row}
                    geo={geometry?.rows[String(row.Pos)]}
                    geoStatus={g?.status ?? 'queued'}
                    pieces={pieces(row.Pos)}
                    views={geometry?.views}
                    page={geometry?.pages[0]}
                    reviewId={review.id}
                    index={index}
                    mode={mode}
                    setMode={setMode}
                    onDecide={(action, changes, note) => decide(row, action, changes, note)}
                    onZoom={() => {
                      const f = geometry?.rows[String(row.Pos)]?.focus
                      if (f) canvas.current?.focus(f)
                    }}
                  />
                )}
              </div>
            ))}
            {addedShown.length > 0 && (
              <>
                <div className="zeilen-trenner"><UserPlus size={13} /> {t('Added by hand')}</div>
                {addedShown.map((p) => (
                  <button
                    key={p.id}
                    className={`zeile hand ${p.item === hover ? 'schwebt' : ''}`}
                    onClick={() => editAdded(p)}
                    onMouseEnter={() => setHover(p.item)}
                    onMouseLeave={() => setHover(null)}
                    title={t('Added by {who}. Not read from the drawing. Click to change it.', { who: p.by })}
                  >
                    <span className="st hand" role="img" aria-label={t('added by hand')}><UserPlus /></span>
                    <span className="pos">{p.item}</span>
                    <span className="nm">
                      {p.values['Part name']}
                      <small>{[typeName(String(p.values.Type || '')), p.values['Part number'] || '', t('added by hand')].filter(Boolean).join(' · ')}</small>
                    </span>
                    <span className="laenge">
                      {numeric(p.values['Length mm']) !== null && (
                        <>
                          {fmtNum(p.values['Length mm'])}
                          <span className="muted small"> mm</span>
                        </>
                      )}
                    </span>
                    <span className="menge">{numeric(p.values.Qty) !== null ? `×${fmtNum(p.values.Qty)}` : ''}</span>
                  </button>
                ))}
              </>
            )}
          </div>}
        </aside>
      </div>

      {peek && peekRow && (
        <div
          className="vorschau"
          role="tooltip"
          style={{ right: panel + 14, top: Math.max(64, Math.min(peek.top - 60, window.innerHeight - PEEK_H - 12)) }}
        >
          <div className="vorschau-kopf">
            <span className="pos-marke">{peekRow.Pos}</span>
            <b className="grow">{peekRow.state.values['Part name'] || t('(no name)')}</b>
            <span className="mono">{hasLength(peekRow) ? `${fmtLength(peekRow)} mm · ` : ''}{total(peekRow) && numeric(peekRow.state.values.Qty) === null ? t('in total') : `×${fmtNum(peekRow.state.values.Qty)}`}</span>
          </div>
          <HowFound
            key={peekRow.Pos}
            row={peekRow}
            geo={geometry?.rows[String(peekRow.Pos)]}
            geoStatus={g?.status ?? 'queued'}
            pieces={pieces(peekRow.Pos)}
            views={geometry?.views}
            page={geometry?.pages[0]}
            reviewId={review.id}
            index={index}
            width={440}
          />
        </div>
      )}

      {info && <DrawingInfo drawing={drawing} views={geometry?.views} onClose={() => setInfo(false)} />}
      {exporting && <ExportDialog review={review} onClose={() => setExporting(false)} />}
      {keys && <KeysDialog onClose={() => setKeys(false)} />}
    </div>
  )
}

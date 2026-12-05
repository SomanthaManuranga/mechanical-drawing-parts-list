import { Fragment, useEffect, useMemo, useRef, useState } from 'react'
import { AlertCircle, AlertTriangle, Check, ChevronDown, CircleCheck, Pencil, RotateCcw, Undo2, X } from 'lucide-react'
import HowFound from './HowFound'
import { t, useLang, typeName } from '../i18n'
import type { Editable, Row, RowGeometry } from '../types'
import { EDITABLE } from '../types'
import { drawnCount, fmt, fmtNum, lengthBasis, measured, numeric, parseNumber, qtyBasis, reasons, statusText, total, totalWorked, when, withViewNames, working } from '../logic'

export type Mode = 'view' | 'edit' | 'reject'
type Box = [number, number, number, number]

interface Props {
  row: Row
  geo: RowGeometry | undefined
  geoStatus: string
  pieces: Box[]
  views?: Record<string, string>
  page?: { width: number; height: number }
  reviewId: string
  index: number
  mode: Mode
  setMode: (m: Mode) => void
  onDecide: (action: string, changes?: Partial<Record<Editable, string | number | null>>, note?: string) => Promise<boolean>
  onZoom: () => void
  queue?: { at: number; of: number } // its place among the rows to check, shown one at a time
}

export function StatusIcon({ row }: { row: Row }) {
  const s = row.state.status
  const label = s === 'open' ? (row.Check === 'review' ? t('To check: the pipeline was not sure') : t('Looks right: the pipeline confirmed it')) : statusText(s)
  return (
    <span className={`st ${s} ${s === 'open' && row.Check !== 'review' ? 'ok' : ''}`} title={label} aria-label={label} role="img">
      {s === 'open' ? (row.Check === 'review' ? <AlertTriangle /> : <CircleCheck />) : s === 'confirmed' ? <Check /> : s === 'corrected' ? <Pencil /> : <X />}
    </span>
  )
}

export default function Inspector({ row, geo, geoStatus, pieces, views, page, reviewId, index, mode, setMode, onDecide, onZoom, queue }: Props) {
  const lang = useLang() // texts built in a memo are rebuilt when the language changes
  const v = row.state.values
  const [draft, setDraft] = useState<Record<Editable, string>>(() => toDraft(v))
  const [note, setNote] = useState('')
  const [saving, setSaving] = useState(false)
  useEffect(() => {
    setDraft(toDraft(row.state.values))
    setNote(mode === 'reject' ? '' : row.state.note || '')
  }, [row.Pos, row.Drawing, mode, row.state.values, row.state.note])

  const why = useMemo(() => reasons(row).filter((r) => r.level !== 'info'), [row, lang])
  // On Correct, put the cursor in the main value and bring the form into view.
  const card = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (mode === 'view') return
    const el = card.current?.querySelector<HTMLElement>(mode === 'edit' ? 'input.feld' : 'textarea')
    el?.focus({ preventScroll: true })
    if (el && 'select' in el) (el as HTMLInputElement).select()
    card.current?.querySelector('.aktionen')?.scrollIntoView({ block: 'end' })
    card.current?.querySelector(mode === 'edit' ? '.werte' : 'textarea')?.scrollIntoView({ block: 'nearest' })
  }, [mode])
  const errors: Partial<Record<Editable, string>> = {}
  for (const f of ['Length mm', 'Qty'] as Editable[]) {
    const n = parseNumber(draft[f])
    if (n !== null && Number.isNaN(n)) errors[f] = t('a number')
    if (f === 'Qty' && n !== null && !Number.isNaN(n) && !Number.isInteger(n)) errors[f] = t('a whole number')
  }
  const changes: Partial<Record<Editable, string | number | null>> = {}
  for (const f of EDITABLE) {
    const now = f === 'Length mm' || f === 'Qty' ? parseNumber(draft[f]) : draft[f].trim()
    const before = v[f] ?? (f === 'Length mm' || f === 'Qty' ? null : '')
    if (String(now ?? '') !== String(before ?? '')) changes[f] = now
  }

  const run = async (action: string, ch?: typeof changes, n?: string) => {
    setSaving(true)
    const ok = await onDecide(action, ch, n)
    setSaving(false)
    if (ok) setMode('view')
  }

  const profile = row.Type === 'profile'
  const field = (f: Editable, big = false) => {
    const change = row.state.changed[f]
    if (mode === 'edit') {
      return (
        <input
          className={`feld ${big ? 'mono' : ''} ${errors[f] ? 'fehlerhaft' : ''}`}
          value={draft[f]}
          onChange={(e) => setDraft({ ...draft, [f]: e.target.value })}
          aria-label={f}
          aria-invalid={!!errors[f]}
          title={errors[f] ? t('Enter {what}', { what: errors[f]! }) : undefined}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !Object.keys(errors).length) run(Object.keys(changes).length ? 'correct' : 'confirm', changes, note)
          }}
        />
      )
    }
    const shown = f === 'Length mm' || f === 'Qty' ? fmtNum(v[f]) : fmt(v[f])
    return (
      <span>
        <span className={`${big ? 'gross' : ''} ${change ? 'neu' : ''}`}>{shown}</span>
        {change && <span className="alt" title={t('As read from the drawing')}>{fmt(change.read)}</span>}
      </span>
    )
  }
  const sum = working(row)
  const marks = (geo?.plain ?? []).slice(1)

  return (
    <div className={`pruefer ${queue ? 'fokus' : ''}`} ref={card} onClick={(e) => e.stopPropagation()} role="region" aria-label={`${t('Item')} ${row.Pos}`}>
      {queue && queue.at > 0 && (
        <div className="fokus-kopf">
          <span>{t('{a} of {b} to check', { a: queue.at, b: queue.of })}</span>
          <span className="fokus-balken"><i style={{ width: `${(100 * (queue.at - 1)) / Math.max(1, queue.of)}%` }} /></span>
        </div>
      )}
      <div className="pruefer-kopf">
        <div className="grow">
          <h3>{v['Part name'] || t('(no name)')}</h3>
          {(v['Part number'] || !profile) && (
            <div className="sub">{[!profile ? typeName(row.Type) : '', v['Part number'] ? `${t('Part no.')} ${v['Part number']}` : ''].filter(Boolean).join(' · ')}</div>
          )}
        </div>
        <span className={`chip ${row.state.status === 'open' ? (row.Check === 'review' ? 'warn' : 'gut-hell') : row.state.status === 'confirmed' ? 'gut' : row.state.status === 'corrected' ? 'korr' : 'neutral'}`}>
          {row.state.status === 'open' ? (row.Check === 'review' ? t('To check') : t('Looks right')) : statusText(row.state.status)}
        </span>
      </div>

      {why.length > 0 && row.state.status === 'open' && (
        <ul className="gruende">
          {why.map((r, i) => (
            <li key={i} className={r.level}>
              {r.level === 'fehler' ? <AlertCircle /> : <AlertTriangle />}
              <span>{r.text}</span>
            </li>
          ))}
        </ul>
      )}

      {mode === 'view' && (
        <HowFound row={row} geo={geo} geoStatus={geoStatus} pieces={pieces} views={views} page={page} reviewId={reviewId} index={index} onZoom={onZoom} />
      )}

      <dl className={`werte ${mode === 'edit' ? 'bearbeiten' : 'kurz'}`}>
        {(profile || total(row)) && (
          <>
            <dt>{total(row) ? t('Total length') : t('Length')}</dt>
            <dd>
              {mode !== 'edit' && measured(row) && <span className="gross ungefaehr" title={t('Measured on the drawing, not printed')}>≈ </span>}
              {mode !== 'edit' && totalWorked(row) && <span className="gross ungefaehr" title={t('Worked out from the listed profiles, not printed')}>≈ </span>}
              {field('Length mm', true)}
              {mode !== 'edit' && numeric(v['Length mm']) !== null && <span className="einheit"> mm</span>}
              {mode !== 'edit' && sum && <div className="basis mono">= {sum}</div>}
              {mode !== 'edit' && measured(row) && <div className="basis gemessen">{t('Measured on the drawing, not printed')}</div>}
              {mode !== 'edit' && totalWorked(row) && <div className="basis gemessen">{t('Worked out from the listed profiles, not printed')}</div>}
            </dd>
          </>
        )}
        <dt>{t('Quantity')}</dt>
        <dd>
          {field('Qty', true)}
          {mode !== 'edit' && drawnCount(row) !== null && (
            <div className="vorschlag">
              <span>{t('Not printed. Counted on the drawing: at least {n}.', { n: drawnCount(row)! })}</span>
              <button className="knopf klein" disabled={saving} onClick={() => run('correct', { Qty: drawnCount(row)! }, `quantity taken from the drawn count (at least ${drawnCount(row)})`)}>
                {t('Use {n}', { n: drawnCount(row)! })}
              </button>
            </div>
          )}
        </dd>
        {(mode === 'edit' || v.Dimensions) && (
          <>
            <dt>{t('Dimensions')}</dt>
            <dd>{field('Dimensions')}</dd>
          </>
        )}
        {mode === 'edit' && (
          <>
            <dt>{t('Part name')}</dt>
            <dd>{field('Part name')}</dd>
            <dt>{t('Part number')}</dt>
            <dd>{field('Part number')}</dd>
          </>
        )}
      </dl>

      {(mode === 'edit' || mode === 'reject') && (
        <div className="pruefer-teil">
          <label className="beschriftung" htmlFor="note">{mode === 'reject' ? t('Why is this row wrong?') : t('Note (optional)')}</label>
          <textarea id="note" className="feld" value={note} onChange={(e) => setNote(e.target.value)} placeholder={mode === 'reject' ? t('e.g. not a separate piece: it is the gap between two arms') : t('e.g. checked against the section')} />
        </div>
      )}

      <div className="aktionen">
        {mode === 'view' && row.state.status === 'open' && (
          <>
            <button className="knopf gut" disabled={saving} onClick={() => run('confirm')}><Check size={16} /> {t('Confirm')} <kbd>C</kbd></button>
            <button className="knopf" disabled={saving} onClick={() => setMode('edit')}><Pencil size={15} /> {t('Correct')} <kbd>E</kbd></button>
            <button className="knopf gefahr" disabled={saving} onClick={() => setMode('reject')}><X size={16} /> {t('Reject')} <kbd>R</kbd></button>
          </>
        )}
        {mode === 'view' && row.state.status !== 'open' && (
          <>
            <button className="knopf" disabled={saving} onClick={() => setMode('edit')}><Pencil size={15} /> {t('Change')} <kbd>E</kbd></button>
            <button className="knopf" disabled={saving} onClick={() => run('reopen')} title={t('Back to not checked. The history is kept.')}><Undo2 size={15} /> {t('Undo decision')}</button>
            {Object.keys(row.state.changed).length > 0 && (
              <button
                className="knopf"
                disabled={saving}
                title={t('Put back the values as read from the drawing')}
                onClick={() => run('reopen', Object.fromEntries(Object.entries(row.state.changed).map(([f, c]) => [f, c!.read])) as typeof changes, 'restored the values as read')}
              >
                <RotateCcw size={15} /> {t('As read')}
              </button>
            )}
          </>
        )}
        {mode === 'edit' && (
          <>
            <button className="knopf primaer" disabled={saving || Object.keys(errors).length > 0} onClick={() => run(Object.keys(changes).length ? 'correct' : 'confirm', changes, note)}>
              <Check size={16} /> {Object.keys(changes).length ? t('Save and confirm') : t('Confirm as is')} <kbd>↵</kbd>
            </button>
            <button className="knopf" onClick={() => setMode('view')}>{t('Cancel')} <kbd>Esc</kbd></button>
          </>
        )}
        {mode === 'reject' && (
          <>
            <button className="knopf gefahr" disabled={saving || !note.trim()} onClick={() => run('reject', undefined, note)}><X size={16} /> {t('Reject row')}</button>
            <button className="knopf" onClick={() => setMode('view')}>{t('Cancel')} <kbd>Esc</kbd></button>
          </>
        )}
      </div>

      {mode === 'view' && (
        <details className="mehr">
          <summary><ChevronDown size={14} /> {t('Details')}</summary>
          <dl className="fakten">
            {(profile || total(row)) && <><dt>{t('Length')}</dt><dd>{lengthBasis(row) || '–'}</dd></>}
            <dt>{t('Quantity')}</dt>
            <dd>{qtyBasis(row, views) || '–'}</dd>
            {row.Explanation && <><dt>{t('Reading')}</dt><dd>{withViewNames(String(row.Explanation), views)}</dd></>}
            {row.Check === 'confirmed' && row['Check note'] && <><dt>{t('Pipeline check')}</dt><dd>{withViewNames(String(row['Check note']), views)}</dd></>}
            {marks.map((c, i) => (
              <Fragment key={i}>
                <dt>{i === 0 ? t('Marks') : ''}</dt>
                <dd>{c}</dd>
              </Fragment>
            ))}
          </dl>
          {row.state.history.length > 0 && (
            <ul className="verlauf">
              {row.state.history.map((e) => (
                <li key={e.id}>
                  {when(e.at)} · <b>{e.by}</b> {t(e.action === 'correct' ? 'corrected' : e.action === 'confirm' ? 'confirmed' : e.action === 'reject' ? 'rejected' : e.action === 'reopen' ? 'reopened' : 'noted')}
                  {Object.entries(e.changes || {}).map(([f, val]) => ` ${f}: ${fmt(e.read?.[f as Editable])} → ${fmt(val)}`).join(',')}
                  {e.note ? ` · “${e.note}”` : ''}
                </li>
              ))}
            </ul>
          )}
        </details>
      )}
    </div>
  )
}

function toDraft(v: Row['state']['values']): Record<Editable, string> {
  return Object.fromEntries(
    EDITABLE.map((f) => {
      let value = v[f]
      if (f === 'Length mm' || f === 'Qty') value = numeric(value) // a placeholder string is not a value to edit
      return [f, value === null || value === undefined ? '' : String(value)]
    }),
  ) as Record<Editable, string>
}

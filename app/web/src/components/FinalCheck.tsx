import { CircleHelp, FileSpreadsheet, MapPin, MapPinOff, Maximize, Pencil, Plus, Trash2, UserPlus } from 'lucide-react'
import { t, useLang, typeName } from '../i18n'
import { type AddedField, type AddedPart, type Geometry, PART_TYPES, type PartDraft, type Place, type Row } from '../types'
import { fmtLength, fmtNum, hasLength, numeric, partErrors, total, when } from '../logic'

interface Props {
  rows: Row[]
  geometry: Geometry | null
  geoStatus: string
  hover: number | null
  onHover: (pos: number | null) => void
  /** Bring the part's places into view on the drawing. */
  onShow: (pos: number) => void
  /** Open the part's row in the part list. */
  onOpen: (pos: number) => void
  onWhole: () => void
  onExport: () => void
  /** Parts a person added by hand, numbered on from the reading's last item. */
  added: AddedPart[]
  /** The add-a-part form, while it is open. */
  draft: PartDraft | null
  setDraft: (draft: PartDraft | null) => void
  /** The item number the part in the form has, or will get. */
  draftItem: number
  saving: boolean
  onAdd: () => void
  onSave: () => void
  onEdit: (part: AddedPart) => void
  onRemove: (part: AddedPart) => void
  onShowPlace: (place: Place) => void
}

/** The last look before the export: the whole sheet with every part of the list numbered on it. What is drawn or
 *  named on the sheet and wears no number is not in the list. The app can't see what the reader missed; a person can,
 *  and adds it here by hand. */
export default function FinalCheck(props: Props) {
  const { rows, geometry, geoStatus, hover, onHover, onShow, onOpen, onWhole, onExport, added, draft, setDraft, draftItem, saving, onAdd, onSave, onEdit, onRemove, onShowPlace } = props
  useLang()
  const places = new Map<number, number>()
  for (const o of geometry?.overview ?? []) places.set(o.pos, (places.get(o.pos) ?? 0) + 1)
  const marked = rows.filter((r) => places.has(r.Pos))
  const unmarked = rows.filter((r) => !places.has(r.Pos))
  const open = rows.filter((r) => r.state.status === 'open').length

  const line = (r: Row) => {
    const st = r.state.status
    const n = places.get(r.Pos) ?? 0
    const qty = total(r) && numeric(r.state.values.Qty) === null ? t('in total') : `×${fmtNum(r.state.values.Qty)}`
    return (
      <div
        key={r.Pos}
        className={`fc-zeile ${hover === r.Pos ? 'schwebt' : ''}`}
        onMouseEnter={() => onHover(r.Pos)}
        onMouseLeave={() => onHover(null)}
      >
        <button className="fc-haupt" onClick={() => (n ? onShow(r.Pos) : onOpen(r.Pos))} title={n ? t('Show it on the drawing') : t('Open its row')}>
          <span className={`fc-nr ${st === 'rejected' ? 'verworfen' : st === 'open' ? '' : 'erledigt'} ${n ? '' : 'ohne'}`}>{r.Pos}</span>
          <span className="nm">
            {r.state.values['Part name'] || t('(no name)')}
            <small>
              {[hasLength(r) ? `${fmtLength(r)} mm` : '', qty, n === 0 ? '' : n === 1 ? t('1 place on the drawing') : t('{n} places on the drawing', { n })].filter(Boolean).join(' · ')}
            </small>
          </span>
        </button>
        <span className={`chip ${st === 'open' ? 'warn' : st === 'rejected' ? 'neutral' : 'gut'}`}>
          {st === 'open' ? t('not checked yet') : st === 'rejected' ? t('rejected (legend)') : t('checked (legend)')}
        </span>
        <button className="knopf flach klein" onClick={() => onOpen(r.Pos)}>{t('Open row')}</button>
      </div>
    )
  }

  const addedLine = (p: AddedPart) => {
    const v = p.values
    const changing = draft?.id === p.id
    return (
      <div
        key={p.id}
        className={`fc-zeile ${hover === p.item ? 'schwebt' : ''} ${changing ? 'offen' : ''}`}
        onMouseEnter={() => onHover(p.item)}
        onMouseLeave={() => onHover(null)}
      >
        <button className="fc-haupt" onClick={() => (p.place ? onShowPlace(p.place) : onEdit(p))} title={p.place ? t('Show it on the drawing') : t('Not marked on the drawing. Click to change the part.')}>
          <span className={`fc-nr hand ${p.place ? '' : 'ohne'}`}>{p.item}</span>
          <span className="nm">
            {v['Part name']}
            <small>
              {[
                numeric(v['Length mm']) !== null ? `${fmtNum(v['Length mm'])} mm` : '',
                numeric(v.Qty) !== null ? `×${fmtNum(v.Qty)}` : '',
                typeName(v.Type),
                v['Part number'] || '',
                t('added by {who}, {when}', { who: p.by, when: when(p.at) }),
              ].filter(Boolean).join(' · ')}
            </small>
          </span>
        </button>
        <button className="knopf flach klein" onClick={() => onEdit(p)} disabled={saving || changing}><Pencil size={13} /> {t('Change')}</button>
        <button className="knopf flach klein icon" onClick={() => onRemove(p)} disabled={saving} title={t('Remove this part')} aria-label={t('Remove item {n}', { n: p.item })}><Trash2 size={14} /></button>
      </div>
    )
  }

  return (
    <div className="fc">
      <div className={`fc-zahlen ${added.length ? 'vier' : ''}`}>
        <div><b>{rows.length + added.length}</b><span>{t('parts in the list')}</span></div>
        <div><b>{geometry ? marked.length : '–'}</b><span>{t('numbered on the drawing')}</span></div>
        <div className={geometry && unmarked.length ? 'warn' : ''}><b>{geometry ? unmarked.length : '–'}</b><span>{t('not on the drawing')}</span></div>
        {added.length > 0 && <div className="hand"><b>{added.length}</b><span>{t('added by hand')}</span></div>}
      </div>

      <div className="hinweis info">
        <CircleHelp size={16} />
        <div className="text small">
          <b>{t('Is anything missing?')}</b>{' '}
          {t('Every part of the list wears its item number where the app found it on the drawing. A part drawn in several views may be numbered in only some of them. Look over the whole sheet: a part, a label or a table line that has no number anywhere is not in the part list.')}
        </div>
      </div>

      {draft ? (
        <PartForm draft={draft} setDraft={setDraft} item={draftItem} canMark={!!geometry} saving={saving} onSave={onSave} />
      ) : (
        <div className="fc-neu">
          <button className="knopf klein" onClick={onAdd}><Plus size={14} /> {t('Add a missing part')}</button>
          <span className="small muted">{t('For a part the reading missed. It is kept apart from the reading, with your name.')}</span>
        </div>
      )}

      {added.length > 0 && (
        <section>
          <h3><UserPlus size={15} color="var(--korr)" /> {t('Added by hand')} <span className="zahl">{added.length}</span></h3>
          <p className="small muted">{t('Not read from the drawing: a person added these. In the Excel file they are filled violet.')}</p>
          {added.map(addedLine)}
        </section>
      )}

      {!geometry && (
        <p className="small muted">
          {geoStatus === 'no pdf' ? t('The drawing’s PDF wasn’t found, so the parts can’t be numbered on it. The list below is complete all the same.') : t('Placing the rows on the drawing…')}
        </p>
      )}

      {geometry && unmarked.length > 0 && (
        <section>
          <h3><MapPinOff size={15} /> {t('In the list, but not on the drawing')} <span className="zahl">{unmarked.length}</span></h3>
          <p className="small muted">{t('The app could not find a place for these on the sheet, for example a part that only a note names. Check them by their row.')}</p>
          {unmarked.map(line)}
        </section>
      )}

      <section>
        <h3>{geometry ? t('Numbered on the drawing') : t('Part list')} <span className="zahl">{(geometry ? marked : rows).length}</span></h3>
        {(geometry ? marked : rows).map(line)}
      </section>

      <div className="fc-fuss">
        <span className="small muted grow">
          {open ? t('{n} of {m} rows are not checked yet.', { n: open, m: rows.length }) : t('Every row of this drawing is decided.')}
        </span>
        <button className="knopf klein" onClick={onWhole}><Maximize size={14} /> {t('Whole sheet')}</button>
        <button className={`knopf klein ${open ? '' : 'primaer'}`} onClick={onExport}><FileSpreadsheet size={14} /> {t('Export to Excel')}</button>
      </div>
    </div>
  )
}

/** An id has no spaces: a described-by list is split on them. */
const fieldId = (f: AddedField) => `neu-${f.replace(/ /g, '-')}`

const LABELS: Record<AddedField, string> = {
  'Part name': 'Part name',
  'Part number': 'Part number',
  Type: 'Kind of part',
  Dimensions: 'Dimensions',
  'Length mm': 'Length mm',
  Qty: 'Quantity',
}

interface FormProps {
  draft: PartDraft
  setDraft: (draft: PartDraft | null) => void
  item: number
  canMark: boolean
  saving: boolean
  onSave: () => void
}

/** What a person fills in for a part the reader missed. Nothing is filled in for them: what the drawing doesn't say
 *  stays empty. */
function PartForm({ draft, setDraft, item, canMark, saving, onSave }: FormProps) {
  const errors = draft.tried ? partErrors(draft.values) : {}
  const set = (f: AddedField, value: string) => setDraft({ ...draft, values: { ...draft.values, [f]: value } })
  const wrong = (f: AddedField) => errors[f] && <span className="fc-fehler" id={`${fieldId(f)}-fehler`} role="alert">{t(errors[f]!)}</span>
  const input = (f: AddedField, opts: { wide?: boolean; mono?: boolean; hint?: string; focus?: boolean } = {}) => (
    <div className={opts.wide ? 'breit' : ''}>
      <label className="beschriftung" htmlFor={fieldId(f)}>{t(LABELS[f])}{f === 'Part name' && ' *'}</label>
      <input
        id={fieldId(f)}
        className={`feld ${opts.mono ? 'mono' : ''} ${errors[f] ? 'fehlerhaft' : ''}`}
        value={draft.values[f]}
        onChange={(e) => set(f, e.target.value)}
        placeholder={opts.hint ? t(opts.hint) : undefined}
        aria-invalid={!!errors[f]}
        aria-describedby={errors[f] ? `${fieldId(f)}-fehler` : undefined}
        autoFocus={opts.focus}
        autoComplete="off"
        inputMode={opts.mono ? 'decimal' : undefined}
      />
      {wrong(f)}
    </div>
  )
  return (
    <form
      className="fc-form"
      aria-label={draft.id ? t('Change the added part') : t('Add a missing part')}
      onSubmit={(e) => {
        e.preventDefault()
        onSave()
      }}
    >
      <h3><span className="fc-nr hand">{item}</span> {draft.id ? t('Change the added part') : t('Add a missing part')}</h3>
      <p className="small muted">{t('Write what the drawing shows. Leave empty what it does not say.')}</p>
      <div className="fc-felder">
        {input('Part name', { wide: true, focus: !draft.id })}
        <div>
          <label className="beschriftung" htmlFor="neu-Type">{t(LABELS.Type)} *</label>
          <select id="neu-Type" className={`feld ${errors.Type ? 'fehlerhaft' : ''}`} value={draft.values.Type} onChange={(e) => set('Type', e.target.value)} aria-invalid={!!errors.Type} aria-describedby={errors.Type ? 'neu-Type-fehler' : undefined}>
            <option value="">{t('Choose…')}</option>
            {PART_TYPES.map((type) => <option key={type} value={type}>{typeName(type)}</option>)}
          </select>
          {wrong('Type')}
        </div>
        {input('Part number')}
        {input('Dimensions', { hint: 'for example 40x40' })}
        {input('Length mm', { mono: true })}
        {input('Qty', { mono: true })}
      </div>

      <div className={`fc-ort ${draft.picking ? 'waehlt' : ''}`}>
        <MapPin size={15} />
        {draft.picking ? (
          <>
            <span className="grow"><b>{t('Now click its place on the drawing.')}</b></span>
            <button type="button" className="knopf flach klein" onClick={() => setDraft({ ...draft, picking: false })}>{t('Cancel')}</button>
          </>
        ) : draft.place ? (
          <>
            <span className="grow">{t('Marked on the drawing: it wears number {n} there.', { n: item })}</span>
            <button type="button" className="knopf flach klein" onClick={() => setDraft({ ...draft, picking: true })}>{t('Move')}</button>
            <button type="button" className="knopf flach klein" onClick={() => setDraft({ ...draft, place: null })}>{t('Take off')}</button>
          </>
        ) : (
          <>
            <span className="grow">{canMark ? t('Mark where it is on the drawing, so its number shows there (optional).') : t('The drawing is not shown, so the part can’t be marked on it.')}</span>
            <button type="button" className="knopf klein" disabled={!canMark} onClick={() => setDraft({ ...draft, picking: true })}>{t('Mark on the drawing')}</button>
          </>
        )}
      </div>

      <div className="row">
        <button type="submit" className="knopf primaer klein" disabled={saving}>{draft.id ? t('Save changes') : t('Add to the part list')}</button>
        <button type="button" className="knopf klein" onClick={() => setDraft(null)} disabled={saving}>{t('Cancel')}</button>
        <span className="small muted grow" style={{ textAlign: 'right' }}>{t('Kept apart from the reading, with your name and the time.')}</span>
      </div>
    </form>
  )
}

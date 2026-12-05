import { useEffect } from 'react'
import { AlertTriangle, Box, Download, FileSpreadsheet, FileText, Keyboard, UserPlus, X } from 'lucide-react'
import { api } from '../api'
import { t, topicNames, useLang } from '../i18n'
import { Dialog } from './common'
import type { Drawing, Review } from '../types'
import { withViewNames } from '../logic'

/** Everything about the drawing that isn't a row: notes as printed with their translation, the 3D-model note, how it's built. */
export function DrawingInfo({ drawing, views, onClose }: { drawing: Drawing; views?: Record<string, string>; onClose: () => void }) {
  useLang()
  useEffect(() => {
    const key = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [onClose])
  return (
    <>
      <div className="schublade-hg" onClick={onClose} />
      <aside className="schublade" role="dialog" aria-modal="true" aria-label={t('About this drawing')}>
        <header>
          <FileText size={18} color="var(--marke-dunkel)" />
          <h2 className="grow" style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{drawing.name}</h2>
          <button className="knopf flach icon klein" onClick={onClose} aria-label={t('Close')}><X size={16} /></button>
        </header>
        <div className="inhalt">
          {drawing.model_note && (
            <div className="hinweis warn" style={{ marginBottom: 10 }}>
              <Box size={16} />
              <div className="text"><b>{t('Cross-check with the 3D model')}.</b> {drawing.model_note.split('The sheet says: ')[1] ? <>{t('The sheet says:')} <i>{drawing.model_note.split('The sheet says: ')[1]}</i></> : drawing.model_note}</div>
            </div>
          )}
          {drawing.newer_run && (
            <div className="hinweis info" style={{ marginBottom: 10 }}>
              <AlertTriangle size={16} />
              <div className="text">{t('A newer reading of this drawing exists ({run}). This review stays on the reading it was opened at, so your decisions keep matching their rows. Start a new review to use the newer one.', { run: drawing.newer_run })}</div>
            </div>
          )}

          <h3>{t('Notes on the sheet ({n})', { n: drawing.notes.length })}</h3>
          {drawing.notes.length === 0 && <p className="muted small">{t('No notes were found on this sheet.')}</p>}
          {drawing.notes.map((n, i) => (
            <div className="notiz" key={i}>
              <div className="gedruckt">{n.Note}</div>
              {n['In English'] && n['In English'].trim() !== n.Note.trim() && <div className="englisch">{n['In English']}</div>}
              {!n['In English'] && drawing.read_by === 'rules' && <div className="englisch muted">{t('No English yet: the rules do not translate.')}</div>}
              {(n.About || n.Pages) && (
                <div className="ueber small muted">
                  {n.About && <span className="chip neutral" style={{ marginRight: 6 }}>{topicNames(n.About)}</span>}
                  {n.Pages && t('page {p}', { p: n.Pages })}
                </div>
              )}
            </div>
          ))}

          {drawing.structure && (
            <>
              <h3>{t('How it’s built')}</h3>
              <p style={{ whiteSpace: 'pre-wrap', fontSize: 13 }}>{withViewNames(drawing.structure, views)}</p>
            </>
          )}
          {drawing.open_questions.length > 0 && (
            <>
              <h3>{t('Open questions ({n})', { n: drawing.open_questions.length })}</h3>
              <ul style={{ paddingLeft: 18, fontSize: 13 }}>
                {drawing.open_questions.map((q, i) => <li key={i} style={{ marginBottom: 6 }}>{withViewNames(q, views)}</li>)}
              </ul>
            </>
          )}
          {drawing.rejected_by_validator.length > 0 && (
            <>
              <h3>{t('Rejected by the validator ({n})', { n: drawing.rejected_by_validator.length })}</h3>
              <p className="small muted">{t('Values the reader proposed that the sheet doesn’t support. They are not in the part list.')}</p>
              <ul style={{ paddingLeft: 18, fontSize: 13 }}>
                {drawing.rejected_by_validator.map((r, i) => (
                  <li key={i}>{r['Part name']} {r['Length mm'] ? `· ${r['Length mm']} mm` : ''} {r['Check note'] ? `· ${r['Check note']}` : ''}</li>
                ))}
              </ul>
            </>
          )}
          {(drawing.unconfirmed?.length ?? 0) > 0 && (
            <>
              <h3>{t('Lengths the rules measured but could not name ({n})', { n: drawing.unconfirmed!.length })}</h3>
              <p className="small muted">{t('Possible pieces, not in the part list. If one is a real piece, it is missing from the list.')}</p>
              <ul style={{ paddingLeft: 18, fontSize: 13 }}>
                {drawing.unconfirmed!.slice(0, 30).map((u, i) => (
                  <li key={i}>{u['Length mm']} mm{u.Dimensions ? ` · ${u.Dimensions}` : ''}{u.Views ? ` · ${t('in {view}', { view: withViewNames(u.Views, views) })}` : ''}</li>
                ))}
              </ul>
            </>
          )}
          <h3>{t('Reading')}</h3>
          <dl className="fakten">
            <dt>{t('Read by')}</dt><dd>{drawing.read_by === 'rules' ? t('the company rules, on this computer') : drawing.read_by === 'agent' ? t('a Claude Code agent') : t('the Anthropic API')}</dd>
            <dt>{t('Method')}</dt><dd>{drawing.method}</dd>
            <dt>{t('Run')}</dt><dd className="mono">{drawing.run}</dd>
            {drawing.scale && (<><dt>{t('Scale')}</dt><dd>{drawing.scale}</dd></>)}
            <dt>PDF</dt><dd className="mono" style={{ wordBreak: 'break-all' }}>{drawing.pdf || t('not found')}{drawing.pdf_matched_by === 'name' ? ` ${t('(matched by name only)')}` : ''}</dd>
          </dl>
        </div>
      </aside>
    </>
  )
}

export function ExportDialog({ review, onClose }: { review: Review; onClose: () => void }) {
  useLang()
  const p = review.progress
  const byHand = review.drawings.reduce((n, d) => n + (d.added?.length ?? 0), 0)
  return (
    <Dialog
      title={t('Export the part list to Excel')}
      icon={<FileSpreadsheet size={20} color="var(--gut)" />}
      onClose={onClose}
      footer={
        <>
          <button className="knopf" onClick={onClose}>{t('Cancel')}</button>
          <a className="knopf primaer" href={api.exportUrl(review.id)} download onClick={() => window.setTimeout(onClose, 300)}>
            <Download size={16} /> {t('Download Excel')}
          </a>
        </>
      }
    >
      <div className="zahlen">
        <div><b style={{ color: 'var(--gut)' }}>{p.confirmed}</b><span>{t('confirmed')}</span></div>
        <div><b style={{ color: 'var(--korr)' }}>{p.corrected}</b><span>{t('corrected')}</span></div>
        <div><b style={{ color: 'var(--tinte-blass)' }}>{p.rejected}</b><span>{t('rejected')}</span></div>
        <div><b style={{ color: p.open ? 'var(--warn)' : undefined }}>{p.open}</b><span>{t('not checked')}</span></div>
      </div>
      {p.open > 0 ? (
        <div className="hinweis warn">
          <AlertTriangle size={16} />
          <div className="text">{t('{n} row(s) are not checked yet. You can export now: those rows are filled amber, and the sheet says how many.', { n: p.open })}</div>
        </div>
      ) : (
        <div className="hinweis gut"><FileSpreadsheet size={16} /><div className="text">{t('Every row is checked.')}</div></div>
      )}
      {byHand > 0 && (
        <div className="hinweis hand">
          <UserPlus size={16} />
          <div className="text">{byHand === 1 ? t('1 part was added by hand. It follows the read rows, filled violet, with who added it in its comment.') : t('{n} parts were added by hand. They follow the read rows, filled violet, with who added them in the comment.', { n: byHand })}</div>
        </div>
      )}
      <p className="small muted" style={{ marginBottom: 0 }}>
        {t('One sheet per drawing with the columns Item, Part name, Part number, Type, Dimensions, Length mm and Quantity. Rejected rows are left out. A value you changed is filled teal, with the value as read in its comment.')}
      </p>
    </Dialog>
  )
}

export function KeysDialog({ onClose }: { onClose: () => void }) {
  useLang()
  const keys: [string, string][] = [
    ['↓ / J', t('next row')],
    ['↑ / K', t('previous row')],
    ['N', t('next row not checked')],
    ['C', t('confirm the row as read')],
    ['E', t('correct the row')],
    ['R', t('reject the row')],
    ['Esc', t('cancel editing, or back to the whole sheet')],
    ['Z', t('zoom the drawing to the row')],
    ['F', t('whole sheet')],
    ['+ / −', t('zoom in / out')],
    ['A', t('show or hide every listed piece on the drawing')],
    ['G', t('final check: every part numbered on the whole sheet')],
    ['[ / ]', t('previous / next drawing')],
    ['I', t('the drawing notes')],
  ]
  return (
    <Dialog title={t('Keyboard')} icon={<Keyboard size={20} />} onClose={onClose}>
      <div className="tasten">
        {keys.map(([k, text]) => (
          <div key={k} style={{ display: 'contents' }}>
            <span>{k.split(' / ').map((x, i) => <span key={i}>{i > 0 && ' / '}<kbd>{x}</kbd></span>)}</span>
            <span>{text}</span>
          </div>
        ))}
      </div>
    </Dialog>
  )
}

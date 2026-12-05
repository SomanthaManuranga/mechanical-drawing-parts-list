import { Fragment, useEffect, useMemo, useState } from 'react'
import { ChevronDown, ChevronRight, CircleHelp, FileUp, FolderOpen, History, MoreHorizontal, Pencil, Plus, Trash2, Upload } from 'lucide-react'
import { api } from '../api'
import { useApp } from '../App'
import { Brand, Dialog, LangButton, ThemeButton } from '../components/common'
import Tour, { tourSeen } from '../components/Tour'
import ReadDrawing from '../components/ReadDrawing'
import { t, useLang } from '../i18n'
import type { ReviewSummary, Source, SourceDrawing } from '../types'
import { when } from '../logic'

export default function StartPage() {
  useLang()
  const { status, setUser, toast, go } = useApp()
  const [sources, setSources] = useState<Source[]>([])
  const [reviews, setReviews] = useState<ReviewSummary[]>([])
  const [open, setOpen] = useState<string | null>(null)
  const [drawings, setDrawings] = useState<SourceDrawing[]>([])
  const [chosen, setChosen] = useState<Set<string>>(new Set())
  const [newPath, setNewPath] = useState('')
  const [busy, setBusy] = useState(false)
  const [name, setName] = useState('')
  const [shelf, setShelf] = useState<'all' | 'open' | 'done'>('all')
  const [shown, setShown] = useState<Record<string, boolean>>({})
  const [menu, setMenu] = useState<string | null>(null)
  const [renaming, setRenaming] = useState<{ id: string; title: string } | null>(null)
  const [removing, setRemoving] = useState<ReviewSummary | null>(null)
  const [dropping, setDropping] = useState(false)
  const [dropped, setDropped] = useState<{ file: File; n: number } | null>(null)
  const [tour, setTour] = useState(() => !tourSeen())

  // A PDF dropped anywhere on this page is read, not only one dropped on the small field.
  useEffect(() => {
    const files = (e: DragEvent) => !!e.dataTransfer && Array.from(e.dataTransfer.types).includes('Files')
    const over = (e: DragEvent) => {
      if (!files(e)) return
      e.preventDefault()
      setDropping(true)
    }
    const leave = (e: DragEvent) => {
      if (!e.relatedTarget) setDropping(false)
    }
    const drop = (e: DragEvent) => {
      if (!files(e)) return
      e.preventDefault()
      setDropping(false)
      const file = e.dataTransfer!.files[0]
      if (!file) return
      setDropped({ file, n: Date.now() })
      document.getElementById('neu-lesen')?.scrollIntoView({ behavior: 'smooth', block: 'center' })
    }
    window.addEventListener('dragover', over)
    window.addEventListener('dragleave', leave)
    window.addEventListener('drop', drop)
    return () => {
      window.removeEventListener('dragover', over)
      window.removeEventListener('dragleave', leave)
      window.removeEventListener('drop', drop)
    }
  }, [])

  // The card menu closes on a click anywhere else, or Esc.
  useEffect(() => {
    if (!menu) return
    const close = () => setMenu(null)
    const key = (e: KeyboardEvent) => e.key === 'Escape' && setMenu(null)
    window.addEventListener('click', close)
    window.addEventListener('keydown', key)
    return () => {
      window.removeEventListener('click', close)
      window.removeEventListener('keydown', key)
    }
  }, [menu])

  const rename = async () => {
    if (!renaming || !renaming.title.trim()) return
    try {
      await api.renameReview(renaming.id, renaming.title.trim())
      setRenaming(null)
      refresh()
    } catch (e: any) {
      toast(e.message, { kind: 'fehler' })
    }
  }
  const remove = async () => {
    if (!removing) return
    const gone = removing
    setRemoving(null)
    try {
      await api.removeReview(gone.id)
      refresh()
      toast(t('Removed "{name}" from the list', { name: nameOf(gone) }), {
        action: { label: t('Undo'), run: async () => { await api.restoreReview(gone.id); refresh() } },
      })
    } catch (e: any) {
      toast(e.message, { kind: 'fehler' })
    }
  }
  /** A results folder by a name a person would give it; where it lies shows on resting the pointer. */
  const folderName = (s: Source) => {
    if (!s.name.includes(' / ')) return t(s.name)
    const last = s.name.split(' / ').pop()!.replace(/[_-]+/g, ' ').trim()
    return (last.charAt(0).toUpperCase() + last.slice(1)).replace(/\bapi\b/i, 'API')
  }

  const refresh = () => {
    api.sources().then(setSources).catch((e) => toast(e.message, { kind: 'fehler' }))
    api.reviews().then(setReviews).catch(() => setReviews([]))
  }
  useEffect(() => {
    if (status) refresh()
  }, [status?.version]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => setName(status?.user || ''), [status?.user])

  const openSource = async (path: string) => {
    if (open === path) return
    setOpen(path)
    setDrawings([])
    try {
      const list = await api.sourceDrawings(path)
      setDrawings(list)
      setChosen(new Set(list.map((d) => d.name)))
    } catch (e: any) {
      toast(e.message, { kind: 'fehler' })
    }
  }

  const start = async (source: string, names: string[]) => {
    setBusy(true)
    try {
      const id = await api.createReview(source, names)
      go(`#/review/${id}`)
    } catch (e: any) {
      toast(e.message, { kind: 'fehler' })
    } finally {
      setBusy(false)
    }
  }

  const addSource = async () => {
    try {
      const s = await api.addSource(newPath)
      setNewPath('')
      refresh()
      openSource(s.path)
    } catch (e: any) {
      toast(e.message, { kind: 'fehler' })
    }
  }

  // One card per drawing: a drawing read or opened again keeps its earlier reviews, tucked under the newest one.
  // Each filter groups only what it shows, so a finished review is never hidden under a newer unfinished one.
  const finished = (r: ReviewSummary) => !!r.rows && r.decided >= r.rows
  const byFilter = useMemo(() => {
    const group = (list: ReviewSummary[]) => {
      const lead: ReviewSummary[] = []
      const earlier: Record<string, ReviewSummary[]> = {}
      const first = new Map<string, string>()
      for (const r of [...list].sort((x, y) => (y.created || '').localeCompare(x.created || ''))) {
        const key = r.drawings === 1 ? `${r.source}|${r.title}` : ''
        const head = key ? first.get(key) : undefined
        if (head) (earlier[head] ||= []).push(r)
        else {
          lead.push(r)
          if (key) first.set(key, r.id)
        }
      }
      return { lead, earlier }
    }
    return { all: group(reviews), open: group(reviews.filter((r) => !finished(r))), done: group(reviews.filter(finished)) }
  }, [reviews])
  const shelves = byFilter[shelf]
  const card = (r: ReviewSummary, old = false) => {
    const total = r.rows || 0
    const done = finished(r)
    return (
      <button className={`kachel ${done ? 'fertig' : r.decided ? 'laeuft' : ''} ${old ? 'frueher' : ''}`} onClick={() => go(`#/review/${r.id}`)} title={nameOf(r)}>
        <div className="vorschaubild">
          <img src={api.pageUrl(r.id, 0, 0, 400)} alt="" loading="lazy" onError={(e) => ((e.target as HTMLImageElement).style.visibility = 'hidden')} />
          {r.drawings > 1 && r.title !== `${r.drawings} drawings` && <span className="chip neutral">{t('{n} drawings', { n: r.drawings })}</span>}
          {old && <span className="chip neutral">{t('Earlier review')}</span>}
        </div>
        <div className="name">{nameOf(r)}</div>
        <div className="mini-balken"><span style={{ width: `${total ? Math.min(100, (100 * r.decided) / total) : 0}%` }} /></div>
        <div className="meta">
          {done ? t('Finished') : r.decided ? t('{n} of {m} checked', { n: r.decided, m: total }) : t('Not started')} · {when(r.updated)}
        </div>
      </button>
    )
  }

  /** A review's name; the automatic "9 drawings" of an unnamed review follows the app's language. */
  const nameOf = (r: ReviewSummary) => (r.title === `${r.drawings} drawings` ? t('{n} drawings', { n: r.drawings }) : r.title)

  const tools = (r: ReviewSummary) => (
    <>
      <button
        className={`kachel-menue ${menu === r.id ? 'offen' : ''}`}
        aria-label={t('Rename or remove "{name}"', { name: nameOf(r) })}
        aria-haspopup="menu"
        aria-expanded={menu === r.id}
        onClick={(e) => {
          e.stopPropagation()
          setMenu(menu === r.id ? null : r.id)
        }}
      >
        <MoreHorizontal size={16} />
      </button>
      {menu === r.id && (
        <div className="menue" role="menu">
          <button role="menuitem" onClick={() => setRenaming({ id: r.id, title: r.title })}><Pencil size={14} /> {t('Rename')}</button>
          <button role="menuitem" onClick={() => setRemoving(r)}><Trash2 size={14} /> {t('Remove from the list')}</button>
        </div>
      )}
    </>
  )

  const initials = (name || '?').split(/[\s._-]+/).filter(Boolean).slice(0, 2).map((w) => w[0]!.toUpperCase()).join('')

  return (
    <div style={{ minHeight: '100%' }}>
      <div className="leiste">
        <Brand />
        <div className="grow" />
        <button className="knopf flach klein" onClick={() => setTour(true)}><CircleHelp size={15} /> {t('How it works')}</button>
        <LangButton />
        <ThemeButton />
        <label className="person" title={t('Your name goes with every decision you make')}>
          <span className="kuerzel" aria-hidden="true">{initials}</span>
          <input
            className="titel-feld"
            style={{ minWidth: 140, fontWeight: 500 }}
            value={name}
            aria-label={t('Your name')}
            onChange={(e) => setName(e.target.value)}
            onBlur={() => name.trim() && name !== status?.user && setUser(name.trim()).then(() => toast(t('Decisions will be signed "{name}"', { name: name.trim() })))}
            onKeyDown={(e) => e.key === 'Enter' && (e.target as HTMLInputElement).blur()}
          />
        </label>
      </div>

      <main className="start">
        <h1>{t('Part lists from your drawings')}</h1>
        <p className="lead">
          {t('Open a part list, check it against the drawing, correct what is wrong, and export it to Excel. Rest the pointer on a row to see how its length and quantity were found. Every value comes from the drawing; what you change is kept apart, with your name and the time.')}
        </p>

        {reviews.length > 0 && (
          <section className="galerie-bereich" aria-labelledby="h-reviews">
            <div className="row" style={{ marginBottom: 12 }}>
              <h2 id="h-reviews" className="grow" style={{ margin: 0 }}>{t('Your drawings')}</h2>
              {(['all', 'open', 'done'] as const).map((f) => (
                <button key={f} className={`chip-knopf ${shelf === f ? 'an' : ''}`} onClick={() => setShelf(f)}>
                  {f === 'all' ? t('All') : f === 'open' ? t('Needs you') : t('Finished')}{' '}
                  <span className="zahl">{byFilter[f].lead.length}</span>
                </button>
              ))}
              <button className="knopf primaer klein" onClick={() => document.getElementById('neu-lesen')?.scrollIntoView({ behavior: 'smooth', block: 'center' })}>
                <Upload size={14} /> {t('Read a new drawing')}
              </button>
            </div>
            <div className="galerie">
              {shelves.lead.map((r) => {
                const earlier = shelves.earlier[r.id] || []
                return (
                  <Fragment key={r.id}>
                    <div className="kachel-gruppe">
                      {card(r)}
                      {tools(r)}
                      {earlier.length > 0 && (
                        <button className="kachel-mehr" aria-expanded={!!shown[r.id]} onClick={() => setShown({ ...shown, [r.id]: !shown[r.id] })}>
                          <History size={13} /> {earlier.length === 1 ? t('1 earlier review') : t('{n} earlier reviews', { n: earlier.length })}
                          <ChevronDown size={13} style={{ transform: shown[r.id] ? 'rotate(180deg)' : undefined }} />
                        </button>
                      )}
                    </div>
                    {shown[r.id] && earlier.map((e) => <div className="kachel-gruppe" key={e.id}>{card(e, true)}{tools(e)}</div>)}
                  </Fragment>
                )
              })}
            </div>
          </section>
        )}

        <div className="start-raster">
          <section className="karte" aria-labelledby="h-open">
            <header>
              <div className="icon-rund"><FolderOpen size={18} /></div>
              <h2 id="h-open" className="grow">{t('Open results')}</h2>
            </header>
            <div className="inhalt">
              <ul className="liste">
                {sources.map((s) =>
                  open === s.path ? (
                    <li key={s.path} className="eintrag offen" style={{ display: 'block' }}>
                      <div className="row" title={s.path}>
                        <FolderOpen size={18} color="var(--marke-dunkel)" />
                        <div className="grow">
                          <div className="name">{folderName(s)}</div>
                          <div className="meta">{s.drawings === 1 ? t('1 drawing') : t('{n} drawings', { n: s.drawings })}{s.updated ? ` · ${t('last read')} ${when(s.updated)}` : ''}</div>
                        </div>
                        <button className="knopf flach klein" onClick={() => setOpen(null)}>{t('Close')}</button>
                      </div>
                      {drawings.length === 0 ? (
                        <div className="muted small" style={{ padding: '10px 0' }}>{s.drawings ? t('Loading drawings…') : t('No readings in this folder yet.')}</div>
                      ) : (
                        <>
                          <div className="row small" style={{ marginTop: 10 }}>
                            <span className="grow muted">{chosen.size} {t('of')} {drawings.length} {t('drawings chosen')}</span>
                            <button className="knopf flach klein" onClick={() => setChosen(new Set(drawings.map((d) => d.name)))}>{t('All')}</button>
                            <button className="knopf flach klein" onClick={() => setChosen(new Set())}>{t('None')}</button>
                          </div>
                          <div className="zeichnungen">
                            {drawings.map((d) => (
                              <label key={d.name}>
                                <input
                                  type="checkbox"
                                  checked={chosen.has(d.name)}
                                  onChange={(e) => {
                                    const next = new Set(chosen)
                                    e.target.checked ? next.add(d.name) : next.delete(d.name)
                                    setChosen(next)
                                  }}
                                />
                                <span className="grow" style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{d.name}</span>
                                <span className="chip neutral">{d.rows} {t('rows')}</span>
                                {d.review > 0 && <span className="chip warn">{d.review} {t('to check')}</span>}
                                <span className="muted small">{d.read_by === 'rules' ? t('rules') : d.read_by === 'agent' ? t('agent') : 'API'}</span>
                              </label>
                            ))}
                          </div>
                          <button className="knopf primaer" disabled={!chosen.size || busy} onClick={() => start(s.path, [...chosen])}>
                            {t('Start review of {n} drawing(s)', { n: chosen.size })} <ChevronRight size={16} />
                          </button>
                        </>
                      )}
                    </li>
                  ) : (
                    <li key={s.path}>
                      <button className="eintrag" onClick={() => openSource(s.path)} disabled={!s.drawings} title={s.path}>
                        <FolderOpen size={18} color="var(--tinte-blass)" />
                        <div className="grow" style={{ minWidth: 0 }}>
                          <div className="name">{folderName(s)}</div>
                          <div className="meta">{s.updated ? `${t('last read')} ${when(s.updated)}` : t('No readings in this folder yet.')}</div>
                        </div>
                        <span className="chip neutral">{s.drawings === 1 ? t('1 drawing') : t('{n} drawings', { n: s.drawings })}</span>
                        <ChevronRight size={16} color="var(--tinte-blass)" />
                      </button>
                    </li>
                  ),
                )}
              </ul>
              <div className="row" style={{ marginTop: 6 }}>
                <input className="feld" placeholder={t('Another results folder, e.g. D:\\drawings\\results')} value={newPath} onChange={(e) => setNewPath(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && newPath && addSource()} aria-label={t('Path of another results folder')} />
                <button className="knopf" disabled={!newPath.trim()} onClick={addSource}><Plus size={16} /> {t('Add')}</button>
              </div>
            </div>
          </section>

          <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
            <div id="neu-lesen"><ReadDrawing onOpen={start} dropped={dropped} /></div>
          </div>
        </div>
      </main>

      {dropping && (
        <div className="abwurf" aria-hidden="true">
          <div><FileUp size={34} /><b>{t('Drop the PDF to read it')}</b><span>{t('It is read with the company rules on this computer. Nothing leaves it.')}</span></div>
        </div>
      )}
      {renaming && (
        <Dialog
          title={t('Rename')}
          icon={<Pencil size={20} />}
          onClose={() => setRenaming(null)}
          footer={
            <>
              <button className="knopf" onClick={() => setRenaming(null)}>{t('Cancel')}</button>
              <button className="knopf primaer" disabled={!renaming.title.trim()} onClick={rename}>{t('Save')}</button>
            </>
          }
        >
          <input className="feld" style={{ width: '100%' }} value={renaming.title} aria-label={t('Name of this review')} onChange={(e) => setRenaming({ ...renaming, title: e.target.value })} onKeyDown={(e) => e.key === 'Enter' && rename()} />
        </Dialog>
      )}
      {removing && (
        <Dialog
          title={t('Remove from the list?')}
          icon={<Trash2 size={20} />}
          onClose={() => setRemoving(null)}
          footer={
            <>
              <button className="knopf" onClick={() => setRemoving(null)}>{t('Cancel')}</button>
              <button className="knopf primaer" onClick={remove}>{t('Remove from the list')}</button>
            </>
          }
        >
          <p style={{ marginTop: 0 }}><b>{nameOf(removing)}</b></p>
          <p className="small muted" style={{ marginBottom: 0 }}>{t('The review leaves this page. Its decisions are not deleted: the file is kept on this computer, and the drawing and its reading stay as they are.')}</p>
        </Dialog>
      )}
      {tour && <Tour onClose={() => setTour(false)} />}
    </div>
  )
}

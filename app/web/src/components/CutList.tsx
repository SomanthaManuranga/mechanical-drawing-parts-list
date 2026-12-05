import { t, useLang } from '../i18n'
import type { Row } from '../types'
import { fmtNum, numeric, toCheck } from '../logic'

const STOCK_MM = 6000 // a standard aluminium profile bar

interface Piece {
  row: Row
  length: number
  qty: number
}

/** Profiles grouped by their size, longest first. Rejected rows and rows without a length are left out. */
export function cutGroups(rows: Row[]): { size: string; pieces: Piece[]; total: number }[] {
  const groups = new Map<string, Piece[]>()
  for (const row of rows) {
    if (row.Type !== 'profile' || row.state.status === 'rejected') continue
    const length = numeric(row.state.values['Length mm'])
    if (length === null) continue
    const qty = numeric(row.state.values.Qty) ?? 1
    // The size from Dimensions, else as the name prints it ("Profil 8 80x80 leicht" is 80x80).
    const fromName = String(row.state.values['Part name'] || '').match(/(\d{2,3})\s*[xX×]\s*(\d{2,3})(?!\s*[xX×]\s*\d)/)
    const size = String(row.state.values.Dimensions || '').replace(/^width\s*/i, '') || (fromName ? `${fromName[1]}x${fromName[2]}` : '?')
    groups.set(size, [...(groups.get(size) ?? []), { row, length, qty }])
  }
  return [...groups.entries()]
    .map(([size, pieces]) => ({ size, pieces: pieces.sort((a, b) => b.length - a.length), total: pieces.reduce((s, p) => s + p.length * p.qty, 0) }))
    .sort((a, b) => b.total - a.total)
}

/** Stock bars needed for one size, filled longest piece first. No saw kerf: a first estimate, not a cutting plan. */
export function stockBars(pieces: Piece[], stock = STOCK_MM): number[][] {
  const bars: number[][] = []
  const lengths = pieces.flatMap((p) => Array.from({ length: p.qty }, () => p.length)).sort((a, b) => b - a)
  for (const length of lengths) {
    if (length > stock) {
      bars.push([length])
      continue
    }
    const bar = bars.find((b) => b.reduce((s, x) => s + x, 0) + length <= stock)
    if (bar) bar.push(length)
    else bars.push([length])
  }
  return bars
}

/** The profiles drawn as bars to scale: a wrong length or count shows as a bar that looks wrong. */
export default function CutList({ rows, onPick }: { rows: Row[]; onPick: (pos: number) => void }) {
  useLang()
  const groups = cutGroups(rows)
  if (!groups.length) return <div className="leer-liste">{t('No profile with a length in this drawing.')}</div>
  const longest = Math.max(...groups.flatMap((g) => g.pieces.map((p) => p.length)))
  return (
    <div className="schnitt">
      {groups.map((g) => {
        const bars = stockBars(g.pieces)
        const used = g.total / (bars.length * STOCK_MM)
        return (
          <section key={g.size} className="schnitt-gruppe">
            <header>
              <b>{t('Profile')} {g.size}</b>
              <span className="muted small">{t('{n} pieces · {m} m', { n: g.pieces.reduce((s, p) => s + p.qty, 0), m: (g.total / 1000).toFixed(2) })}</span>
            </header>
            {g.pieces.map((p) => (
              <button key={p.row.Pos} className={`schnitt-zeile ${p.row.Check === 'added' ? 'hand' : toCheck(p.row) ? 'pruefen' : p.row.state.status !== 'open' ? 'fertig' : ''}`} onClick={() => onPick(p.row.Pos)} title={`${p.row.state.values['Part name'] || ''}${p.row.Check === 'added' ? ` · ${t('added by hand')}` : ''}`}>
                <span className="mono">{fmtNum(p.length)} mm</span>
                <span className="menge-klein">×{p.qty}</span>
                <span className="balken-reihe">
                  {Array.from({ length: Math.min(p.qty, 12) }, (_, i) => (
                    <i key={i} style={{ width: `${Math.max(1.5, (100 * p.length) / longest / Math.min(p.qty, 4))}%` }} />
                  ))}
                  {p.qty > 12 && <span className="muted small">+{p.qty - 12}</span>}
                </span>
              </button>
            ))}
            <div className="lager">
              <span className="muted small">{t('{n} stock bar(s) of 6 m · {u}% used', { n: bars.length, u: Math.round(100 * used) })}</span>
              {bars.slice(0, 6).map((bar, i) => (
                <div key={i} className="stange" title={bar.map((x) => fmtNum(x)).join(' + ')}>
                  {bar.map((x, j) => <i key={j} style={{ width: `${(100 * x) / STOCK_MM}%` }}>{x / STOCK_MM > 0.12 ? fmtNum(x) : ''}</i>)}
                </div>
              ))}
              {bars.length > 6 && <span className="muted small">+{bars.length - 6}</span>}
            </div>
          </section>
        )
      })}
      <p className="small muted">{t('A first estimate without saw cuts, not a cutting plan. Click a length to check it in the part list.')}</p>
    </div>
  )
}

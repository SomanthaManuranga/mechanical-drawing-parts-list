import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Moon, Sun, X } from 'lucide-react'
import { setLang, t, useLang } from '../i18n'
import logo from '../assets/logo.svg'
import logoDark from '../assets/logo-dark.svg'

/** A neutral mark, then this tool's name. */
export function Brand({ onClick }: { onClick?: () => void }) {
  return (
    <a className="marke" href="#/" onClick={onClick} title={t('Start page')}>
      <img className="logo hell" src={logo} alt="" />
      <img className="logo dunkel" src={logoDark} alt="" />
      <span className="trenner" aria-hidden="true" />
      <span className="modul">Drawing Parts</span>
    </a>
  )
}

/** Initials in a round badge and the name, as the company app shows the person. */
export function Person({ name }: { name: string }) {
  const initials = name.split(/[\s._-]+/).filter(Boolean).slice(0, 2).map((w) => w[0]!.toUpperCase()).join('') || '?'
  return (
    <span className="person">
      <span className="kuerzel" aria-hidden="true">{initials}</span>
      <span className="person-name">{name}</span>
    </span>
  )
}

/** English or German; the choice is kept in this browser only. */
export function LangButton() {
  const lang = useLang()
  const other = lang === 'de' ? 'en' : 'de'
  return (
    <button className="knopf flach klein sprache" onClick={() => setLang(other)} title={lang === 'de' ? 'Switch to English' : 'Auf Deutsch umschalten'} aria-label={lang === 'de' ? 'Switch to English' : 'Auf Deutsch umschalten'}>
      {other.toUpperCase()}
    </button>
  )
}

/** Light (as the company app) or dark; the choice is kept in this browser only. */
export function ThemeButton() {
  useLang()
  const [dark, setDark] = useState(() => document.documentElement.dataset.theme === 'dark')
  const flip = () => {
    const next = !dark
    setDark(next)
    document.documentElement.dataset.theme = next ? 'dark' : 'light'
    try {
      localStorage.setItem('theme', next ? 'dark' : 'light')
    } catch {
      /* a convenience only */
    }
  }
  return (
    <button className="knopf flach icon" onClick={flip} title={dark ? t('Light view') : t('Dark view')} aria-label={dark ? t('Light view') : t('Dark view')}>
      {dark ? <Sun size={17} /> : <Moon size={17} />}
    </button>
  )
}

export function Dialog({ title, icon, children, footer, onClose, wide }: { title: string; icon?: ReactNode; children: ReactNode; footer?: ReactNode; onClose: () => void; wide?: boolean }) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null
    const first = ref.current?.querySelector<HTMLElement>('input, textarea, button.primaer, button')
    first?.focus()
    const key = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation()
        onClose()
      }
    }
    window.addEventListener('keydown', key, true)
    return () => {
      window.removeEventListener('keydown', key, true)
      before?.focus?.()
    }
  }, [onClose])
  return (
    <div className="dialog-hg" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="dialog" role="dialog" aria-modal="true" aria-label={title} ref={ref} style={wide ? { width: 'min(680px, 100%)' } : undefined}>
        <header>
          {icon}
          <h2 className="grow">{title}</h2>
          <button className="knopf flach icon klein" onClick={onClose} aria-label={t('Close')}>
            <X size={16} />
          </button>
        </header>
        <div className="inhalt">{children}</div>
        {footer && <footer>{footer}</footer>}
      </div>
    </div>
  )
}

/** A small ring: green share decided, purple share corrected, the rest still open. */
export function Ring({ done, corrected, total, size = 18 }: { done: number; corrected: number; total: number; size?: number }) {
  const r = size / 2 - 2.5
  const c = 2 * Math.PI * r
  const share = (n: number) => (total ? (n / total) * c : 0)
  return (
    <svg className="ring" width={size} height={size} viewBox={`0 0 ${size} ${size}`} aria-hidden="true">
      <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="var(--rand)" strokeWidth="3" />
      <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="var(--gut)" strokeWidth="3" strokeDasharray={`${share(done)} ${c}`} transform={`rotate(-90 ${size / 2} ${size / 2})`} />
      <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="var(--korr)" strokeWidth="3" strokeDasharray={`${share(corrected)} ${c}`} strokeDashoffset={-share(done)} transform={`rotate(-90 ${size / 2} ${size / 2})`} />
    </svg>
  )
}

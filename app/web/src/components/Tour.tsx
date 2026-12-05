import { useState } from 'react'
import { FileSpreadsheet, FileUp, ListChecks, MousePointer2, ScanSearch } from 'lucide-react'
import { t, useLang } from '../i18n'
import { Dialog } from './common'

const KEY = 'tourSeen'

export function tourSeen(): boolean {
  try {
    return localStorage.getItem(KEY) === '1'
  } catch {
    return true // no storage: don't show it on every visit
  }
}

/** The app in five short steps, shown once on the first visit and again from "How it works". */
export default function Tour({ onClose }: { onClose: () => void }) {
  useLang()
  const [at, setAt] = useState(0)
  const steps = [
    { icon: <FileUp size={30} />, title: t('1. Read a drawing'), text: t('Drop a PDF anywhere on the start page. It is read on this computer with the company rules. Your Claude or the API reads it only when you choose that.') },
    { icon: <MousePointer2 size={30} />, title: t('2. See how each value was found'), text: t('Rest the pointer on a row: a short animation shows the piece, its printed length and where it is on the sheet. Nothing is invented; a measured or worked-out length is marked with ≈.') },
    { icon: <ListChecks size={30} />, title: t('3. Confirm, correct or reject'), text: t('The rows the app was not sure of come first, one at a time. What you change is kept apart from what was read, with your name and the time.') },
    { icon: <ScanSearch size={30} />, title: t('4. Final check on the drawing'), text: t('At the end the whole sheet shows every part of the list with its item number. A part that has no number anywhere is missing from the list: you see it at a glance.') },
    { icon: <FileSpreadsheet size={30} />, title: t('5. Export to Excel'), text: t('The part list goes to Excel with your corrections. Values to check carry a comment in their cell.') },
  ]
  const close = () => {
    try {
      localStorage.setItem(KEY, '1')
    } catch {
      /* a convenience only */
    }
    onClose()
  }
  const step = steps[at]
  const last = at === steps.length - 1
  return (
    <Dialog
      title={t('How it works')}
      onClose={close}
      footer={
        <>
          <span className="tour-punkte" aria-label={t('Step {n} of {m}', { n: at + 1, m: steps.length })}>
            {steps.map((_, i) => <i key={i} className={i === at ? 'an' : ''} />)}
          </span>
          {at > 0 ? <button className="knopf" onClick={() => setAt(at - 1)}>{t('Back')}</button> : <button className="knopf flach" onClick={close}>{t('Skip')}</button>}
          <button className="knopf primaer" onClick={() => (last ? close() : setAt(at + 1))}>{last ? t('Start') : t('Next')}</button>
        </>
      }
    >
      <div className="tour">
        <div className="bild">{step.icon}</div>
        <div>
          <h3>{step.title}</h3>
          <p>{step.text}</p>
        </div>
      </div>
    </Dialog>
  )
}

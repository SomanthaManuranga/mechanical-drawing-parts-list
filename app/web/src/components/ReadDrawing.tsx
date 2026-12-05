import { useEffect, useRef, useState } from 'react'
import { AlertTriangle, Bot, Check, CheckCircle2, Cpu, FileUp, KeyRound, ScanLine, Sparkles } from 'lucide-react'
import { api } from '../api'
import { useApp } from '../App'
import { t, useLang } from '../i18n'
import { Dialog } from './common'
import type { Job, Upload } from '../types'

function useJob(id: string | null, onDone: (job: Job) => void) {
  const [job, setJob] = useState<Job | null>(null)
  const done = useRef(onDone)
  done.current = onDone
  useEffect(() => {
    setJob(null)
    if (!id) return
    let stop = false
    const tick = async () => {
      try {
        const j = await api.job(id)
        if (stop) return
        setJob(j)
        if (j.status === 'running') window.setTimeout(tick, 1000)
        else done.current(j)
      } catch {
        if (!stop) window.setTimeout(tick, 2000)
      }
    }
    tick()
    return () => {
      stop = true
    }
  }, [id])
  return job
}

function clock(seconds: number): string {
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`
}

/** How long a job has been running, counted here from the moment it appeared. */
function useElapsed(job: Job | null): number {
  const [now, setNow] = useState(Date.now())
  const began = useRef<{ id: string; at: number } | null>(null)
  if (job && began.current?.id !== job.id) began.current = { id: job.id, at: Date.now() }
  const running = job?.status === 'running'
  useEffect(() => {
    if (!running) return
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [running])
  return began.current ? Math.max(0, Math.round((now - began.current.at) / 1000)) : 0
}

/** The steps of a long reading, with the one in work and the time so far. The raw log stays behind "Details". */
function Progress({ job, steps, at }: { job: Job; steps: string[]; at: number }) {
  const seconds = useElapsed(job)
  const done = job.status === 'done'
  return (
    <div className="schritte-lauf">
      <ol>
        {steps.map((s, i) => (
          <li key={s} className={done || i < at ? 'fertig' : i === at && job.status === 'running' ? 'laeuft' : ''}>
            <span className="punkt">{done || i < at ? <Check size={12} /> : i + 1}</span>
            {s}
          </li>
        ))}
      </ol>
      {job.status === 'running' && <span className="small muted">{t('Running for {time}', { time: clock(seconds) })}</span>}
      {job.log.length > 0 && (
        <details>
          <summary className="small muted">{t('Details')}</summary>
          <div className="protokoll">{job.log.join('\n')}</div>
        </details>
      )}
    </div>
  )
}

/** Which step a job is on, from the lines it has logged so far. */
function stepOf(job: Job, marks: string[]): number {
  let at = 0
  marks.forEach((m, i) => {
    if (job.log.some((line) => line.startsWith(m))) at = i + 1
  })
  return at
}

/**
 * A new drawing is read with the company's own rules first, on this computer. The API is a second opinion for
 * better reasoning, offered after the rules, and nothing is sent before the person agrees.
 */
export default function ReadDrawing({ onOpen, dropped }: { onOpen: (source: string, names: string[]) => void; dropped?: { file: File; n: number } | null }) {
  useLang()
  const { toast } = useApp()
  const [upload, setUpload] = useState<Upload | null>(null)
  const [over, setOver] = useState(false)
  const [checkJob, setCheckJob] = useState<string | null>(null)
  const [rulesJob, setRulesJob] = useState<string | null>(null)
  const [apiJob, setApiJob] = useState<string | null>(null)
  const [agentJob, setAgentJob] = useState<string | null>(null)
  const [confirm, setConfirm] = useState(false)
  const input = useRef<HTMLInputElement>(null)

  const check = useJob(checkJob, () => undefined)
  const rules = useJob(rulesJob, (j) => j.status === 'failed' && toast(j.error, { kind: 'fehler' }))
  const reading = useJob(apiJob, (j) => {
    if (j.status === 'done') {
      toast(t('The API has read the drawing. Opening it.'))
      onOpen(j.result.source, [j.result.drawing])
    }
  })

  const agent = useJob(agentJob, (j) => {
    if (j.status === 'done') {
      toast(t('Your Claude has read the drawing. Opening it.'))
      onOpen(j.result.source, [j.result.drawing])
    }
  })

  const readWithAgent = async () => {
    if (!upload) return
    try {
      setAgentJob(await api.readAgent(upload.id))
    } catch (e: any) {
      toast(e.message, { kind: 'fehler' })
    }
  }

  const take = async (file: File | undefined) => {
    if (!file) return
    if (!file.name.toLowerCase().endsWith('.pdf')) return toast(t('Choose a PDF file'), { kind: 'fehler' })
    try {
      const u = await api.upload(file)
      setUpload(u)
      setRulesJob(null)
      setApiJob(null)
      setAgentJob(null)
      setCheckJob(await api.check(u.id))
    } catch (e: any) {
      toast(e.message, { kind: 'fehler' })
    }
  }

  // A PDF dropped anywhere on the start page lands here.
  useEffect(() => {
    if (dropped) take(dropped.file)
  }, [dropped?.n]) // eslint-disable-line react-hooks/exhaustive-deps

  const readWithRules = async () => {
    if (!upload) return
    try {
      setRulesJob(await api.readRules(upload.id))
    } catch (e: any) {
      toast(e.message, { kind: 'fehler' })
    }
  }

  const readWithApi = async () => {
    if (!upload) return
    setConfirm(false)
    try {
      setApiJob(await api.read(upload.id, 1, check?.result?.profile_drawing === false))
    } catch (e: any) {
      toast(e.message, { kind: 'fehler' })
    }
  }

  const reset = () => {
    setUpload(null)
    setCheckJob(null)
    setRulesJob(null)
    setApiJob(null)
    setAgentJob(null)
  }

  const checkResult = check?.status === 'done' ? check.result : null
  const earlier = upload?.already_read ?? []
  const result = rules?.status === 'done' ? rules.result : null
  const thin = result && (result.rows === 0 || result.confirmed < result.rows / 2)

  return (
    <section className="karte" aria-labelledby="h-read">
      <header>
        <div className="icon-rund"><ScanLine size={18} /></div>
        <h2 id="h-read" className="grow">{t('Read a new drawing')}</h2>
      </header>
      <div className="inhalt">
        {!upload ? (
          <>
            <div
              className={`ablage ${over ? 'ueber' : ''}`}
              role="button"
              tabIndex={0}
              onClick={() => input.current?.click()}
              onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && input.current?.click()}
              onDragOver={(e) => {
                e.preventDefault()
                setOver(true)
              }}
              onDragLeave={() => setOver(false)}
              onDrop={(e) => {
                e.preventDefault()
                e.stopPropagation()
                setOver(false)
                take(e.dataTransfer.files[0])
              }}
            >
              <FileUp size={26} style={{ marginBottom: 6 }} />
              <div><b>{t('Drop a PDF drawing here')}</b> {t('or click to choose one')}</div>
              <div className="small muted">{t('It is read with the company rules on this computer. Nothing leaves it.')}</div>
            </div>
            <input ref={input} type="file" accept="application/pdf,.pdf" hidden onChange={(e) => take(e.target.files?.[0])} />
          </>
        ) : (
          <div>
            <div className="row">
              <b className="grow" style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{upload.name}.pdf</b>
              <button className="knopf flach klein" onClick={reset}>{t('Choose another')}</button>
            </div>
            <dl className="fakten">
              <dt>{t('Pages')}</dt><dd>{upload.pages}</dd>
              <dt>{t('Profile drawing')}</dt>
              <dd>
                {check?.status === 'running' ? t('checking…') : checkResult ? (
                  <span>{checkResult.profile_drawing ? t('yes, because') : t('no, because')} {checkResult.why}</span>
                ) : check?.status === 'failed' ? <span style={{ color: 'var(--fehler)' }}>{check.error}</span> : '…'}
              </dd>
            </dl>

            {earlier.length > 0 && !rules && !reading && (
              <div className="hinweis gut" style={{ marginBottom: 10 }}>
                <CheckCircle2 size={16} />
                <div className="text">
                  <b>{t('Already read.')}</b> {t('This exact file was read before')} ({earlier[0].source.includes('app') ? t('in this app') : earlier[0].source}).
                  <div style={{ marginTop: 8 }}>
                    <button className="knopf primaer klein" onClick={() => onOpen(earlier[0].source, [earlier[0].drawing])}>{t('Open that part list')}</button>
                  </div>
                </div>
              </div>
            )}

            {checkResult && !checkResult.profile_drawing && !rules && (
              <div className="hinweis warn" style={{ marginBottom: 10 }}>
                <AlertTriangle size={16} />
                <div className="text">{t('This drawing doesn’t look like an aluminium profile structure, which is what the rules read. You can still try.')}</div>
              </div>
            )}

            {!rules && !reading && (
              <button className={`knopf ${earlier.length ? '' : 'primaer'}`} disabled={check?.status === 'running'} onClick={readWithRules}>
                <Cpu size={16} /> {earlier.length ? t('Read it again with the rules') : t('Read with the company rules')}
              </button>
            )}

            {rules && (
              <div>
                <div className={`hinweis ${rules.status === 'failed' ? 'fehler' : rules.status === 'done' ? (thin ? 'warn' : 'gut') : 'info'}`} style={{ marginBottom: 8 }}>
                  {rules.status === 'running' ? <div className="lader" style={{ width: 16, height: 16, margin: 0, borderWidth: 2 }} /> : rules.status === 'done' ? <CheckCircle2 size={16} /> : <AlertTriangle size={16} />}
                  <div className="text">
                    {rules.status === 'running' && <>{t('Reading with the company rules on this computer. This takes about half a minute.')} <Elapsed job={rules} /></>}
                    {rules.status === 'failed' && rules.error}
                    {result && (
                      <>
                        <b>{t('{n} part(s) found', { n: result.rows })}</b>
                        {result.rows > 0 && <>{t(', {n} of them fully printed on the drawing', { n: result.confirmed })}</>}.
                        {thin && <> {t('The rules found little on this drawing. Use the API for better reasoning.')}</>}
                        <div style={{ marginTop: 8 }} className="row">
                          {result.rows > 0 && <button className="knopf primaer klein" onClick={() => onOpen(result.source, [result.drawing])}>{t('Open the part list')}</button>}
                        </div>
                      </>
                    )}
                  </div>
                </div>
              </div>
            )}

            {agent && (
              <div>
                <div className={`hinweis ${agent.status === 'failed' ? 'fehler' : 'info'}`} style={{ marginBottom: 8 }}>
                  {agent.status === 'running' ? <div className="lader" style={{ width: 16, height: 16, margin: 0, borderWidth: 2 }} /> : <AlertTriangle size={16} />}
                  <div className="text">{agent.status === 'running' ? t('Your Claude is reading the drawing, on your own Claude seat. This takes several minutes; you can keep working.') : agent.status === 'failed' ? agent.error : t('Done.')}</div>
                </div>
                <Progress job={agent} at={stepOf(agent, ['Your Claude is reading', 'The agent wrote', 'Done.'])} steps={[t('Prepare the drawing'), t('Your Claude reads it'), t('Check and save')]} />
              </div>
            )}

            {reading && (
              <div>
                <div className={`hinweis ${reading.status === 'failed' ? 'fehler' : 'info'}`} style={{ marginBottom: 8 }}>
                  {reading.status === 'running' ? <div className="lader" style={{ width: 16, height: 16, margin: 0, borderWidth: 2 }} /> : <AlertTriangle size={16} />}
                  <div className="text">{reading.status === 'running' ? t('The API is reading the drawing. This takes a few minutes; you can keep working.') : reading.status === 'failed' ? reading.error : t('Done.')}</div>
                </div>
                <Progress job={reading} at={stepOf(reading, ['Sending', 'Done.'])} steps={[t('Prepare the drawing'), t('The API reads it'), t('Check and save')]} />
              </div>
            )}

            {rules?.status !== 'running' && !reading && !agent && (
              <div className="zweite-meinung">
                {upload.agent_available && (
                  <button className={`knopf ${thin ? 'primaer' : ''} klein`} style={{ marginRight: 8 }} onClick={readWithAgent}>
                    <Bot size={14} /> {t('Read with my Claude (agent)')}
                  </button>
                )}
                {upload.api_key_set ? (
                  <button className="knopf flach klein" onClick={() => setConfirm(true)}><Sparkles size={14} /> {t('Use the API for better reasoning…')}</button>
                ) : (
                  <span className="small muted"><KeyRound size={13} style={{ verticalAlign: -2 }} /> {t('Better reasoning with the API needs {key} to be set.', { key: 'DRAWING_PARTS_API_KEY' })}</span>
                )}
              </div>
            )}
          </div>
        )}
      </div>

      {confirm && upload && (
        <Dialog
          title={t('Read with the API?')}
          icon={<Sparkles size={20} color="var(--marke-dunkel)" />}
          onClose={() => setConfirm(false)}
          footer={
            <>
              <button className="knopf" onClick={() => setConfirm(false)}>{t('Cancel')}</button>
              <button className="knopf primaer" onClick={readWithApi}>{t('Send and read')}</button>
            </>
          }
        >
          <p style={{ marginTop: 0 }}>
            {t('{name} is sent to the Anthropic API and read there. Make sure this drawing may be sent (ISO 16016).', { name: `${upload.name}.pdf` })}
          </p>
          <p className="small muted" style={{ marginBottom: 0 }}>{t('The reading is kept, so the same file is never sent twice.')}</p>
        </Dialog>
      )}
    </section>
  )
}

function Elapsed({ job }: { job: Job }) {
  const seconds = useElapsed(job)
  return <span className="muted">({clock(seconds)})</span>
}

import { createContext, ReactNode, useCallback, useContext, useEffect, useId, useRef, useState } from 'react'
import { ApiError, Dict, Job, Media, Project } from './api'

export interface Studio { cat: Dict; project: Project; setProject: (f: (p: Project) => Project) => void; save: (part: Dict, now?: boolean) => void; reload: () => Promise<void>; jobs: Job[]; refreshJobs: () => Promise<void>; run: (kind: string, options?: Dict) => Promise<Job | undefined>; media: Media[]; refreshMedia: () => Promise<void>; frames: Dict<string>; refreshFrames: () => Promise<void>; status: Dict; say: (m: string, bad?: boolean) => void; shot: string | null; pick: (id: string | null) => void; settings: Dict; go: (tab: string) => void }
export const StudioContext = createContext<Studio>(null as any)
export const useStudio = () => useContext(StudioContext)

export function useBusy(say: Studio['say']) {
  const [busy, set] = useState<string | null>(null)
  const run = useCallback(async (key: string, f: () => Promise<any>) => {
    set(key)
    try { return await f() } catch (e) { say(e instanceof ApiError ? e.message : 'Something unexpected happened. Reload the page and try again.', true) } finally { set(null) }
  }, [say])
  return [busy, run] as const
}

export const Field = ({ label, hint, children, wide }: { label: string; hint?: ReactNode; children: (id: string) => ReactNode; wide?: boolean }) => {
  const id = useId(); return <div className={'field' + (wide ? ' wide' : '')}><label htmlFor={id}>{label}</label>{children(id)}{hint && <small>{hint}</small>}</div>
}
export const Select = ({ label, value, options, onChange, hint, empty, disabled }: { label: string; value: any; options: { id: string; label: string }[]; onChange: (v: string) => void; hint?: ReactNode; empty?: string; disabled?: boolean }) =>
  <Field label={label} hint={hint}>{id => <select id={id} value={value ?? ''} disabled={disabled} onChange={e => onChange(e.target.value)}>{empty !== undefined && <option value="">{empty}</option>}{options.map(o => <option key={o.id} value={o.id}>{o.label}</option>)}</select>}</Field>
export const Range = ({ label, value, min, max, step = 1, unit = '', onChange, show }: { label: string; value: number; min: number; max: number; step?: number; unit?: string; onChange: (v: number) => void; show?: (v: number) => string }) => {
  const [v, set] = useState(value); useEffect(() => set(value), [value])
  return <Field label={label} hint={show ? show(v) : `${v > 0 && min < 0 ? '+' : ''}${v}${unit}`}>{id => <input id={id} type="range" min={min} max={max} step={step} value={v} onChange={e => set(+e.target.value)} onPointerUp={() => v !== value && onChange(v)} onKeyUp={() => v !== value && onChange(v)} onBlur={() => v !== value && onChange(v)} />}</Field>
}
/** Text that commits on blur or Enter, so typing never fights the server. */
export const Text = ({ label, value, onCommit, area, placeholder, hint, type = 'text', wide, lang, max = 2000 }: { label: string; value: string | number; onCommit: (v: string) => void; area?: boolean; placeholder?: string; hint?: ReactNode; type?: string; wide?: boolean; lang?: string; max?: number }) => {
  const [v, set] = useState(String(value ?? '')); useEffect(() => set(String(value ?? '')), [value]); const go = () => v !== String(value ?? '') && onCommit(v)
  return <Field label={label} hint={hint} wide={wide}>{id => area ? <textarea id={id} lang={lang} rows={3} maxLength={max} value={v} placeholder={placeholder} onChange={e => set(e.target.value)} onBlur={go} /> : <input id={id} lang={lang} type={type} maxLength={max} value={v} placeholder={placeholder} onChange={e => set(e.target.value)} onBlur={go} onKeyDown={e => e.key === 'Enter' && go()} />}</Field>
}
export const Check = ({ label, checked, onChange, hint }: { label: string; checked: boolean; onChange: (v: boolean) => void; hint?: string }) => <label className="check"><input type="checkbox" checked={checked} onChange={e => onChange(e.target.checked)} /><span>{label}{hint && <small>{hint}</small>}</span></label>
const hex = (c?: number[]) => '#' + (c ?? [0, 0, 0]).map(x => Math.round(255 * Math.min(1, Math.max(0, x)) ** (1 / 2.2)).toString(16).padStart(2, '0')).join('')
export const Swatch = ({ label, value, onChange }: { label: string; value?: number[]; onChange: (v: number[]) => void }) => {
  const [v, set] = useState(hex(value)); useEffect(() => set(hex(value)), [value])
  return <Field label={label}>{id => <input id={id} type="color" value={v} onChange={e => set(e.target.value)} onBlur={() => v !== hex(value) && onChange([1, 3, 5].map(i => +(((parseInt(v.slice(i, i + 2), 16) / 255) ** 2.2).toFixed(4))))} />}</Field>
}
export const Btn = ({ children, onClick, busy, kind = '', disabled, title, type = 'button' }: { children: ReactNode; onClick?: () => void; busy?: boolean; kind?: string; disabled?: boolean; title?: string; type?: 'button' | 'submit' }) => <button type={type} title={title} className={'btn ' + kind} disabled={disabled || busy} aria-busy={busy} onClick={onClick}>{busy && <span className="spin" />}{children}</button>
export const Pick = ({ children, accept, onFile, busy }: { children: ReactNode; accept: string; onFile: (f: File) => void; busy?: boolean }) => { const r = useRef<HTMLInputElement>(null); return <><Btn busy={busy} onClick={() => r.current?.click()}>{children}</Btn><input ref={r} hidden type="file" accept={accept} aria-hidden onChange={e => { const f = e.target.files?.[0]; e.target.value = ''; f && onFile(f) }} /></> }

export function Dialog({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const r = useRef<HTMLDialogElement>(null); useEffect(() => { r.current?.showModal() }, [])
  return <dialog ref={r} className={wide ? 'wide' : ''} onClose={onClose} onMouseDown={e => e.target === r.current && r.current?.close()} aria-label={title}><header><h2>{title}</h2><Btn kind="quiet" onClick={() => r.current?.close()}>Close</Btn></header><div className="body">{children}</div></dialog>
}
export function Confirm({ title, children, action, onYes, onClose }: { title: string; children: ReactNode; action: string; onYes: () => Promise<any> | void; onClose: () => void }) {
  const [b, set] = useState(false); return <Dialog title={title} onClose={onClose}><div className="stack">{children}<div className="row end"><Btn kind="quiet" onClick={onClose}>Keep it</Btn><Btn kind="danger" busy={b} onClick={async () => { set(true); await onYes(); onClose() }}>{action}</Btn></div></div></Dialog>
}
export const Empty = ({ title, children }: { title: string; children?: ReactNode }) => <div className="empty"><h2>{title}</h2><div>{children}</div></div>

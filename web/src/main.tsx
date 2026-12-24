import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { api, ApiError, Board, clock, Dict, Job, Media, Project, setSignedOut, Shot } from './api'
import './style.css'
import { Btn, Confirm, Dialog, Empty, Field, Studio, StudioContext } from './ui'
import { Cast } from './cast'
import { Cut, Subtitles } from './cut'
import { Library, Master } from './master'
import { Settings } from './settings'
import { Sound } from './sound'
import { Script, Storyboard } from './story'

const TABS: [string, string, () => any][] = [['script', 'Script', Script], ['cast', 'Cast', Cast], ['board', 'Storyboard', Storyboard], ['sound', 'Sound', Sound], ['cut', 'Edit', Cut], ['subs', 'Subtitles', Subtitles], ['master', 'Master', Master], ['library', 'Library', Library]]

function SignIn({ onIn, configured }: { onIn: () => void; configured: boolean }) {
  const [show, setShow] = useState(false), [busy, setBusy] = useState(false), [err, setErr] = useState('')
  const go = async (e: FormEvent<HTMLFormElement>) => { e.preventDefault(); const f = new FormData(e.currentTarget); setBusy(true); setErr(''); try { await api('POST', '/auth/login', { email: f.get('email'), password: f.get('password') }); onIn() } catch (x) { setErr((x as Error).message) } finally { setBusy(false) } }
  return <div className="gate"><div className="screen"><img src="/cover.jpg" alt="" /></div><form onSubmit={go} aria-label="Sign in">
    <h1>StudioVoice</h1><p>Your private film studio. From screenplay to finished movie.</p>
    {!configured && <p className="error">This server has no owner account yet. Follow the setup steps in docs/DEPLOYMENT.md.</p>}
    <Field label="Email">{id => <input id={id} name="email" type="email" autoComplete="username" required autoFocus />}</Field>
    <Field label="Password">{id => <div className="row" style={{ flexWrap: 'nowrap' }}><input id={id} name="password" type={show ? 'text' : 'password'} autoComplete="current-password" required /><Btn onClick={() => setShow(!show)}>{show ? 'Hide' : 'Show'}</Btn></div>}</Field>
    <p className="error" role="alert" hidden={!err}>{err}</p><div><Btn kind="go" type="submit" busy={busy}>Sign in</Btn></div></form></div>
}

function Films({ open, say }: { open: (id: string) => void; say: Studio['say'] }) {
  const [list, set] = useState<Dict[] | null>(null), [name, setName] = useState(''), [busy, setBusy] = useState(''), [del, setDel] = useState<Dict | null>(null)
  const load = useCallback(() => api('GET', '/projects').then(set).catch(e => say(e.message, true)), [say]); useEffect(() => { load() }, [load])
  const make = async (n: string, sample: boolean) => { setBusy(sample ? 's' : 'n'); try { open((await api('POST', '/projects', { name: n, sample })).id) } catch (e) { say((e as Error).message, true) } finally { setBusy('') } }
  return <main><div className="page"><h1>Films</h1>
    <form className="row" onSubmit={e => { e.preventDefault(); name.trim() && make(name, false) }}><input style={{ maxWidth: 340 }} aria-label="Name of the new film" placeholder="Name of the new film" maxLength={120} value={name} onChange={e => setName(e.target.value)} /><Btn kind="go" type="submit" busy={busy === 'n'} disabled={!name.trim()}>Create film</Btn><Btn busy={busy === 's'} onClick={() => make('The Last Letter', true)}>Open the sample film</Btn></form>
    {list && !list.length && <Empty title="No films yet"><p>Name your first film above, or open the sample to see a finished screenplay.</p></Empty>}
    <div className="films">{list?.map(p => <div key={p.id} className="film" role="button" tabIndex={0} onClick={() => open(p.id)} onKeyDown={e => e.key === 'Enter' && e.target === e.currentTarget && open(p.id)}><h2>{p.name}</h2><small>{p.stats?.shots ? `${p.stats.scenes} scenes, ${p.stats.shots} shots, ${clock(p.stats.seconds)}` : 'Not broken down yet'}</small><small>Changed {new Date(p.updated * 1000).toLocaleString()}</small><div className="row end" style={{ marginTop: 'auto' }}><button className="btn quiet" onClick={e => { e.stopPropagation(); setDel(p) }}>Delete</button></div></div>)}</div>
    {del && <Confirm title={`Delete “${del.name}”?`} action="Delete film" onClose={() => setDel(null)} onYes={() => api('DELETE', `/projects/${del.id}`).then(load).catch(e => say(e.message, true))}><p>This removes the script, storyboard, uploads and every finished movie in this film. It cannot be undone.</p></Confirm>}
  </div></main>
}

export const ordered = (b: Board | null, edit: Dict): { scene: Board['scenes'][0]; shot: Shot }[] => { const all = (b?.scenes ?? []).flatMap(scene => scene.shots.map(shot => ({ scene, shot }))); if (!edit?.order) return all; const r = new Map((edit.order as string[]).map((x, i) => [x, i])); return all.map((x, i) => [x, r.get(x.shot.id) ?? 1e6 + i] as const).sort((a, b) => a[1] - b[1]).map(x => x[0]) }

function Strip() {
  return <StudioContext.Consumer>{s => { const seq = ordered(s.project.storyboard, s.project.edit); const total = seq.filter(x => !x.shot.disabled).reduce((n, x) => n + x.shot.seconds, 0); const runs: (typeof seq)[] = []; seq.forEach(x => { const l = runs[runs.length - 1]; l && l[0].scene.id === x.scene.id ? l.push(x) : runs.push([x]) })
    return <nav className="strip" aria-label="Film strip">{!seq.length ? <span className="note">Your film appears here once the storyboard is made. Each frame is as wide as its shot is long.</span> : <>{runs.map((r, i) => <div className="run" key={i}>{r.map(({ scene, shot }) => <button key={shot.id} className={shot.disabled ? 'off' : ''} style={{ width: Math.max(16, shot.seconds * 26) }} aria-current={s.shot === shot.id} title={`Scene ${scene.index}, shot ${shot.index}: ${shot.seconds} s`} aria-label={`Scene ${scene.index}, shot ${shot.index}`} onClick={() => s.pick(shot.id)}>{s.frames[shot.id] && <img src={s.frames[shot.id]} alt="" loading="lazy" />}</button>)}</div>)}<div className="len"><b>{clock(total)}</b><small>{seq.length} shots</small></div></>}</nav> }}</StudioContext.Consumer>
}

function Workspace({ id, cat, say, leave }: { id: string; cat: Dict; say: Studio['say']; leave: () => void }) {
  const [project, setP] = useState<Project | null>(null), [jobs, setJobs] = useState<Job[]>([]), [media, setMedia] = useState<Media[]>([]), [frames, setFrames] = useState<Dict<string>>({}), [status, setStatus] = useState<Dict>({}), [settings, setSettings] = useState<Dict>({}), [shot, pick] = useState<string | null>(null), [saving, setSaving] = useState<'saved' | 'saving' | 'failed'>('saved'), [dlg, setDlg] = useState<'' | 'settings' | 'rename'>('')
  const [tab, setTab] = useState(() => location.hash.split('/')[2] || 'script'); const queue = useRef<Dict>({}), timer = useRef(0), rev = useRef(0), prev = useRef<Dict<string>>({}), flight = useRef(Promise.resolve())
  const reload = useCallback(async () => { try { const p = await api<Project>('GET', `/projects/${id}`); rev.current = p.script_rev; setP(p) } catch (e) { say((e as Error).message, true); if ((e as ApiError).status === 404) leave() } }, [id, say, leave])
  const refreshMedia = useCallback(async () => setMedia(await api('GET', `/projects/${id}/media`)), [id]); const refreshFrames = useCallback(async () => setFrames(await api('GET', `/projects/${id}/previews`)), [id])
  const refreshJobs = useCallback(async () => { const j = await api<Job[]>('GET', `/projects/${id}/jobs`); const was = prev.current; prev.current = Object.fromEntries(j.map(x => [x.id, x.status])); setJobs(j); if (j.some(x => was[x.id] && was[x.id] !== x.status) ) { refreshMedia(); const d = j.find(x => was[x.id] === 'running' && x.status !== 'running' && x.status !== 'cancelled'); d && d.kind !== 'previews' && say(d.status === 'done' ? `${{ movie: 'Your movie is finished', audio: 'The voice track is ready', still: 'The picture is ready', portrait: 'The portraits are ready' }[d.kind as string]}. Find it in the Library.` : d.error ?? 'A job stopped.', d.status !== 'done') } if (j.some(x => x.kind === 'previews' && (x.status === 'running' || was[x.id] === 'running'))) refreshFrames() }, [id, refreshMedia, refreshFrames, say])
  useEffect(() => { reload(); refreshMedia().catch(() => {}); refreshFrames().catch(() => {}); refreshJobs().catch(() => {}); api('GET', '/settings').then(setSettings).catch(() => {}) }, [reload, refreshMedia, refreshFrames, refreshJobs])
  const active = jobs.some(j => j.status === 'running'); useEffect(() => { const f = () => { if (!document.hidden) { refreshJobs().catch(() => {}); api('GET', '/status').then(setStatus).catch(() => {}) } }; f(); const t = setInterval(f, active ? 4000 : 20000); return () => clearInterval(t) }, [active, refreshJobs])
  const flush = useCallback(() => { clearTimeout(timer.current); const part = queue.current; queue.current = {}; if (!Object.keys(part).length) return flight.current; setSaving('saving'); flight.current = flight.current.then(async () => { try { const r = await api('PUT', `/projects/${id}`, 'script' in part ? { ...part, script_rev: rev.current } : part); rev.current = r.script_rev; setP(p => p && { ...p, ...('script' in part ? { script_rev: r.script_rev } : {}), updated: r.updated }); setSaving('saved') } catch (e) { setSaving('failed'); say((e as Error).message, true); if ((e as ApiError).status === 0) queue.current = { ...part, ...queue.current }; else if (!('script' in part)) reload() } }); return flight.current }, [id, say, reload])
  const save = useCallback((part: Dict, now = false) => { setP(p => p && { ...p, ...part }); queue.current = { ...queue.current, ...part }; clearTimeout(timer.current); if (now) flush(); else { setSaving('saving'); timer.current = window.setTimeout(flush, 900) } }, [flush])
  useEffect(() => { const f = (e: BeforeUnloadEvent) => { if (Object.keys(queue.current).length) { flush(); e.preventDefault() } }; addEventListener('beforeunload', f); return () => { removeEventListener('beforeunload', f); flush() } }, [flush])
  const go = useCallback((t: string) => { setTab(t); history.replaceState(null, '', `#/${id}/${t}`) }, [id]); useEffect(() => { history.replaceState(null, '', `#/${id}/${tab}`) }, [id, tab])
  const run = useCallback(async (kind: string, options: Dict = {}) => { try { await flush(); const j = await api<Job>('POST', `/projects/${id}/jobs`, { kind, options }); await refreshJobs(); return j } catch (e) { say((e as Error).message, true) } }, [id, flush, refreshJobs, say])
  const value = useMemo<Studio | null>(() => project && ({ cat, project, setProject: f => setP(p => p && f(p)), save, reload: async () => { await flush(); await reload() }, jobs, refreshJobs, run, media, refreshMedia, frames, refreshFrames, status, say, shot, pick: x => { pick(x); if (x && !['board', 'cut'].includes(tab)) go('board') }, settings, go }), [project, cat, save, reload, flush, jobs, refreshJobs, run, media, refreshMedia, frames, refreshFrames, status, say, shot, settings, tab, go])
  if (!value || !project) return <main><p>Opening the film…</p></main>
  const Page = (TABS.find(t => t[0] === tab) ?? TABS[0])[2]; const busy = jobs.find(j => j.status === 'running')
  return <StudioContext.Provider value={value}><div className="shell"><header className="bar"><div className="name"><Btn kind="quiet" onClick={async () => { await flush(); leave() }}>Films</Btn><Btn kind="quiet" title="Rename this film" onClick={() => setDlg('rename')}>{project.name}</Btn></div>
    <div className="tabs" role="tablist" aria-label="Stages">{TABS.map(([k, l]) => <button key={k} role="tab" aria-selected={k === tab} onClick={() => go(k)}>{l}</button>)}</div>
    <div className="lights"><span role="status">{saving === 'saved' ? 'Saved' : saving === 'saving' ? 'Saving…' : <button className="btn quiet" onClick={flush}>Not saved. Try again</button>}</span>{busy ? <button className="btn quiet" onClick={() => go('master')}>{busy.stage_label} {Math.round(busy.progress * 100)}%</button> : <span className="long">{status.render ? (status.gpu ? 'Renderer on (GPU)' : 'Renderer on') : 'Renderer off'}</span>}<Btn kind="quiet" onClick={() => setDlg('settings')}>Settings</Btn></div></header>
    <main key={tab}><Page /></main><Strip />
    {dlg === 'settings' && <Settings value={settings} onChange={setSettings} status={status} onClose={() => setDlg('')} />}
    {dlg === 'rename' && <Dialog title="Rename film" onClose={() => setDlg('')}><form className="stack" onSubmit={e => { e.preventDefault(); const n = String(new FormData(e.currentTarget).get('n')).trim(); if (n) { save({ name: n }, true); setDlg('') } }}><input name="n" aria-label="Film name" defaultValue={project.name} maxLength={120} autoFocus /><div className="row end"><Btn kind="go" type="submit">Rename</Btn></div></form></Dialog>}
  </div></StudioContext.Provider>
}

function App() {
  const [auth, setAuth] = useState<Dict | null>(null), [cat, setCat] = useState<Dict | null>(null), [open, setOpen] = useState<string | null>(() => location.hash.split('/')[1] || null), [toast, setToast] = useState<{ m: string; bad?: boolean } | null>(null); const t = useRef(0)
  const say = useCallback((m: string, bad = false) => { clearTimeout(t.current); setToast({ m, bad }); t.current = window.setTimeout(() => setToast(null), bad ? 12000 : 6000) }, [])
  const check = useCallback(() => api('GET', '/auth/session').then(setAuth).catch(e => { setAuth({ signed_in: false, configured: true }); say(e.message, true) }), [say])
  useEffect(() => { setSignedOut(() => { setAuth(a => ({ ...a, signed_in: false })); setCat(null) }); check() }, [check]); useEffect(() => { if (auth?.signed_in) api('GET', '/catalog').then(setCat).catch(e => say(e.message, true)) }, [auth?.signed_in, say])
  const leave = useCallback(() => { setOpen(null); history.replaceState(null, '', '#') }, []); if (!auth) return null
  const note = toast && <div className={'toast' + (toast.bad ? ' bad' : '')} role="alert"><span>{toast.m}</span><button onClick={() => setToast(null)}>Dismiss</button></div>
  if (!auth.signed_in) return <><SignIn onIn={check} configured={auth.configured} />{note}</>
  if (!cat) return <main><p>Loading…</p>{note}</main>
  return <>{open ? <Workspace key={open} id={open} cat={cat} say={say} leave={leave} /> : <><header className="bar"><div className="name" style={{ padding: '0 .4rem' }}>StudioVoice</div><div style={{ flex: 1 }} /><div className="lights"><span className="long">{auth.email}</span><Btn kind="quiet" onClick={async () => { try { await api('POST', '/auth/logout') } catch (e) { say((e as Error).message, true) } location.hash = ''; setCat(null); check() }}>Sign out</Btn></div></header><Films open={x => { history.replaceState(null, '', `#/${x}/script`); setOpen(x) }} say={say} /></>}{note}</>
}
createRoot(document.getElementById('root')!).render(<App />)

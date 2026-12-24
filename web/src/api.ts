export type Dict<T = any> = Record<string, T>
export interface Line { id: string; speaker: string; text: string; delivery?: string | null; extension?: string | null; emotion: string; language: string }
export interface Shot { id: string; index: number; size: string; move: string; height: string; subject: string | null; over: string | null; cast: string[]; action: string; dialogue: Line[]; acts: Dict<{ clip: string; emotion: string }>; seconds: number; transition: string; transition_out?: string; note: string; prompt?: string; disabled?: boolean; edited?: string[]; clip?: Clip | null }
export interface Clip { media: string; name: string; seconds: number; width: number; height: number; has_sound: boolean; sound: 'clip' | 'voices'; fit: 'fill' | 'fit'; gain: number; say: [number, number] }
export interface Scene { id: string; index: number; heading: string; place: string; time: string; location: string; interior: boolean; location_guessed: boolean; weather: string; mood: string; cast: string[]; shots: Shot[]; artwork?: string | null }
export interface Board { scenes: Scene[]; warnings: { line: number; message: string }[]; shot_count: number; seconds: number; script_rev: number; kept_edits?: number; lost_clips?: string[] }
export interface Character extends Dict { id: string; name: string; gender: 'female' | 'male'; gender_confirmed: boolean; age: number; description: string; voices: Dict<string>; references: Dict[]; photo?: Dict | null; model?: Dict | null }
export interface Project { id: string; name: string; script: string; script_rev: number; storyboard: Board | null; characters: Character[]; edit: Dict; sound: Dict; master: Dict; translations: Dict<Dict<string>>; pace: string; updated: number; stats: Dict }
export interface Media { id: string; kind: string; name: string; size: number; created: number; url: string; poster?: string; key: string; meta: Dict; content_type: string }
export interface Job extends Dict { id: string; kind: string; status: string; stage: string; stage_label: string; progress: number; remaining: number | null; elapsed: number; error: string | null; outputs: string[]; done: Dict<number>; total: Dict<number>; waiting_for_worker: boolean }

export class ApiError extends Error { constructor(public status: number, message: string) { super(message) } }
const csrf = () => document.cookie.split('; ').find(c => c.startsWith('sv_csrf='))?.slice(8) ?? ''
export let onSignedOut = () => {}
export const setSignedOut = (f: () => void) => { onSignedOut = f }

async function raw(method: string, path: string, body?: any): Promise<Response> {
  let r: Response
  try {
    r = await fetch('/api' + path, { method, credentials: 'same-origin', headers: { 'X-CSRF-Token': csrf(), ...(body && !(body instanceof FormData) ? { 'Content-Type': 'application/json' } : {}) }, body: body ? (body instanceof FormData ? body : JSON.stringify(body)) : undefined })
  } catch { throw new ApiError(0, 'Cannot reach the StudioVoice server. Check your connection; nothing you typed is lost.') }
  if (!r.ok) {
    const d = await r.json().catch(() => ({}))
    if (r.status === 401 && !path.startsWith('/auth/')) onSignedOut()
    throw new ApiError(r.status, typeof d.detail === 'string' ? d.detail : `The server answered with error ${r.status}.`)
  }
  return r
}
export const api = async <T = any>(method: string, path: string, body?: any): Promise<T> => { const r = await raw(method, path, body); return r.status === 204 ? (undefined as T) : r.json() }
export const blob = async (method: string, path: string, body?: any) => (await raw(method, path, body)).blob()

/** Upload with progress. Big files go directly to cloud storage when the server offers it. */
export const upload = async (pid: string, kind: string, file: File, note = '', onProgress: (p: number) => void = () => {}): Promise<Media> => {
  if (file.size > 24e6) {
    const s = await api('POST', `/projects/${pid}/media/session`, { kind, name: file.name, size: file.size })
    if (s.url) {
      await new Promise<void>((ok, bad) => { const x = new XMLHttpRequest(); x.open('PUT', s.url); x.setRequestHeader('Content-Type', s.content_type); x.upload.onprogress = e => e.lengthComputable && onProgress(e.loaded / e.total); x.onload = () => x.status < 300 ? ok() : bad(new ApiError(x.status, 'Cloud storage refused the upload.')); x.onerror = () => bad(new ApiError(0, 'The upload was interrupted. Try again.')); x.send(file) })
      return api<Media>('POST', `/uploads/${s.id}/complete`)
    }
  }
  return direct(pid, kind, file, note, onProgress)
}
const direct = (pid: string, kind: string, file: File, note: string, onProgress: (p: number) => void) => new Promise<Media>((ok, bad) => {
  const f = new FormData(); f.append('kind', kind); f.append('note', note); f.append('file', file)
  const x = new XMLHttpRequest(); x.open('POST', `/api/projects/${pid}/media`); x.setRequestHeader('X-CSRF-Token', csrf())
  x.upload.onprogress = e => e.lengthComputable && onProgress(e.loaded / e.total)
  x.onload = () => { try { const d = JSON.parse(x.responseText); x.status < 300 ? ok(d) : bad(new ApiError(x.status, d.detail ?? 'The upload was refused.')) } catch { bad(new ApiError(x.status, 'The upload was refused.')) } }
  x.onerror = () => bad(new ApiError(0, 'The upload was interrupted. Try again.')); x.send(f)
})
export const clock = (s: number) => { s = Math.max(0, Math.round(s)); const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60; return (h ? `${h}:${String(m).padStart(2, '0')}` : `${m}`) + ':' + String(s % 60).padStart(2, '0') }
export const about = (s: number) => s < 90 ? `${Math.max(1, Math.round(s))} sec` : s < 5400 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} hours`
export const bytes = (n: number) => n > 1e9 ? (n / 1e9).toFixed(2) + ' GB' : n > 1e6 ? (n / 1e6).toFixed(1) + ' MB' : Math.max(1, Math.round(n / 1e3)) + ' KB'

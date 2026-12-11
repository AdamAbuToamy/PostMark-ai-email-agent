/** Bounded per-tab list snapshots. Never caches bodies, credentials or actions. */
const PREFIX = 'postmark:mailbox-list:v1:'
const MAX_AGE_MS = 180_000
const MAX_ENTRIES = 24
const MAX_CHARS = 750_000
const MAX_ENTRY_CHARS = 150_000
interface Snapshot { at: number; value: unknown }
const memory = new Map<string, Snapshot>()
let generation = 0
function storage(): Storage | undefined {
  try { return globalThis.sessionStorage } catch { return undefined }
}
function eligible(url: string): boolean {
  if (!url.startsWith('/') || url.startsWith('//')) return false
  const path = url.split('?')[0]
  if (/^\/api\/category-mailbox\/(personal|university)\/[^/]+$/.test(path)) return true
  if (/^\/api\/mail-management\/(personal|university)\/messages$/.test(path)) return true
  return path === '/api/messages' && ['personal', 'university'].includes(new URLSearchParams(url.split('?')[1]).get('account_id') ?? '')
}
function listShape(url: string, value: unknown): boolean {
  const path = url.split('?')[0]
  if (path === '/api/messages' || path.endsWith('/categories')) return Array.isArray(value)
  if (!value || typeof value !== 'object') return false
  const list = value as {items?: unknown; counts?: unknown; total?: unknown}
  return Array.isArray(list.items) && typeof list.counts === 'object' && list.counts !== null && typeof list.total === 'number'
}
export function mailboxCacheGeneration(): number { return generation }
export function lastMailboxSnapshot<T>(url: string): T | undefined {
  if (!eligible(url)) return undefined
  let entry = memory.get(url)
  if (!entry) {
    try {
      const raw = storage()?.getItem(PREFIX + url)
      if (raw && raw.length <= MAX_ENTRY_CHARS) {
        const parsed = JSON.parse(raw) as Snapshot
        if (typeof parsed.at === 'number' && parsed.value !== null && typeof parsed.value === 'object') entry = parsed
      }
    } catch { /* Storage is optional; network reads remain authoritative. */ }
  }
  if (!entry || !listShape(url, entry.value) || Date.now() - entry.at > MAX_AGE_MS || entry.at > Date.now()) {
    memory.delete(url)
    try { storage()?.removeItem(PREFIX + url) } catch { /* Optional storage. */ }
    return undefined
  }
  memory.set(url, entry)
  return entry.value as T
}
export function saveMailboxSnapshot(url: string, value: unknown, startedGeneration: number): void {
  if (!eligible(url) || !listShape(url, value) || startedGeneration !== generation) return
  const entry = { at: Date.now(), value }
  try {
    const raw = JSON.stringify(entry)
    if (raw.length > MAX_ENTRY_CHARS) return
    memory.delete(url); memory.set(url, entry)
    while (memory.size > MAX_ENTRIES) memory.delete(memory.keys().next().value!)
    const session = storage()
    if (!session) return
    const saved: { key: string; at: number; size: number }[] = []
    for (let i = 0; i < session.length; i++) {
      const key = session.key(i)
      if (!key?.startsWith(PREFIX) || key === PREFIX + url) continue
      const text = session.getItem(key) ?? ''
      let at = 0
      try { at = JSON.parse(text).at ?? 0 } catch { /* Corrupt entries are evicted first. */ }
      saved.push({ key, at, size: text.length })
    }
    saved.sort((a, b) => a.at - b.at)
    let total = saved.reduce((sum, item) => sum + item.size, raw.length)
    while (saved.length && (saved.length >= MAX_ENTRIES || total > MAX_CHARS)) {
      const oldest = saved.shift()!
      session.removeItem(oldest.key); memory.delete(oldest.key.slice(PREFIX.length)); total -= oldest.size
    }
    session.setItem(PREFIX + url, raw)
  } catch { /* Quota/security failures cannot prevent a successful read. */ }
}
export function invalidateMailboxSnapshots(): void {
  generation++; memory.clear()
  try {
    const session = storage()
    if (!session) return
    for (let i = session.length - 1; i >= 0; i--) {
      const key = session.key(i)
      if (key?.startsWith(PREFIX)) session.removeItem(key)
    }
  } catch { /* Optional storage. */ }
}

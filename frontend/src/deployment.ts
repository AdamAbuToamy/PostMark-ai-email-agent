/** Build-time prefix; standalone installations keep their existing root paths. */
export const appBase = (import.meta.env?.BASE_URL ?? '/').replace(/\/$/, '')
export function appURL(path: string, base = appBase): string {
  if (!base || !path.startsWith('/') || path.startsWith('//') || path === base || path.startsWith(base + '/')) return path
  return base + path
}
export function appFetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  if (typeof input === 'string') return globalThis.fetch(appURL(input), init)
  return globalThis.fetch(input, init)
}
/** getRandomValues works on private HTTP too; never replace randomness with Math.random. */
export function randomID(): string {
  if (globalThis.crypto.randomUUID) return globalThis.crypto.randomUUID()
  const bytes = globalThis.crypto.getRandomValues(new Uint8Array(16))
  bytes[6] = (bytes[6] & 15) | 64
  bytes[8] = (bytes[8] & 63) | 128
  const hex = Array.from(bytes, value => value.toString(16).padStart(2, '0')).join('')
  return `${hex.slice(0,8)}-${hex.slice(8,12)}-${hex.slice(12,16)}-${hex.slice(16,20)}-${hex.slice(20)}`
}

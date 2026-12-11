import { appFetch as fetch } from '../deployment.ts'
interface ReadOptions {
  signal?: AbortSignal
  headers?: HeadersInit
  fetcher?: typeof fetch
  attemptMs?: number
  backoffMs?: number
}
class HttpReadError extends Error {
  readonly status: number
  constructor(status: number, message: string) { super(message); this.status = status }
}
function pause(ms: number, signal?: AbortSignal): Promise<void> {
  if (ms <= 0) { signal?.throwIfAborted(); return Promise.resolve() }
  return new Promise((resolve, reject) => {
    signal?.throwIfAborted()
    const aborted = () => { clearTimeout(timer); signal?.removeEventListener('abort', aborted); reject(signal?.reason) }
    const timer = setTimeout(() => { signal?.removeEventListener('abort', aborted); resolve() }, ms)
    signal?.addEventListener('abort', aborted, { once: true })
  })
}
/** Idempotent local reads only: bounded transport retry, never a write replay. */
export async function readJson<T>(url: string, options: ReadOptions = {}): Promise<T> {
  const fetcher = options.fetcher ?? fetch
  for (let attempt = 0; ; attempt++) {
    options.signal?.throwIfAborted()
    const deadline = new AbortController()
    const timer = setTimeout(() => deadline.abort(new DOMException('Local read timed out', 'TimeoutError')), options.attemptMs ?? 5000)
    const signal = options.signal ? AbortSignal.any([options.signal, deadline.signal]) : deadline.signal
    try {
      const response = await fetcher(url, { signal, headers: options.headers })
      if (!response.ok) {
        const details = await response.json().catch(() => null)
        throw new HttpReadError(response.status, typeof details?.detail === 'string' ? details.detail : `Local service returned HTTP ${response.status}`)
      }
      return await response.json() as T
    } catch (error) {
      if (options.signal?.aborted) throw options.signal.reason ?? error
      const retryable = error instanceof HttpReadError ? [502, 503, 504].includes(error.status) :
        error instanceof TypeError || error instanceof SyntaxError || error instanceof DOMException && ['TimeoutError', 'AbortError'].includes(error.name)
      if (attempt >= 1 || !retryable) throw error
    } finally { clearTimeout(timer) }
    await pause(options.backoffMs ?? 150, options.signal)
  }
}

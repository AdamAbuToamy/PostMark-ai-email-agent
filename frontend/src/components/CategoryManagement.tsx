import { appFetch as fetch } from '../deployment.ts'
import { lastMailboxSnapshot, invalidateMailboxSnapshots } from '../api/mailboxCache'
import { useEffect, useState } from 'react'
import { Check, ChevronRight, FolderOpen, Lightbulb, RefreshCw, X } from 'lucide-react'
import type { AccountId } from '../api/emails'
import { mailboxApi, readLocal, type Category } from '../api/mailboxes'
import { getCategoryIcon } from './categoryIcons'
import {SuggestedSections} from './SuggestedSections'
import {CategoryActions} from './CategoryActions'
import { AccountSelect } from './AccountSelect'
interface Proposal { id: number; name: string; reason: string; status: string; icon_key: string }
interface Props { account: AccountId; onAccountChange: (account: AccountId) => void; onCategoriesChanged: (categories: Category[]) => void; onOpen: (id: string) => void; revision: number }

export function CategoryManagement({ account, onAccountChange, onCategoriesChanged, onOpen, revision }: Props) {
  const [result, setResult] = useState<{ key: string; categories: Category[]; proposals: Proposal[] } | null>(() => { const categories=lastMailboxSnapshot<Category[]>(`/api/category-mailbox/${account}/categories`); return categories ? {key:'snapshot',categories,proposals:[]} : null })
  const [error, setError] = useState('')
  const [busyId, setBusyId] = useState<number | null>(null)
  const [notice, setNotice] = useState('')
  const [retry, setRetry] = useState(0)
  const key = `${account}:${revision}:${retry}`
  useEffect(() => {
    const controller = new AbortController()
    let retryTimer: ReturnType<typeof setTimeout> | undefined
    let failures = 0
    const load = () => {
      mailboxApi.categories(account, controller.signal).then(categories => {
        if (controller.signal.aborted) return
        setResult({ key, categories, proposals: [] }); setError(''); onCategoriesChanged(categories)
        // Legacy suggestions cannot delay the current tree or its merge cards.
        if (!categories.some(c => c.kind === 'root')) {
          void readLocal<Proposal[]>('/api/categories/proposals', controller.signal).then(proposals => {
            if (!controller.signal.aborted) setResult(current => current?.key === key ? { ...current, proposals } : current)
          }).catch(() => { /* Current categories remain usable. */ })
        }
      }).catch(err => {
        if (controller.signal.aborted) return
        setError(err instanceof Error ? err.message : 'Unable to load categories')
        if (failures < 3) retryTimer = setTimeout(load, 1500 * 2 ** failures++)
      })
    }
    load()
    return () => { clearTimeout(retryTimer); controller.abort() }
  }, [account, key])
  async function review(proposal: Proposal, action: 'approve' | 'reject') {
    if (busyId !== null) return
    setBusyId(proposal.id); setError(''); setNotice('')
    try {
      const response = await fetch(`/api/categories/proposals/${proposal.id}/${action}`, { method: 'POST', headers: { 'X-Email-Agent-Action': 'category-review' } })
      if (!response.ok) throw new Error(`Unable to ${action} suggestion (${response.status}). Please reload and try again.`)
      invalidateMailboxSnapshots()
      const [categories, proposals] = await Promise.all([mailboxApi.categories(account), readLocal<Proposal[]>('/api/categories/proposals')])
      setResult({ key, categories, proposals }); onCategoriesChanged(categories)
      setNotice(action === 'approve' ? `${proposal.name} is ready. Find it in navigation.` : `${proposal.name} suggestion dismissed.`)
    } catch (err) { setError(err instanceof Error ? err.message : 'Unable to save decision') }
    finally { setBusyId(null) }
  }
  const pending = result?.proposals.filter(proposal => proposal.status === 'pending') ?? []
  const visibleCategories=result?.categories.filter(c=>!result.categories.some(n=>n.kind==='root')||c.kind==='root'||c.id==='other')??[]
  const loading = result?.key !== key
  return <section className="v5-category-settings" aria-label="Category management">
    <div className="v5-settings-intro"><AccountSelect account={account} onChange={onAccountChange} /></div>
    {notice && <p className="v5-mailbox-feedback" role="status">{notice}</p>}
    {error && <div className="v5-mailbox-feedback error" role="alert">{error}<button className="v5-small-button" onClick={() => setRetry(value => value + 1)}>Try again</button></div>}
    {loading && !result && !error ? <div className="v5-empty" role="status"><RefreshCw className="v5-spinning" size={20} />Loading categories…</div> : result && <>
      <CategoryActions key={account} account={account} categories={result.categories} onChanged={()=>{setRetry(v=>v+1)}}/>
      <div className="v5-settings-section-title"><h3><FolderOpen size={17} />Active categories</h3><span>{visibleCategories.length}</span></div>
      <div className="v5-category-grid">{visibleCategories.map(category => {
        const Icon = getCategoryIcon(category.icon_key)
        return <button className="v5-category-tile" key={category.id} onClick={() => onOpen(category.id)}><span className="v5-category-icon"><Icon size={21} strokeWidth={1.6} /></span><span><strong>{category.name}</strong><small>{category.counts ? `${category.counts.all} ${category.counts.all === 1 ? 'message' : 'messages'}` : 'No count reported'}</small></span><ChevronRight size={16} /></button>
      })}</div>
      {result.categories.some(c=>c.kind==='root'||c.review_inbox)&&<SuggestedSections account={account} onChanged={()=>{setRetry(v=>v+1)}}/>}
      {pending.length>0&&!result.categories.some(c=>c.kind==='root')&&<><div className="v5-settings-section-title"><h3><Lightbulb size={17} />Other suggestions</h3><span>{pending.length ? `${pending.length} to review` : 'All caught up'}</span></div>
      <div className="v5-suggestion-list">{pending.length === 0 ? <div className="v5-suggestion-empty"><Check size={19} /><div><strong>You’re all set.</strong><p>New category suggestions will appear here for you to review.</p></div></div> : pending.map(proposal => {
        const Icon = getCategoryIcon(proposal.icon_key)
        return <article className="v5-suggestion" key={proposal.id}><span className="v5-category-icon"><Icon size={21} /></span><div className="v5-suggestion-copy"><strong>{proposal.name}</strong><p>{proposal.reason}</p></div><div className="v5-suggestion-actions"><button className="v5-small-button primary" disabled={busyId !== null} onClick={() => void review(proposal, 'approve')}><Check size={14} />{busyId === proposal.id ? 'Saving…' : 'Approve'}</button><button className="v5-small-button" disabled={busyId !== null} onClick={() => void review(proposal, 'reject')}><X size={14} />Dismiss</button></div></article>
      })}</div></>}
    </>}
  </section>
}

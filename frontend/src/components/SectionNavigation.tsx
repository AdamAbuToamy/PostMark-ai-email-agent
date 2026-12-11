import { appURL } from '../deployment.ts'
import { ChevronRight, Folder, Layers } from 'lucide-react'
import type { AccountId } from '../api/emails'
import type { MailboxResult } from '../api/mailboxes'

type Branch = NonNullable<MailboxResult['published_sections']>[number]
export function SectionNavigation({ account, total, unsectioned, branches, selected, onSelect }: {
  account: AccountId
  total: number
  unsectioned: number
  branches: Branch[]
  selected: string
  onSelect: (value: 'all' | 'unresolved') => void
}) {
  return <section className="pm-section-navigation" aria-label="Sections">
    <div className="pm-section-navigation-heading"><h3>Sections</h3><span>Choose a section to see its messages and sub-sections.</span></div>
    <div className="pm-section-scope" role="group" aria-label="Section view">
      <button aria-pressed={selected === 'all'} onClick={() => onSelect('all')}>All <span>{total}</span></button>
      <button aria-pressed={selected === 'unresolved'} onClick={() => onSelect('unresolved')}>Unsectioned <span>{unsectioned}</span></button>
    </div>
    {branches.length > 0 ? <nav className="pm-section-grid" aria-label="Open a section">{branches.map(branch => <a key={branch.id} href={appURL(`/categories/${encodeURIComponent(branch.id)}?account=${account}`)}>
      <span className="pm-section-folder"><Folder size={20} aria-hidden="true" /></span>
      <span className="pm-section-caption"><strong>{branch.name}</strong><small>{branch.count.toLocaleString()} messages{Boolean(branch.child_count) && <> · <Layers size={12} aria-hidden="true" /> {branch.child_count} sub-section{branch.child_count === 1 ? '' : 's'}</>}</small></span>
      <ChevronRight size={18} aria-hidden="true" />
    </a>)}</nav> : <p className="pm-section-empty">No sub-sections here yet. Messages can remain directly in this section.</p>}
  </section>
}

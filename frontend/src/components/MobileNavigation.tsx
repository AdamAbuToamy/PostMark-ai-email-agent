import {useEffect, useState} from 'react'
import {MoreHorizontal, type LucideIcon} from 'lucide-react'
import type {Page} from '../routing'
import {DrawIcon} from './DrawIcon'
import {FocusPanel} from './Inspector'

interface Item {id: Page; title: string; icon: LucideIcon; kind?: string}
const PRIMARY = ['inbox', 'categories', 'ai-activity']
const SECONDARY = ['organization', 'review', 'cleanup-review', 'trash', 'spam', 'subscriptions', 'sync-history', 'settings']

/** A small labelled thumb bar; the desktop dock keeps its existing layout. */
export function MobileNavigation({items, page, onOpen}: {items: Item[]; page: Page; onOpen: (page: Page) => void}) {
  const [open, setOpen] = useState(false)
  useEffect(() => {
    const desktop = window.matchMedia('(min-width: 781px)')
    const resized = () => { if (desktop.matches) setOpen(false) }
    desktop.addEventListener('change', resized)
    return () => desktop.removeEventListener('change', resized)
  }, [])
  const go = (destination: Page) => { setOpen(false); onOpen(destination) }
  const secondary = SECONDARY.flatMap(id => items.filter(item => item.id === id))
  const categories = items.filter(item => item.id.startsWith('category:') || ['bills', 'jobs', 'courses', 'promotions'].includes(item.id))
  const inCategory = page.startsWith('category:') || ['bills', 'jobs', 'courses', 'promotions'].includes(page)
  return <>
    <nav className="pm-mobile-nav" aria-label="Mobile navigation">
      {PRIMARY.flatMap(id => items.filter(item => item.id === id)).map(item => <button type="button" key={item.id}
        aria-label={item.title} aria-current={page === item.id || item.id === 'categories' && inCategory ? 'page' : undefined} onClick={() => go(item.id)}>
        <DrawIcon icon={item.icon} size={22}/><span>{item.id === 'ai-activity' ? 'Activity' : item.title}</span>
      </button>)}
      <button type="button" aria-label="More pages" aria-haspopup="dialog" aria-expanded={open}
        aria-current={!PRIMARY.includes(page) && !inCategory ? 'page' : undefined} onClick={() => setOpen(true)}>
        <MoreHorizontal size={23}/><span>More</span>
      </button>
    </nav>
    {open && <FocusPanel title="Your workspace" onClose={() => setOpen(false)}>
      <div className="pm-mobile-destinations">
        <nav aria-label="More pages">{secondary.map(item => <button type="button" key={item.id}
          aria-current={page === item.id ? 'page' : undefined} onClick={() => go(item.id)}>
          <DrawIcon icon={item.icon} size={22}/><span dir="auto">{item.title}</span>
        </button>)}</nav>
        {categories.length > 0 && <><h3>Mail categories</h3><nav aria-label="Mail categories">{categories.map(item =>
          <button type="button" key={item.id} aria-current={page === item.id ? 'page' : undefined} onClick={() => go(item.id)}>
            <DrawIcon icon={item.icon} size={22}/><span dir="auto">{item.title}</span>
          </button>)}</nav></>}
      </div>
    </FocusPanel>}
  </>
}

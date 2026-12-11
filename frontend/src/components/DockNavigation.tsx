import {useEffect,useRef,useState} from 'react'
import type {LucideIcon} from 'lucide-react'
import {DrawIcon} from './DrawIcon'
import {MobileNavigation} from './MobileNavigation'
import type {Page} from '../routing'
interface Item {id:Page;title:string;icon:LucideIcon;count?:number;kind?:string}
const FIXED=['inbox','categories','organization','review','cleanup-review','trash','spam','ai-activity','subscriptions','settings']
export function DockNavigation({items,page,onOpen}:{items:Item[];page:Page;onOpen:(page:Page)=>void}){
 const [open,setOpen]=useState(false),closeTimer=useRef<ReturnType<typeof setTimeout>|null>(null)
 const canonical=items.some(item=>item.kind==='root')
 const categories=items.filter(item=>canonical?item.kind==='root':item.id.startsWith('category:')||['bills','jobs','courses','promotions'].includes(item.id))
 const cancelClose=()=>{if(closeTimer.current){clearTimeout(closeTimer.current);closeTimer.current=null}}
 useEffect(()=>()=>{if(closeTimer.current)clearTimeout(closeTimer.current)},[])
 function row(item:Item){return <button key={item.id} className={`v5-nav-item ${page===item.id?'active':''}`} title={item.title} aria-label={item.title} aria-current={page===item.id?'page':undefined}
  aria-expanded={item.id==='categories'?open:undefined} aria-controls={item.id==='categories'?'dock-categories':undefined}
  onClick={()=>{cancelClose();if(item.id==='categories'&&!window.matchMedia('(hover:hover)').matches){setOpen(v=>!v);return}setOpen(false);onOpen(item.id)}}
  onFocus={()=>{if(item.id==='categories'){cancelClose();setOpen(true)}}}
  onMouseEnter={()=>{cancelClose();if(item.id==='categories'&&window.matchMedia('(hover:hover)').matches)setOpen(true)}}>
  <DrawIcon icon={item.icon} size={22}/><span className="pm-nav-label" dir="auto">{item.title}</span>
 </button>}
 return <><MobileNavigation items={items} page={page} onOpen={onOpen}/><div className="pm-dock-shell" onMouseEnter={cancelClose} onMouseLeave={()=>{if(window.matchMedia('(hover:hover)').matches){cancelClose();closeTimer.current=setTimeout(()=>setOpen(false),250)}}} onBlur={event=>{if(!event.currentTarget.contains(event.relatedTarget))setOpen(false)}} onKeyDown={event=>{if(event.key==='Escape')setOpen(false)}}>
  {open&&<nav id="dock-categories" className="pm-dock-categories" aria-label="Categories" onMouseEnter={cancelClose}><div className="pm-dock-category-heading"><span>Categories</span><button onClick={()=>{cancelClose();setOpen(false);onOpen('categories')}}>Manage categories</button></div>{categories.every(c=>c.id==='category:other')&&<p className="v5-actions-note">No approved categories yet. Review the new suggestions.</p>}<div className="pm-dock-category-items">{categories.map(row)}</div></nav>}
  <nav className="pm-dock" aria-label="Quick navigation">{FIXED.flatMap(id=>items.filter(item=>item.id===id)).map(row)}</nav>
 </div></>
}

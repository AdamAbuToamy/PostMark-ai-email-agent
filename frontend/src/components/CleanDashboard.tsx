import {useEffect,useState} from 'react'
import {ArrowDownLeft,ArrowUpRight,ArrowRight,RefreshCw} from 'lucide-react'
import type {AccountId,EmailMessage} from '../api/emails'
import {readLocal} from '../api/mailboxes'
import {AccountSelect} from './AccountSelect'
import {MailboxMessageRow} from './MailboxMessageRow'
import {MailActionQueue} from './MailActionQueue'
import {MailManagementView} from './MailManagement'
interface Movement {action_id:string;message_id:string;subject:string|null;sender:string|null;internal_date_ms:number;operation:string;movement:'from_spam'|'from_trash'|'to_trash'|'restored';status:string;performed_at:string;source:string;detail?:{labels_after?:string[];labels_before?:string[]}}
interface Movements {items:Movement[];total:number;next_offset:number|null;movement_counts:Record<string,number>}
type Direction='all'|'from_spam'|'from_trash'|'to_trash'|'pending'
export function CleanDashboard({account,onAccountChange,onOpen,onChanged,filter}:{account:AccountId;onAccountChange:(value:AccountId)=>void;onOpen:(message:EmailMessage)=>void;onChanged:()=>void;filter?:'eligible'|'protected'|'needs_review'|'history'}){
 const [review,setReview]=useState(!!filter&&filter!=='history'),[direction,setDirection]=useState<Direction>('all'),[search,setSearch]=useState(''),[offset,setOffset]=useState(0),[revision,setRevision]=useState(0)
 const [data,setData]=useState<Movements|null>(null),[failed,setFailed]=useState(false)
 useEffect(()=>{const c=new AbortController();let timer:ReturnType<typeof setTimeout>;let stopped=false
  async function read(){try{const q=new URLSearchParams({direction,search,offset:String(offset),limit:'25'}),v=await readLocal<Movements>(`/api/mail-management/${account}/movements?${q}`,c.signal,{attemptMs:12000});if(!stopped){setData(v);setFailed(false)}}catch{if(!stopped)setFailed(true)}finally{if(!stopped)timer=setTimeout(()=>{if(!document.hidden)void read();else timer=setTimeout(()=>void read(),30000)},30000)}}
  const first=setTimeout(()=>void read(),180);return()=>{stopped=true;c.abort();clearTimeout(first);clearTimeout(timer)}
 },[account,direction,search,offset,revision])
 function select(value:Direction){setDirection(value);setOffset(0);setData(null)}
 if(review)return <div className="pm-dashboard"><button className="v5-small-button" onClick={()=>setReview(false)}>← Back to Clean</button><MailManagementView account={account} onAccountChange={onAccountChange} onOpen={onOpen} onChanged={onChanged} view={filter==='protected'?'protected':filter==='needs_review'?'needs_review':'eligible'}/></div>
 const folder=(r:Movement)=>{const target=r.source==='recovery'||r.detail?.labels_after?.includes('INBOX')?'Inbox':'Mailbox';return r.movement==='to_trash'?[r.detail?.labels_before?.includes('INBOX')?'Inbox':r.detail?.labels_before?.includes('SPAM')?'Spam':'Mailbox','Trash']:r.movement==='from_spam'?['Spam',target]:r.movement==='from_trash'?['Trash',target]:['Spam / Trash',target]}
 return <section className="pm-dashboard pm-clean-dashboard" aria-label="Clean activity">
  <header className="pm-settings-account"><span>Gmail movements</span><AccountSelect account={account} onChange={onAccountChange}/></header>
  <div className="pm-dashboard-kpis pm-clean-kpis">{[{id:'from_spam',label:'Out of Spam',icon:ArrowUpRight},{id:'from_trash',label:'Out of Trash',icon:ArrowUpRight},{id:'to_trash',label:'Moved to Trash',icon:ArrowDownLeft}].map(({id,label,icon:Icon})=><button className="pm-dashboard-kpi" key={id} aria-pressed={direction===id} onClick={()=>select(id as Direction)}><span><Icon size={18}/>{label}</span><strong>{data?(data.movement_counts[id]??0).toLocaleString():'—'}</strong></button>)}</div>
  <MailActionQueue account={account}/>
  <section className="pm-dashboard-panel"><header><nav className="pm-dashboard-tabs" aria-label="Movement history"><button aria-pressed={direction!=='pending'} onClick={()=>select('all')}>Completed</button><button aria-pressed={direction==='pending'} onClick={()=>select('pending')}>Needs verification</button></nav><div className="pm-toolbar"><button className="v5-small-button" onClick={()=>setReview(true)}>Review mail</button><button className="v5-small-button" aria-label="Refresh movements" onClick={()=>setRevision(v=>v+1)}><RefreshCw size={15}/></button></div></header>
   <input className="pm-clean-search" aria-label="Search movements" placeholder="Search sender or subject" value={search} onChange={e=>{setSearch(e.target.value);setOffset(0);setData(null)}}/>
   {failed&&<p role="status" className="pm-dashboard-foot">Reconnecting · saved history retained</p>}{!data&&!failed&&<div className="pm-dashboard-empty" role="status">Loading movements…</div>}
   {data?.items.map(row=>{const [from,to]=folder(row);return <article className="pm-movement-row" key={row.action_id+':'+row.message_id}><span className={`pm-movement-icon ${to==='Trash'?'is-trash':''}`}>{to==='Trash'?<ArrowDownLeft size={20}/>:<ArrowUpRight size={20}/>}</span><MailboxMessageRow message={{id:row.message_id,account_id:account,sender:row.sender??'',subject:row.subject??'Message unavailable',internal_date_ms:row.internal_date_ms}} onOpen={onOpen}/><div className="pm-movement-result"><strong>{from}<ArrowRight size={13}/>{to}</strong><time dateTime={row.performed_at.replace(' ','T')+'Z'}>{new Date(row.performed_at.replace(' ','T')+'Z').toLocaleString()}</time>{row.status!=='succeeded'&&<small>{row.status.replaceAll('_',' ')}</small>}</div></article>})}
   {data?.items.length===0&&<div className="pm-dashboard-empty">{direction==='pending'?'No operations awaiting verification':'No verified movements yet'}</div>}
   {data&&<footer className="pm-dashboard-foot"><span>{data.total.toLocaleString()} movements</span><div className="pm-toolbar"><button className="v5-small-button" disabled={!offset} onClick={()=>{setData(null);setOffset(Math.max(0,offset-25))}}>Previous</button><button className="v5-small-button" disabled={data.next_offset==null} onClick={()=>{setOffset(data.next_offset??0);setData(null)}}>Next</button></div></footer>}
  </section>
 </section>
}
import {useEffect,useState} from 'react'
import {Bell,X} from 'lucide-react'
import {createPortal} from 'react-dom'
import type {AccountId} from '../api/emails'
import {readLocal} from '../api/mailboxes'
interface Summary {count:number;ids:string[]}
export function ProposalNotifications({account,onOpen,noticeHost}:{account:AccountId;onOpen:()=>void;noticeHost:HTMLElement|null}){
 const storage=`postmark:proposal-notices:${account}`
 const [data,setData]=useState<Summary>({count:0,ids:[]})
 const [seen,setSeen]=useState<string[]>(()=>{try{const saved:unknown=JSON.parse(localStorage.getItem(storage)??'[]');return Array.isArray(saved)?saved.filter((id):id is string=>typeof id==='string'):[]}catch{return []}})
 useEffect(()=>{const c=new AbortController();let reading=false
  async function refresh(){if(document.hidden||reading)return;reading=true;try{const value=await readLocal<Summary>(`/api/taxonomy/${account}?summary_only=true`,AbortSignal.any([c.signal,AbortSignal.timeout(8000)]));if(!Number.isInteger(value.count)||value.count<0||!Array.isArray(value.ids)||!value.ids.every(id=>typeof id==='string'))return;if(!c.signal.aborted)setData(previous=>previous.count===value.count&&previous.ids.join()===value.ids.join()?previous:value)}catch{/* Preserve the last verified notification count. */}finally{reading=false}}
  void refresh();const timer=setInterval(()=>void refresh(),30000);return()=>{c.abort();clearInterval(timer)}
 },[account])
 const fresh=data.ids.filter(id=>!seen.includes(id)).length
 function acknowledge(){setSeen(data.ids);try{localStorage.setItem(storage,JSON.stringify(data.ids))}catch{/* Session dismissal still works. */}}
 function open(){acknowledge();onOpen()}
 return <><button className="v5-small-button" aria-label={`Category proposals: ${data.count}`} title="Category proposals" onClick={open}><Bell size={18}/>{data.count>0&&<span>{data.count}</span>}</button>
 {fresh>0&&noticeHost&&createPortal(<aside className="pm-proposal-notice" role="status"><Bell size={18}/><span>{fresh===1?'New category proposal':`${fresh} new category proposals`}</span><button className="v5-small-button" onClick={open}>Review</button><button className="pm-icon-button" aria-label="Dismiss category notification" onClick={acknowledge}><X size={16}/></button></aside>,noticeHost)}</>
}

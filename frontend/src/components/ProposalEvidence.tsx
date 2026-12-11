import { appURL } from '../deployment.ts'
import {useEffect,useState} from 'react'
import type {AccountId} from '../api/emails'
import {readLocal} from '../api/mailboxes'

interface EvidenceDetails {name:string;reason:string;total:number;next_offset?:number|null;messages:{id:string;subject:string;sender:string;date_ms:number|null;purpose:string|null;evidence:{field:string;quote:string}[];changed:boolean}[]}
export function ProposalEvidence({account,id,fingerprint,reasonLabel='Why this category'}:{account:AccountId;id:string;fingerprint:string;reasonLabel?:string}){
 const [more,setMore]=useState(false)
 const [data,setData]=useState<EvidenceDetails|null>(null),[error,setError]=useState(''),[retry,setRetry]=useState(0)
 useEffect(()=>{
  const controller=new AbortController()
  void readLocal<EvidenceDetails>(`/api/taxonomy/${account}/proposals/${encodeURIComponent(id)}/evidence`,AbortSignal.any([controller.signal,AbortSignal.timeout(10000)]))
   .then(value=>{if(!controller.signal.aborted)setData(value)})
   .catch(e=>{if(!controller.signal.aborted)setError(e instanceof Error?e.message:'Supporting messages unavailable')})
  return()=>controller.abort()
 },[account,id,fingerprint,retry])
 if(error&&!data)return <div role="alert">{error}<button className="v5-small-button" onClick={()=>{setData(null);setError('');setRetry(v=>v+1)}}>Retry</button></div>
 if(!data)return <p role="status">Loading supporting messages…</p>
 async function loadMore(){if(!data||data.next_offset==null||more)return;setMore(true);setError('');try{const next=await readLocal<EvidenceDetails>(`/api/taxonomy/${account}/proposals/${encodeURIComponent(id)}/evidence?offset=${data.next_offset}`,AbortSignal.timeout(10000));setData(previous=>previous?{...next,messages:[...previous.messages,...next.messages.filter(item=>!previous.messages.some(old=>old.id===item.id))]}:next)}catch(e){setError(e instanceof Error?e.message:'Evidence page unavailable')}finally{setMore(false)}}
 return <div className="pm-proposal-evidence">
  <section className="pm-evidence-reason"><small>{reasonLabel}</small><h3 dir="auto">{data.name}</h3>{data.reason&&<p dir="auto">{data.reason}</p>}</section>
  <p className="v5-actions-note">{data.messages.length===data.total?`${data.total} supporting messages`:`Showing ${data.messages.length} of ${data.total} supporting messages`}</p>
  <div className="pm-evidence-messages">{data.messages.map(message=><article key={message.id} className="pm-evidence-message">
   <header><h3 dir="auto">{message.subject}</h3>{message.date_ms?<time dateTime={new Date(message.date_ms).toISOString()}>{new Date(message.date_ms).toLocaleDateString()}</time>:null}</header>
   {message.sender&&<p className="pm-evidence-sender" dir="auto">{message.sender}</p>}
   {message.purpose&&<p dir="auto">{message.purpose.replaceAll('_',' ')}</p>}
   {message.changed?<p role="status">Message changed since this proposal. Refresh before approval.</p>:message.evidence.length?message.evidence.map((e,i)=><blockquote key={i} dir="auto"><small>{e.field==='history_context'?'Earlier thread':e.field==='subject'?'Subject':'Message excerpt'}</small><p>{e.quote}</p></blockquote>):<p className="v5-actions-note">No saved quotation available. Open the message to review it.</p>}
   <a className="v5-small-button" href={appURL(`/inbox?account=${account}&message=${encodeURIComponent(message.id)}`)}>Open message</a>
  </article>)}</div>
  {error&&<p role="alert">{error}</p>}
  {data.next_offset!=null&&<button className="v5-small-button" disabled={more} onClick={()=>void loadMore()}>{more?'Loading…':'Show more messages'}</button>}
 </div>
}

import {useEffect,useState} from 'react'
import type {AccountId} from '../api/emails'
import {readLocal} from '../api/mailboxes'
export interface MailQueue {observed_at:number;review:{pending:number;state:string;next_attempt_at:number|null};restore:{queued:number;state:string;next_attempt_at?:number|null;needs_verification:number};trash:{queued:number;state:string;next_attempt_at?:number|null;needs_verification?:number}}
export function MailActionQueueView({queue:q}:{queue:MailQueue}){
 const states:Record<string,string>={ready:'Ready',waiting_review_retry:'Retry scheduled',waiting_provider:'Waiting for provider',busy:'Provider in use',paused:'Paused',queued:'Ready',waiting_gmail_retry:'Retry scheduled',authorization_required:'Reconnect Gmail'}
 return <section className="pm-queue-grid" aria-label="Gmail action queue">{[
  {label:'Spam / Trash review',count:q.review.pending,state:q.review.state,at:q.review.next_attempt_at},
  {label:'To Inbox',count:q.restore.queued,state:q.restore.state,at:q.restore.next_attempt_at},
  {label:'To Trash',count:q.trash.queued,state:q.trash.state,at:q.trash.next_attempt_at},
 ].map(row=><article key={row.label}><span>{row.label}</span><strong>{row.count.toLocaleString()}</strong><small>{states[row.state]??row.state}</small>{row.at&&row.at>Date.now()/1000+1?<time dateTime={new Date(row.at*1000).toISOString()}>Next attempt · {new Date(row.at*1000).toLocaleString()}</time>:row.state==='waiting_provider'?<small>Reset time unavailable</small>:null}</article>)}{q.restore.needs_verification+(q.trash.needs_verification??0)>0&&<span role="status">{q.restore.needs_verification+(q.trash.needs_verification??0)} awaiting Gmail verification</span>}</section>
}export function MailActionQueue({account}:{account:AccountId}){
 const [queue,setQueue]=useState<MailQueue|null>(null),[failed,setFailed]=useState(false)
 useEffect(()=>{let stopped=false;const controller=new AbortController();setQueue(null);setFailed(false)
 const read=()=>readLocal<{queue?:MailQueue}>('/api/mail-recovery/'+account,AbortSignal.any([controller.signal,AbortSignal.timeout(10000)]),{attemptMs:8000}).then(v=>{if(!stopped){setQueue(v.queue??null);setFailed(false)}}).catch(()=>{if(!stopped)setFailed(true)})
 void read();const timer=setInterval(()=>{if(!document.hidden)void read()},30000)
 return()=>{stopped=true;controller.abort();clearInterval(timer)}},[account])
 return queue?<><MailActionQueueView queue={queue}/>{failed&&<small role="status">Queue refresh delayed; showing the last verified status.</small>}</>:failed?<p role="status">Gmail queue status temporarily unavailable.</p>:null
}

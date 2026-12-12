import { appURL } from '../deployment.ts'
import {activityStatus} from './activityStatus'
import {Inspector} from './Inspector'
export interface MailActivity {
 id:number;account:string;provider:string;model:string;phase:string;started_at:number;finished_at:number|null;duration:number|null;verified:boolean;category_changes:number|null;error_code:string|null
 messages:{id:string;subject:string;preview:string;body_complete:boolean;summary:string|null;evidence:{quote:string}[];decision:{category_id:string;category_name:string;changed:boolean}|null}[]
}
export function ModelActivityChat({events}:{events:MailActivity[]}){
 const rows=[...events].sort((a,b)=>b.started_at-a.started_at).slice(0,6)
 return <div className="pm-model-chat" role="log" aria-label="Live analysis conversation" aria-live="polite" aria-relevant="additions text">
  {!rows.length&&<small>Waiting for the next recorded task…</small>}
  {rows.map(row=><article className="pm-model-chat-task" key={row.id}>
   <header><strong><bdi>{row.provider} · {row.model}</bdi></strong><small>{row.account==='personal'?'Personal':'University'} · <time>{new Date(row.started_at*1000).toLocaleTimeString()}</time></small></header>
   {row.messages.map(message=><div key={message.id}>
    <div className="pm-chat-mail"><a dir="auto" href={appURL(`/inbox?account=${row.account}&message=${encodeURIComponent(message.id)}`)}>{message.subject}</a><Inspector><summary>Email preview</summary><p dir="auto">{message.preview||'Content not available.'}</p>{!message.body_complete&&<small>Content incomplete</small>}</Inspector></div>
    {(message.decision||message.summary)&&<div className="pm-chat-decision"><strong>{message.decision?<>{message.decision.changed?'Saved to':'Kept in'} <bdi>{message.decision.category_name}</bdi></>:'Analysis saved'}</strong>{message.summary&&<p dir="auto">{message.summary}</p>}{message.evidence.length>0&&<Inspector><summary>Supporting evidence</summary>{message.evidence.map((e,i)=><blockquote dir="auto" key={i}>{e.quote}</blockquote>)}</Inspector>}</div>}
   </div>)}
   {!row.messages.length&&<small>Message details are not available for this recorded task.</small>}
   <footer className={row.phase==='analyzing'?'is-running':''}><span>{activityStatus(row.phase,row.error_code)}</span>{row.duration!=null&&<small>{row.duration.toFixed(1)}s</small>}{row.finished_at&&<time>{new Date(row.finished_at*1000).toLocaleTimeString()}</time>}</footer>
  </article>)}
 </div>
}

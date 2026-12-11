import {useEffect,useState} from 'react'
import {Inspector} from './Inspector'
import {readLocal} from '../api/mailboxes'
import type {AccountId} from '../api/emails'
interface Attempt {trace_id:string;provider:string;model:string;status:string;seconds:number|null;cost_usd:number|null;error_code:string|null;historical_detail_complete:boolean;route:{task_role?:string;prompt_digest?:string;reason?:string};validation:{verified?:boolean;validation_issues?:number}}
interface Trace {attempts:Attempt[];coverage_note:string;current_reasoning:{primary_intent?:string;confidence?:number;analysis_reason?:string};current_assignment:{category_id:string;source:string}|null}
export function DecisionTrace({account,id}:{account:AccountId;id:string}){
 const [open,setOpen]=useState(false),[value,setValue]=useState<Trace|null>(null),[error,setError]=useState('')
 useEffect(()=>{
  if(!open)return
  const controller=new AbortController()
  readLocal<Trace>(`/api/decision-traces/${account}/${encodeURIComponent(id)}`,controller.signal).then(value=>{if(!controller.signal.aborted){setValue(value);setError('')}}).catch(e=>{if(!controller.signal.aborted)setError(e instanceof Error?e.message:'Trace unavailable')})
  return()=>controller.abort()
 },[open,account,id])
 return <Inspector className="v5-technical-details" onToggle={event=>setOpen(event.currentTarget.open)}><summary>Why this classification?</summary>{error&&<p role="alert">{error}</p>}{!value&&!error&&<p role="status">Loading trace…</p>}{value&&<div dir="auto"><p>{value.current_reasoning.primary_intent}</p><p>{value.current_assignment?.category_id} · {value.current_assignment?.source}</p>{value.current_reasoning.analysis_reason&&<p>{value.current_reasoning.analysis_reason}</p>}{value.attempts.length===0&&<p>No model attempts are recorded for this message. Analysis cannot be confirmed from this history.</p>}{value.attempts.map(attempt=><section key={attempt.trace_id}><strong>{attempt.provider} / {attempt.model}</strong><p>{attempt.route.task_role??'Historical role unavailable'} · {attempt.status} · {attempt.seconds===null?'Duration not recorded':attempt.seconds.toFixed(2)+' s'}</p><p>{attempt.route.reason}</p><small>API request cost: {attempt.cost_usd==null?'Not recorded':attempt.cost_usd+' USD'}; excludes local hardware costs.</small>{attempt.error_code&&<p>{attempt.error_code}</p>}{!attempt.historical_detail_complete&&<small>Historical details for this attempt are incomplete.</small>}<Inspector><summary>Trace details</summary><pre dir="ltr">{JSON.stringify(attempt,null,2)}</pre></Inspector></section>)}<small>{value.coverage_note}</small></div>}</Inspector>
}

import {useControl,useActivity} from '../api/liveControl'
import type {AccountId} from '../api/emails'
import {Activity,CheckCheck,Clock3,Mail,FolderCheck} from 'lucide-react'
const number=(value:number|undefined)=>value===undefined?'—':value.toLocaleString()
export function ActivityOverview({account}:{account:AccountId}){
 const {data,failed}=useControl(account)
 const personal=useActivity('personal'),university=useActivity('university')
 const review=data?.progress.review,live=data?.activity
 const total=review?.total,analyzed=review?.analyzed,assigned=review?.assigned??review?.complete
 const percent=(value:number|undefined)=>total&&value!==undefined?Math.min(100,value/total*100):0
 const active=[...(personal.data?.active??[]),...(university.data?.active??[])]
 return <div className="pm-dashboard-overview">
  <div className="pm-dashboard-kpis">{[
   {label:'Messages',value:total,icon:Mail},
   {label:'Analyzed',value:analyzed,icon:Activity,percentage:percent(analyzed)},
   {label:'Classified',value:assigned,icon:FolderCheck,percentage:percent(assigned)},
   {label:'Awaiting approval',value:review?.awaiting_approval,icon:CheckCheck},
  ].map(({label,value,icon:Icon,percentage})=><article className="pm-dashboard-kpi" key={label}><span><Icon size={17}/>{label}</span><strong>{number(value)}</strong>{percentage!==undefined&&<><small>{total?percentage.toFixed(1)+'%':'—'}</small><progress max={100} value={percentage} aria-label={label}/></>}</article>)}</div>
  <section className="pm-dashboard-panel"><header><h2><Activity size={18}/> Live models</h2><span className="pm-status-pill">{active.length} running</span></header><div className="pm-model-tiles">{active.map(run=><article className="pm-model-tile" key={run.account+':'+run.id}><span className="pm-status-dot is-working"/><div><strong>{run.provider} <small>{run.model}</small></strong><span>{run.account==='university'?'University':'Personal'} · {run.task}</span></div><span>{run.message_count} mail</span></article>)}{!active.length&&<div className="pm-dashboard-empty"><Clock3 size={20}/><strong>{live?.state??'Checking activity…'}</strong></div>}</div></section>
  <div className="pm-dashboard-mini">{[['Waiting for AI',review?.needs_ai],['Waiting for content',review?.needs_body],['Gathering evidence',review?.awaiting_category],['Needs review',review?.needs_review]].map(([label,value])=><div key={label}><strong>{number(value as number|undefined)}</strong><span>{label}</span></div>)}</div>
  <footer className="pm-dashboard-foot"><span>{data?.engine.free_only?'Free only':'Account policy'} · Local AI {data?.engine.local_enabled===true?'On':data?.engine.local_enabled===false?'Off':'—'}</span><span>{data?.observed_at?`Updated ${new Date(data.observed_at*1000).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'})}`:'Loading progress…'}{(failed||data?.stale)&&' · Reconnecting'}</span></footer>
 </div>
}
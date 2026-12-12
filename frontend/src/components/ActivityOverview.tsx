import {useControl,useActivity,useActivityClock,invalidateControl} from '../api/liveControl'
import type {AccountId} from '../api/emails'
import {activitySnapshot,recentActivity} from '../api/activitySnapshot'
import {Activity,CheckCheck,Clock3,Mail,FolderCheck} from 'lucide-react'
const number=(value:number|undefined)=>value===undefined?'—':value.toLocaleString()
export function ActivityOverview({account}:{account:AccountId}){
 const {data,failed}=useControl(account)
 const personal=useActivity('personal'),university=useActivity('university')
 const selected=account==='personal'?personal:university
 const observed=Date.now()/1000
 const recent=(timestamp:number|undefined)=>recentActivity(timestamp,observed)
 const {live,total,analyzed,assigned}=activitySnapshot(selected,data,observed)
 const review=data?.progress.review
 const percent=(value:number|undefined)=>total&&value!==undefined?Math.min(100,value/total*100):0
 const available=[personal,university].flatMap(feed=>!feed.failed&&feed.data&&recent(feed.data.refreshed_at)?feed.data.active:[])
 const now=useActivityClock(available.length>0)
 const active=available.filter(run=>(run.lease_until??run.started_at+120)>now/1000)
 const allFeedsFresh=[personal,university].every(feed=>!feed.failed&&recent(feed.data?.refreshed_at))
 const runLabel=allFeedsFresh?`${active.length} running`:active.length?`${active.length} running · updating`:'Updating…'
 const cooldowns=new Map<string,{reason:string;retry:number}>()
 for(const wait of live?.provider_waits??[])if(wait.retry_at>now/1000&&!active.some(run=>run.provider===wait.provider)){
  const previous=cooldowns.get(wait.provider)
  if(!previous||wait.retry_at>previous.retry)cooldowns.set(wait.provider,{reason:wait.reason,retry:wait.retry_at})
 }
 return <div className="pm-dashboard-overview">
  {(failed||personal.failed||university.failed)&&<div role="status" className="pm-dashboard-foot">Activity refresh failed. Retrying automatically. <button type="button" onClick={()=>{invalidateControl('personal');invalidateControl('university')}}>Retry now</button></div>}
  <div className="pm-dashboard-kpis">{[
   {label:'Messages',value:total,icon:Mail},
   {label:'Analyzed',value:analyzed,icon:Activity,percentage:percent(analyzed)},
   {label:'Classified',value:assigned,icon:FolderCheck,percentage:percent(assigned)},
   {label:'Awaiting approval',value:review?.awaiting_approval,icon:CheckCheck},
  ].map(({label,value,icon:Icon,percentage})=><article className="pm-dashboard-kpi" key={label}><span><Icon size={17}/>{label}</span><strong>{number(value)}</strong>{percentage!==undefined&&<><small>{total?percentage.toFixed(1)+'%':'—'}</small><progress max={100} value={percentage} aria-label={label}/></>}</article>)}</div>
  <section className="pm-dashboard-panel"><header><h2><Activity size={18}/> Live models</h2><span className="pm-status-pill">{runLabel}</span></header><div className="pm-model-tiles">{active.map(run=><article className="pm-model-tile" key={run.account+':'+run.id}><span className="pm-status-dot is-working"/><div><strong>{run.provider} <small>{run.model}</small></strong><span>{run.account==='university'?'University':'Personal'} · {run.task}</span></div><span>{run.message_count} mail</span></article>)}{!active.length&&<div className="pm-dashboard-empty"><Clock3 size={20}/><strong>{selected.failed?'Activity status unavailable':live?.state??'Checking activity…'}</strong></div>}</div></section>
  {!!cooldowns.size&&<div className="pm-dashboard-mini" aria-label="Current provider waits">{[...cooldowns].sort((a,b)=>a[1].retry-b[1].retry).map(([provider,wait])=><div key={provider}><strong>{provider}</strong><span>{wait.reason==='provider_rate_limited'?'Rate limit':wait.reason==='invalid_analysis_contract'?'Validation retry':'Provider retry'}</span><time dateTime={new Date(wait.retry*1000).toISOString()}>{new Date(wait.retry*1000).toLocaleString([], {month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'})}</time></div>)}</div>}
  <div className="pm-dashboard-mini">{[['Waiting for AI',review?.needs_ai],['Waiting for content',review?.needs_body],['Gathering evidence',review?.awaiting_category],['Needs review',review?.needs_review]].map(([label,value])=><div key={label}><strong>{number(value as number|undefined)}</strong><span>{label}</span></div>)}</div>
  <footer className="pm-dashboard-foot"><span>{data?.engine.free_only?'Free only':'Account policy'} · Local AI {data?.engine.local_enabled===true?'On':data?.engine.local_enabled===false?'Off':'—'}</span><span>{data?.observed_at?`Updated ${new Date(data.observed_at*1000).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'})}`:'Loading progress…'}{(failed||data?.stale)&&' · Reconnecting'}</span></footer>
 </div>
}

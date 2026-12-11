import { appURL } from '../deployment.ts'
import {MailActionQueue} from './MailActionQueue'
import {Inspector} from './Inspector'
import {LiveModels} from './LiveModels'
import {OrganizationWait} from './OrganizationWait'
import {useState} from 'react'
import {useControl,useActivityClock,type Execution} from '../api/liveControl'
import type {AccountId} from '../api/emails'
function stamp(value:number|null){return value?new Date(value*1000).toLocaleString():'Not recorded'}
function ActiveModel({run}:{run:Execution}){
 const now=useActivityClock(true,0,run.lease_until??run.started_at+120)
 const seconds=Math.max(0,Math.floor(now/1000-run.started_at)),expired=now/1000>=(run.lease_until??run.started_at+120)
 return <div className="pm-live-model"><span className={`pm-status-dot ${expired?'is-waiting':'is-working'}`}/><strong>{expired?'Interrupted — awaiting worker':`Working · ${run.provider} · ${run.model}`}</strong><span>{expired?'':`${run.task} · ${String(Math.floor(seconds/60)).padStart(2,'0')}:${String(seconds%60).padStart(2,'0')}`}</span><small>{run.account} · Started {stamp(run.started_at)}{run.routing_reason&&<> · {run.routing_reason}</>}</small></div>
}
export function HybridStatus({account,compact=false}:{account:AccountId;compact?:boolean}){return <><MailActionQueue key={'queue-'+account} account={account}/><AccountHybridStatus key={account} account={account} compact={compact}/></>}
function AccountHybridStatus({account,compact}:{account:AccountId;compact:boolean}){
 const {data:state,live,failed:error}=useControl(account)
 const [provider,setProvider]=useState('all')
 if(!state)return <section aria-label="Hybrid AI status" className="pm-operational-status">{live?.active?.map(run=><ActiveModel key={run.id} run={run}/>)}<p role="status">{error?'Progress read delayed; retrying automatically. Messages remain queued.':'Loading progress…'}</p></section>
 const p=state.progress,percent=p.total?p.organized/p.total*100:0,bodyPercent=p.total?p.bodies/p.total*100:0,a=state.activity
 const rows=(a.history??[]).filter(r=>provider==='all'||r.provider===provider),mode=state.engine.preference==='local'?'Local Only':state.engine.preference==='cloud'?'Cloud Preferred':state.engine.preference==='unknown'?'AI organization':'Automatic Hybrid'
 if(compact){
  const review=p.review
  const percentage=(value:number)=>review?.total?`${(value/review.total*100).toFixed(1)}%`:'—'
  return <section className="pm-operational-status pm-ai-overview" aria-label="Organization progress">
   {review?<><div className="pm-review-progress">{[
    {label:'Read & analyzed',done:review.analyzed,left:review.needs_ai},
    {label:'Assigned to approved categories',done:review.assigned??review.complete,left:review.total-(review.assigned??review.complete)},
   ].map(item=><article key={item.label}>
    <div className="pm-review-heading"><span>{item.label}</span><strong>{percentage(item.done)}</strong></div>
    <div className="pm-simple-progress" role="progressbar" aria-label={item.label} aria-valuemin={0} aria-valuemax={review.total||1} aria-valuenow={item.done}><span style={{width:review.total?`${item.done/review.total*100}%`:'0%'}}/></div>
    <small>{item.done.toLocaleString()} / {review.total.toLocaleString()} completed</small>
    <p><strong>{item.left.toLocaleString()}</strong> remaining · {percentage(item.left)}</p>
   </article>)}</div>
   {review.assigned!==undefined&&<dl className="pm-review-outcomes" aria-label="Classification status">
    <div><dt>Classified</dt><dd>{review.assigned.toLocaleString()}</dd></div>
    <div><dt>Awaiting approval</dt><dd>{(review.awaiting_approval??0).toLocaleString()}</dd></div>
    <div><dt>Awaiting a category</dt><dd>{(review.awaiting_category??0).toLocaleString()}</dd></div>
    <div className={(review.needs_review??0)>0?'needs-attention':''}><dt>Needs your review</dt><dd>{(review.needs_review??0)>0?<a href={appURL('/review?account='+account)}>{(review.needs_review??0).toLocaleString()}<span>Review messages →</span></a>:'0'}</dd></div>
   </dl>}
   <div className="pm-review-coverage"><div><strong>{review.total.toLocaleString()}</strong><span>Messages in this review</span></div><p>Excludes {review.excluded_trash.toLocaleString()} in Trash and {review.excluded_manual.toLocaleString()} manual decisions.</p>{review.needs_body>0&&<div className="pm-review-content-note"><strong>{review.needs_body.toLocaleString()}</strong><span>need readable content before analysis</span></div>}</div></>:<p role="status">Loading full review progress…</p>}
   <dl className="pm-engine-summary" aria-label="AI availability"><div><dt>Usage policy</dt><dd>{state.engine.free_only?'Free only':'Account policy'}</dd></div><div><dt>Local AI</dt><dd>{state.engine.local_enabled===false?'Disabled':state.engine.local}</dd></div><div><dt>{review?.policy?'Model availability':'Cloud availability'}</dt><dd>{a.model_availability?{ready:'Available',busy:'In use',cooldown:'Cooling down',unavailable:'Unavailable'}[a.model_availability]:state.engine.cloud_state}</dd></div></dl>
   {(error||state.stale)&&<small role="status">Last saved progress · {stamp(state.observed_at??null)} · refreshing…</small>}
   <LiveModels/>
  </section>
 }
 return <section aria-label="Hybrid AI status" className="pm-operational-status">
  <div className="pm-live-heading"><strong>{mode} · {state.engine.free_only===true?'Free only':state.engine.free_only===false?'Authorized scopes':'Policy status unavailable'}</strong><small>Local: {state.engine.local} · Cloud routes: {state.engine.cloud_state}</small></div>
  <LiveModels/>
  <div className="pm-secondary-metrics"><div><strong>{p.organized.toLocaleString()} · {percent.toFixed(1)}%</strong><span>Primary category assigned</span></div><div><strong>{p.waiting_ai.toLocaleString()}</strong><span>Waiting for AI</span></div><div><strong>{state.latest_verified_classification?new Date(state.latest_verified_classification.updated_at.replace(' ','T')+'Z').toLocaleTimeString():'—'}</strong><span>Last verified classification</span></div></div>
  {!a.active.length&&<OrganizationWait value={a}/>}
  <Inspector><summary>Processing details</summary>
  {a.active.length?<><ActiveModel key={a.active[0].id} run={a.active[0]}/>{a.active.length>1&&<Inspector><summary>{a.active.length-1} more active</summary>{a.active.slice(1).map(r=><ActiveModel key={r.id} run={r}/>)}</Inspector>}</>:<p className="pm-live-idle"><span className={`pm-status-dot ${['Waiting','Queued','Waiting for capacity','Waiting for provider','Rate limited','Memory constrained'].includes(a.state)?'is-waiting':''}`}/>{a.state==='Disabled'||a.state==='Paused'?'AI paused':['Waiting for capacity','Waiting for provider','Rate limited','Memory constrained'].includes(a.state)?a.state:a.state==='Queued'?'Queued':a.state==='Idle'?'AI idle':'Waiting for an available model'}</p>}
  {!a.active.length&&<OrganizationWait value={a}/>}
  <div className="pm-progress-label"><strong>Primary category coverage · {percent.toFixed(1)}%</strong><small>{p.organized.toLocaleString()} / {p.total.toLocaleString()} known messages</small></div>
  <div className="pm-segmented-progress" role="progressbar" aria-label="Organization of known messages" aria-valuemin={0} aria-valuemax={p.total||1} aria-valuenow={p.organized}>{[['organized',p.organized],['gmail',p.waiting_gmail],['ai',p.waiting_ai],['blocked',p.failed_blocked],['retained',p.retained_other??0]].map(([kind,count])=><span key={kind} className={`is-${kind}`} style={{width:`${p.total?Number(count)/p.total*100:0}%`}}/>)}</div>
  <dl className="pm-progress-counts" aria-label="Mailbox progress">{[['Discovered',state.sync.discovered],['Bodies available',p.bodies],['Organized',p.organized],['Waiting for Gmail',p.waiting_gmail],['Waiting for AI',p.waiting_ai],['Failed / blocked',p.failed_blocked],['Analyzed · remains Other',p.retained_other??0]].map(([label,count])=><div key={label}><dt>{label}</dt><dd>{Number(count).toLocaleString()}</dd></div>)}</dl>
  <small className="pm-progress-note">Denominator: unique discovered or locally indexed messages. Content available: {bodyPercent.toFixed(1)}%. {!state.sync.inventory_complete&&'Historical discovery continues.'}</small>
  <div className="pm-live-heading"><small>{a.completed_1h} successful inferences · last hour by request start</small><small>Last verified category: {state.latest_verified_classification?new Date(state.latest_verified_classification.updated_at.replace(' ','T')+'Z').toLocaleString():'Not recorded'}</small><small>Last inference success: {stamp(a.last_successful_inference??null)}</small></div>
  <small className="pm-progress-note">Last verified: {stamp(state.observed_at??null)}{(error||state.stale)&&' · Refresh delayed; retrying automatically.'}{state.stale_sections?.includes('engine')&&' · Provider status refresh delayed.'}</small>
  <Inspector className="pm-activity-history"><summary>AI Activity History</summary><label>Provider <select value={provider} onChange={e=>setProvider(e.target.value)}><option value="all">All</option>{[...new Set((a.history??[]).map(r=>r.provider))].map(p=><option key={p}>{p}</option>)}</select></label><div className="pm-history-scroll">{rows.map(r=><article key={r.id}><strong>{r.provider} · {r.model}</strong><small>{r.account??account} · {r.task} · {r.result}</small><small>Start {stamp(r.started_at)} · Finish {stamp(r.finished_at)} · {r.duration===null?'Duration not recorded':`${r.duration.toFixed(1)}s`}</small><small>Saved category changes: {r.category_changes??'Not recorded'} · Tokens {r.input_tokens??'—'} / {r.output_tokens??'—'} · Cost {r.cost_usd===null?'Unknown':`$${r.cost_usd}`}</small></article>)}</div></Inspector>
 </Inspector>
 </section>
}

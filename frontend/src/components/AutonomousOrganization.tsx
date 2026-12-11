import { appURL } from '../deployment.ts'
import {MetricCards} from './MetricCards'
import {Inspector} from './Inspector'
import {OrganizationWait,type RuntimeWait} from './OrganizationWait'
import {useEffect,useState} from 'react'
import {ArrowRight,ArrowDown,CheckCircle2,Plus,Clock3} from 'lucide-react'
import type {AccountId} from '../api/emails'
import {readLocal} from '../api/mailboxes'
import {getCategoryIcon} from './categoryIcons'
interface Monitor extends RuntimeWait {
 runtime_state?:string;
 taxonomy_mode?:string;section_counts?:Record<string,number>;observed_at:number;backlog:number;state:'active'|'queued'|'rate_limited'|'paused'|'blocked'|'idle'
 windows:Record<string,{exits:number;entries:number}>
 transition_sources:Record<string,{verified:number;automatic:number;manual:number}>;verified_rate_per_minute:number
 session:{started_at:number;exits:number}|null;trend:{at:number;total:number}[]
 events:{id:number;at:string;kind:string;source:string;destination:string;verified:boolean}[]
 published_24h:number;rolled_back_24h:number
 publications:{event_id:number;category_id:string;name:string;icon_key:string;created_at:string;automatic:boolean;status:string;assigned_at_commit:number;assigned_now:number;evidence:string}[]
 lifecycle:{id:number;stage:string;reason:string;created_at:string}[];group_state:{provider:string;state:string;checked_at:number}[]
 active:{provider:string;model:string;started_at:number;lease_until:number;task:string}[];waiting:{reason:string;count:number}[]
 verified_non_other_1h:number
}
const stamp=(s:string)=>new Date(s.replace(' ','T')+'Z').toLocaleString()
const labels={active:'Processing',queued:'Queued',rate_limited:'Rate limited',paused:'Paused',blocked:'Waiting for eligible analysis',idle:'Idle'}
export function AutonomousOrganization({account,compact=false}:{account:AccountId;compact?:boolean}){
 const [data,setData]=useState<Monitor|null>(null),[error,setError]=useState(false),[now,setNow]=useState(()=>Date.now())
 useEffect(()=>{let stopped=false;let timer:ReturnType<typeof setTimeout>;const controller=new AbortController();async function update(){try{const value=await readLocal<Monitor>(`/api/hybrid/${account}/organization-monitor`,AbortSignal.any([controller.signal,AbortSignal.timeout(6000)]));if(!stopped){setData(value);setNow(Date.now());setError(false)}}catch{if(!stopped)setError(true)}finally{if(!stopped)timer=setTimeout(()=>void update(),8000)}}void update();return()=>{stopped=true;controller.abort();clearTimeout(timer)}},[account])
 useEffect(()=>{if(!data?.active.length)return;const timer=setInterval(()=>setNow(Date.now()),1000);return()=>clearInterval(timer)},[data?.active.length])
 if(!data)return <section className={`pm-autonomy-monitor ${compact?'is-compact':''}`} aria-label="Autonomous Organization"><h3>Organization</h3><p role="status">{error?'Status unavailable · retrying':'Loading activity…'}</p></section>
 const active=error?[]:data.active.filter(a=>a.lease_until*1000>now&&now/1000-data.observed_at<30)
 const hour=data.transition_sources['1h'],delta=data.backlog-(data.trend[0]?.total??data.backlog)
 return <section className={`pm-autonomy-monitor ${compact?'is-compact':''}`} aria-label="Autonomous Organization">
  <div className="pm-autonomy-heading"><h3>{compact?'From Other':'Organization'}</h3>{!compact&&<span className={`pm-autonomy-state ${active.length?'is-active':''}`} role="status">{active.length&&<i className="pm-autonomy-running"/>}{error?'Status unavailable':active.length?'Processing':data.state==='active'?'Refreshing execution status':data.runtime_state??labels[data.state]}</span>}</div>
  {error&&<small>Showing {new Date(data.observed_at*1000).toLocaleTimeString()} · retrying automatically</small>}
  {!compact&&!active.length&&<OrganizationWait value={data}/>}
  <MetricCards items={[
   {label:'Verified moves · last hour',value:hour.verified.toLocaleString(),tone:'green'},
   {label:'Remaining in Other',value:data.backlog.toLocaleString(),note:`${delta>0?'+':''}${delta} over the last hour`},
   {label:`${data.taxonomy_mode==='canonical'?'Sections':'Categories'} · last 24h`,value:data.published_24h.toLocaleString(),note:data.rolled_back_24h?`${data.rolled_back_24h} rolled back`:undefined},
   {label:'Move rate · last 5 min',value:`${data.verified_rate_per_minute.toFixed(1)}/min`}
  ]}/>
  {!compact&&active.length>0&&<div className="pm-autonomy-runtime">{active.map(a=><span key={a.provider+a.model}><bdi>{a.provider} · {a.model}</bdi> · {Math.max(0,Math.floor((now-a.started_at*1000)/1000))}s</span>)}</div>}
  <div className="pm-panel-heading pm-recent-heading"><h4>Recent moves</h4><a href={appURL(`/ai-activity?account=${account}`)}>Model activity</a></div>
  <div className="pm-autonomy-events" role="list" aria-label="Recent organization events">{data.events.slice(0,4).map(e=>{const Icon=e.kind==='entry'?ArrowDown:e.verified?CheckCircle2:ArrowRight;return <div className="pm-autonomy-event" role="listitem" key={e.id}><Icon size={16} aria-hidden="true"/><div><span>{e.kind==='exit'?<>Moved to <bdi title={e.destination}>{e.destination}</bdi></>:'Entered Other'}</span><small>{e.source==='manual'?'Manual':'Automatic'} · <time title={stamp(e.at)}>{new Date(e.at.replace(' ','T')+'Z').toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'})}</time></small></div></div>})}{!data.events.length&&<small>No recent moves.</small>}</div>
  <Inspector className="pm-autonomy-diagnostics"><summary>Activity history</summary>
   <MetricCards items={[{label:'Automatic moves · last hour',value:hour.automatic},{label:'Manual moves · last hour',value:hour.manual},{label:'Entered Other · last hour',value:data.windows['1h'].entries},{label:'Verified outside Other · last hour',value:data.verified_non_other_1h}]}/>
   <p className="pm-caption">Verification reflects application checks, not an independent accuracy audit.</p>
   {data.session&&<p className="pm-caption">{data.session.exits} exits this session · started {new Date(data.session.started_at*1000).toLocaleTimeString()}</p>}
   <h3>Recent transitions</h3><div className="pm-event-list">{data.events.map(e=><div className="pm-history-row" key={e.id}><span>{e.kind==='exit'?`Moved to ${e.destination}`:'Entered Other'}</span><small>{e.source} · {stamp(e.at)}</small></div>)}</div>
   <Inspector><summary>Category publication journal</summary>{data.publications.map(p=>{const Icon=getCategoryIcon(p.icon_key);return <div className="pm-autonomy-event" key={`${p.event_id}-${p.category_id}`}><Icon size={16}/><div><a href={appURL(`/categories/${encodeURIComponent(p.category_id)}?account=${account}`)}><bdi>{p.name}</bdi></a><small>{p.automatic?'Automatic':'Manual'} · {p.status} · {stamp(p.created_at)}</small><small>{p.assigned_at_commit} assigned at publication · {p.assigned_now} now</small><Inspector><summary>Audit evidence</summary>{p.evidence}</Inspector></div></div>})}{!data.publications.length&&<small>No publication journal entries.</small>}</Inspector>
   <Inspector><summary>Category proposals and rejected plans</summary>{data.lifecycle.map((e,i)=><div className="pm-autonomy-event" key={`${e.id}-${i}`}><Plus size={15}/><div><span>{e.stage.replaceAll('_',' ')}</span><small>{stamp(e.created_at)} · {e.reason}</small></div></div>)}{!data.lifecycle.length&&<small>No recorded proposal activity.</small>}</Inspector>
   <Inspector><summary>Taxonomy and queue eligibility</summary>{data.group_state.map(g=><p key={g.provider}><bdi>{g.provider}</bdi> · {g.state.replaceAll('_',' ')}<small>Checked {new Date(g.checked_at*1000).toLocaleTimeString()}</small></p>)}{data.waiting.map(r=><p key={r.reason}>{r.reason.replaceAll('_',' ')} · {r.count}</p>)}</Inspector>
  </Inspector><small className="pm-autonomy-updated"><Clock3 size={12} aria-hidden="true"/> Updated {new Date(data.observed_at*1000).toLocaleTimeString()}</small>
 </section>
}

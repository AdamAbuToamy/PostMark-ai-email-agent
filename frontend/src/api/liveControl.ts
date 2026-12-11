import {useCallback,useEffect,useMemo,useState,useSyncExternalStore} from 'react'
import type {AccountId} from './emails'
import type {SyncStatus} from './controlCenter'
import {readLocal} from './mailboxes'
import type {MailActivity} from '../components/ModelActivityChat'
import type {RuntimeWait} from '../components/OrganizationWait'
export interface Execution {id:number;message_count?:number;account?:AccountId;routing_reason?:string;lease_until?:number;provider:string;model:string;task:string;started_at:number;finished_at:number|null;duration:number|null;result:string;category_changes:number|null;organization_verified:boolean|null;input_tokens:number|null;output_tokens:number|null;cost_usd:number|null}
export interface Activity extends RuntimeWait {model_availability?:'ready'|'busy'|'cooldown'|'unavailable';review_id?:string|null;policy?:string|null;message_counts?:{analyzed:number;assigned:number;total:number;ready:number;waiting_body:number;awaiting_approval:number;collecting_evidence:number;needs_review:number};active:Execution[];history?:Execution[];state:string;queued?:number;completed_1h?:number;last_successful_inference?:number|null;refreshed_at:number;mail_activity?:MailActivity[]}
export interface ReviewProgress {review_id?:string|null;policy?:string|null;total:number;assigned?:number;awaiting_approval?:number;awaiting_category?:number;needs_review?:number;analyzed:number;complete:number;needs_ai:number;needs_organization:number;needs_body:number;needs_primary:number;needs_details:number;waiting_grouping:number;excluded_trash:number;excluded_manual:number;denominator:string}
export interface Operational {observed_at?:number;stale?:boolean;stale_sections?:string[];account:AccountId;sync:SyncStatus;progress:{total:number;bodies:number;organized:number;waiting_gmail:number;waiting_ai:number;quality_review?:number;review?:ReviewProgress;failed_blocked:number;retained_other?:number;denominator:string};engine:{local:string;local_enabled?:boolean|null;cloud_state:string;preference:string;free_only:boolean};activity:Activity;latest_verified_classification?:{updated_at:string}|null}
interface Snapshot<T>{data:T|null;failed:boolean}
interface Channel<T>{snapshot:Snapshot<T>;listeners:Map<()=>void,boolean>;controller?:AbortController;timer?:ReturnType<typeof setTimeout>;visibility?:()=>void;dirty?:boolean}
const full=new Map<AccountId,Channel<Operational>>(),activity=new Map<AccountId,Channel<Activity>>()
function entry<T>(map:Map<AccountId,Channel<T>>,account:AccountId):Channel<T>{let value=map.get(account);if(!value){value={snapshot:{data:null,failed:false},listeners:new Map()};map.set(account,value)}return value}
function notify<T>(c:Channel<T>){for(const listener of c.listeners.keys())listener()}
function start<T>(c:Channel<T>,account:AccountId,kind:'full'|'activity'){
 if(document.hidden||!c.listeners.size||c.controller)return
 if(c.timer)clearTimeout(c.timer)
 const controller=new AbortController();c.controller=controller
 const mail=kind==='activity'&&[...c.listeners.values()].some(Boolean)
 const url=`/api/control/${account}${kind==='activity'?`?activity_only=true${mail?'&include_mail=true':''}`:''}`
 void readLocal<T>(url,AbortSignal.any([controller.signal,AbortSignal.timeout(kind==='full'?20000:4000)]),{attemptMs:kind==='full'?15000:3500}).then(data=>{
  if(controller.signal.aborted)return
  c.snapshot={data,failed:false};notify(c)
  if(kind==='full')try{sessionStorage.setItem('postmark:progress:v2:'+account,JSON.stringify(data))}catch{/* Optional snapshot only. */}
 }).catch(()=>{if(!controller.signal.aborted){c.snapshot={...c.snapshot,failed:true};notify(c)}}).finally(()=>{
  if(c.controller!==controller)return
  c.controller=undefined
  if(c.dirty){c.dirty=false;start(c,account,kind);return}
  if(c.listeners.size&&!document.hidden)c.timer=setTimeout(()=>start(c,account,kind),kind==='full'?10000:2500)
 })
}
function subscribe<T>(c:Channel<T>,account:AccountId,kind:'full'|'activity',listener:()=>void,mail:boolean){
 c.listeners.set(listener,mail)
 if(c.listeners.size===1){
  c.visibility=()=>{if(document.hidden){if(c.timer)clearTimeout(c.timer);c.controller?.abort();c.controller=undefined}else start(c,account,kind)}
  document.addEventListener('visibilitychange',c.visibility)
 }
 start(c,account,kind)
 return()=>{
  c.listeners.delete(listener)
  if(!c.listeners.size){if(c.timer)clearTimeout(c.timer);c.controller?.abort();c.controller=undefined;if(c.visibility)document.removeEventListener('visibilitychange',c.visibility)}
  if(kind==='activity'&&![...c.listeners.values()].some(Boolean)&&c.snapshot.data){
   const value=c.snapshot.data as unknown as Activity
   if(value.mail_activity){c.snapshot={...c.snapshot,data:{...value,mail_activity:undefined} as T};notify(c)}
  }
 }
}
function useChannel<T>(map:Map<AccountId,Channel<T>>,account:AccountId,kind:'full'|'activity',mail=false){
 const c=entry(map,account)
 const listen=useCallback((listener:()=>void)=>subscribe(c,account,kind,listener,mail),[c,account,kind,mail])
 return useSyncExternalStore(listen,()=>c.snapshot)
}
export function useActivity(account:AccountId,mail=false){return useChannel(activity,account,'activity',mail)}
export function useControl(account:AccountId){
 const current=entry(full,account)
 if(!current.snapshot.data)try{const saved=JSON.parse(sessionStorage.getItem('postmark:progress:v2:'+account)??'null') as Operational|null;if(saved?.account===account&&saved.observed_at&&Date.now()/1000-saved.observed_at<86400&&Number.isFinite(saved.progress?.organized)&&saved.progress.organized<=saved.progress.total)current.snapshot={data:{...saved,stale:true},failed:true}}catch{/* Live reads remain authoritative. */}
 const f=useChannel(full,account,'full'),a=useActivity(account)
 const epochMismatch=!!a.data?.policy&&!!f.data&&(a.data.review_id!==f.data.progress.review?.review_id||a.data.policy!==f.data.progress.review?.policy)
 useEffect(()=>{if(epochMismatch)invalidateControl(account)},[epochMismatch,account])
 return useMemo(()=>({data:f.data&&!epochMismatch?{...f.data,activity:a.data&&a.data.refreshed_at>=f.data.activity.refreshed_at?{...f.data.activity,...a.data}:f.data.activity}:null,live:a.data,failed:f.failed||a.failed}),[f,a,epochMismatch])
}
export function invalidateControl(account:AccountId){for(const [map,kind] of [[full,'full'],[activity,'activity']] as const){const c=map.get(account);if(c){if(c.timer)clearTimeout(c.timer);if(c.controller)c.dirty=true;else start(c as Channel<unknown>,account,kind)}}}
export function useActivityClock(enabled:boolean,baseline=0,expiresAt?:number){
 const [tick,setTick]=useState(()=>Date.now())
 useEffect(()=>{if(!enabled)return;let timer:ReturnType<typeof setInterval>|undefined
  const schedule=()=>{if(timer)clearInterval(timer);if(!document.hidden)timer=setInterval(()=>{const next=Date.now();setTick(next);if(expiresAt&&next/1000>=expiresAt&&timer)clearInterval(timer)},1000)}
  schedule();document.addEventListener('visibilitychange',schedule);return()=>{if(timer)clearInterval(timer);document.removeEventListener('visibilitychange',schedule)}
 },[enabled,expiresAt])
 return Math.max(tick,baseline,Date.now())
}

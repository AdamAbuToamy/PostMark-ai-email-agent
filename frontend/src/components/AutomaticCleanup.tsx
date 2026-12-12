import { appURL } from '../deployment.ts'
import {Inspector} from './Inspector'
import {useEffect,useState} from 'react'
import type {AccountId,EmailMessage} from '../api/emails'
import {readLocal} from '../api/mailboxes'
import {postLocal} from '../api/actions'
import {AccountSelect} from './AccountSelect'
import {useConfirmation} from './ConfirmAction'
type Mode='review'|'automatic'
interface Policy {revision:string;enabled:boolean;mode:Mode;exclusions:string[];paused_reason:string|null;include_existing?:boolean}
interface CleanupData {policy:Policy;gmail_modify:boolean}
export function AutomaticCleanup({account,onAccountChange,onChanged,compact=false}:{compact?:boolean;account:AccountId;onAccountChange:(value:AccountId)=>void;onOpen:(message:EmailMessage)=>void;onChanged:()=>void}){
 const {confirm,dialog}=useConfirmation()
 const [data,setData]=useState<CleanupData|null>(null),[exclusions,setExclusions]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState('')
 function apply(value:CleanupData){setData(value);setExclusions(value.policy.exclusions.join('\n'))}
 useEffect(()=>{const c=new AbortController();readLocal<CleanupData>(`/api/cleanup/${account}`,c.signal).then(value=>{if(!c.signal.aborted)apply(value)}).catch(()=>{if(!c.signal.aborted)setError('Cleanup settings unavailable')});return()=>c.abort()},[account])
 async function save(enabled=data?.policy.enabled??false,mode=data?.policy.mode??'review',includeExisting=data?.policy.include_existing??false,senders=data?.policy.exclusions??[]){
  if(!data||busy)return
  setBusy(true);setError('')
  try{let approved=false
   if(enabled&&mode==='automatic'){
    approved=await confirm(`Move AI-verified disposable ads from ${includeExisting?'existing and new':'future'} Inbox mail in ${account==='personal'?'Personal Gmail':'University Gmail'} to Gmail Trash? Important mail and your protections stay. No permanent deletion.`)
    if(!approved)return
   }
   apply(await postLocal<CleanupData>(`/api/cleanup/${account}`,{enabled,mode,exclusions:senders,approved,expected_revision:data.policy.revision,include_existing:includeExisting}));onChanged()
  }catch(e){setError(e instanceof Error?e.message:'Unable to save cleanup settings');try{apply(await readLocal<CleanupData>(`/api/cleanup/${account}`))}catch{/* Keep the last verified switches. */}}finally{setBusy(false)}
 }
 return <section className="pm-settings-section pm-compact-cleanup" aria-label="Automatic Cleanup">{dialog}<header className="pm-settings-title"><h2>Cleanup</h2>{!compact&&<AccountSelect account={account} onChange={onAccountChange}/>}</header>{!data&&!error&&<span role="status">Loading…</span>}{data&&<>
  <div className="pm-organization-toggle"><strong>Promotional cleanup</strong><button role="switch" aria-label="Promotional cleanup" aria-checked={data.policy.enabled} className="pm-switch" disabled={busy} onClick={()=>void save(!data.policy.enabled)}>{data.policy.enabled?'On':'Off'}</button></div>
  <div className="pm-organization-toggle"><strong>Automatic Trash</strong><button role="switch" aria-label="Automatic Trash" aria-checked={data.policy.mode==='automatic'} className="pm-switch" disabled={busy||!data.gmail_modify} onClick={()=>void save(data.policy.enabled,data.policy.mode==='automatic'?'review':'automatic')}>{data.policy.mode==='automatic'?'On':'Off'}</button></div>
  <div className="pm-organization-toggle"><strong>Include existing Inbox</strong><button role="switch" aria-label="Include existing Inbox" aria-checked={!!data.policy.include_existing} className="pm-switch" disabled={busy} onClick={()=>void save(data.policy.enabled,data.policy.mode,!data.policy.include_existing)}>{data.policy.include_existing?'On':'Off'}</button></div>
  {!data.gmail_modify&&<span role="status" className="pm-status-pill">Read only</span>}{data.policy.paused_reason&&<p role="status">{data.policy.paused_reason}</p>}
  <Inspector><summary>Protected senders · {data.policy.exclusions.length}</summary><label className="v5-field-label">Sender addresses<textarea aria-label="Protected cleanup senders" rows={3} maxLength={12000} value={exclusions} onChange={e=>setExclusions(e.target.value)}/></label><button className="v5-small-button" disabled={busy} onClick={()=>void save(data.policy.enabled,data.policy.mode,!!data.policy.include_existing,[...new Set(exclusions.split(/[\n,]+/).map(v=>v.trim().toLowerCase()).filter(Boolean))])}>Save cleanup preferences</button></Inspector>
  <a className="v5-small-button" href={appURL(`/cleanup-review?account=${account}`)}>Open Clean</a>
 </>}{error&&<p role="alert">{error}</p>}</section>
}
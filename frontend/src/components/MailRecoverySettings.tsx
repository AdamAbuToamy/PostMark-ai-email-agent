
import {useEffect,useState} from 'react'
import type {AccountId} from '../api/emails'
import {readLocal} from '../api/mailboxes'
import {postLocal} from '../api/actions'
interface Recovery {enabled:boolean;write_available:boolean;write_blocking_reason?:string|null;daily_limit:number|null;review_budget?:{used:number;limit:number|null;resumes_at:number|null};counts:Record<string,number>}
export function MailRecoverySettings({account}:{account:AccountId}){
 const [value,setValue]=useState<Recovery|null>(null),[error,setError]=useState(''),[busy,setBusy]=useState(false)
 useEffect(()=>{setValue(null);setError('');const c=new AbortController();readLocal<Recovery>('/api/mail-recovery/'+account,c.signal).then(setValue).catch(e=>{if(!c.signal.aborted)setError(e instanceof Error?e.message:'Recovery status unavailable')});return()=>c.abort()},[account])
 async function toggle(){
  if(!value||busy)return
  const enabled=!value.enabled
  if(enabled&&!window.confirm('Allow AI-reviewed important messages to move from Spam or Trash to your real Gmail Inbox? Suspicious or uncertain messages stay for review.'))return
  setBusy(true);setError('')
  try{setValue(await postLocal<Recovery>('/api/mail-recovery/'+account+'/policy',{enabled,confirmed:true}))}
  catch(e){setError(e instanceof Error?e.message:'Unable to update recovery policy')}finally{setBusy(false)}
 }
 return <section className="pm-settings-section"><h2>Recovery</h2><div className="pm-organization-toggle"><div><strong>Spam &amp; Trash → Inbox</strong></div><button role="switch" aria-label="Spam and Trash recovery" aria-checked={!!value?.enabled} className="pm-switch" disabled={busy||!value||!value.write_available&&!value.enabled} onClick={()=>void toggle()}>{busy?'Saving…':value?.enabled?'On':'Off'}</button></div>{value&&!value.write_available&&<span role="status" className="pm-status-pill">Reconnect Gmail</span>}{error&&<p role="alert">{error}</p>}</section>
}
import { appFetch as fetch } from '../deployment.ts'
import {useEffect,useState} from 'react'

import type {AccountId} from '../api/emails'
import {readLocal} from '../api/mailboxes'
interface Lifecycle {phase:'initial_review'|'monitoring';run_id:string|null;counts:Record<string,number>}
export function MailLifecycleSettings({account,onChanged}:{account:AccountId;onChanged:()=>void}){
 const [value,setValue]=useState<Lifecycle|null>(null),[error,setError]=useState(''),[busy,setBusy]=useState(false)
 useEffect(()=>{const controller=new AbortController();readLocal<Lifecycle>('/api/mail-lifecycle/'+account,controller.signal).then(setValue).catch(e=>{if(!controller.signal.aborted)setError(e instanceof Error?e.message:'Status unavailable')});return()=>controller.abort()},[account])
 async function reclassify(){
  if(!value?.run_id)return
  setBusy(true);setError('')
  try{const response=await fetch('/api/mail-lifecycle/'+account+'/reclassify',{method:'POST',headers:{'Content-Type':'application/json','X-Email-Agent-Action':'message-management'},body:JSON.stringify({run_id:value.run_id})});const result=await response.json();if(!response.ok)throw new Error(result.detail??'Unable to start review');setValue(await readLocal<Lifecycle>('/api/mail-lifecycle/'+account));onChanged()}
  catch(e){setError(e instanceof Error?e.message:'Unable to start review')}finally{setBusy(false)}
 }
 return <section className="pm-settings-section pm-setting-row"><div><h2>Mailbox review</h2><span className="pm-status-pill" role="status">{value?value.phase==='initial_review'?'In progress':'Monitoring new mail':'Loading…'}</span></div><button className="v5-small-button" disabled={busy||!value||value.phase!=='monitoring'} onClick={()=>void reclassify()}>{busy?'Starting…':'Reclassify all mail'}</button>{error&&<p role="alert">{error}</p>}</section>
}
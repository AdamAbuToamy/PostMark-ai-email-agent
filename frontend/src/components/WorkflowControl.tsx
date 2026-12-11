import {useEffect,useState} from 'react'
import type {AccountId} from '../api/emails'
import {readLocal} from '../api/mailboxes'
import {postLocal} from '../api/actions'
export function WorkflowControl({account,id,onChanged}:{account:AccountId;id:string;onChanged:()=>void}){
 const [state,setState]=useState<string|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState('')
 useEffect(()=>{const c=new AbortController();readLocal<{state:string}>(`/api/domain-records/${account}/messages/${id}/workflow`,c.signal).then(v=>setState(v.state)).catch(()=>{});return()=>c.abort()},[account,id])
 async function save(value:string){setBusy(true);try{const r=await postLocal<{state:string}>(`/api/domain-records/${account}/messages/${id}/workflow`,{state:value});setState(r.state);onChanged()}catch(e){setError(String(e))}finally{setBusy(false)}}
 if(state===null)return null
 return <div className="pm-message-workflow"><label>Workflow <select aria-label="Message workflow" disabled={busy} value={state} onChange={e=>void save(e.target.value)}>{[['new','New'],['needs_reply','Needs reply'],['waiting_for_response','Waiting for response'],['done','Done'],['unknown','Unknown']].map(([v,label])=><option value={v} key={v}>{label}</option>)}</select></label>{error&&<small role="alert">{error}</small>}</div>
}

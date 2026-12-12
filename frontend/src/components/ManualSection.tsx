import { randomID } from '../deployment.ts'
import {useState} from 'react'
import type {AccountId} from '../api/emails'
import {postLocal} from '../api/actions'
import {mailboxApi} from '../api/mailboxes'
export function ManualSection({account,parent,sections,selected,onDone}:{account:AccountId;parent:string;sections:{id:string;name:string}[];selected:string[];onDone:(remaining:string[])=>void}){
 const [open,setOpen]=useState(false),[target,setTarget]=useState('__new__'),[name,setName]=useState(''),[busy,setBusy]=useState(false),[message,setMessage]=useState(''),[request,setRequest]=useState(()=>randomID())
 async function save(){if(busy||target==='__new__'&&!name.trim())return
  const ids=[...selected];if(ids.length&&!window.confirm(`Add ${ids.length} selected messages to ${target==='__new__'?name:sections.find(s=>s.id===target)?.name}?`))return
  setBusy(true);setMessage('');let id=target
  try{
   if(id==='__new__'){const result=await postLocal<{id:string}>(`/api/taxonomy/${account}/categories`,{name:name.trim(),icon_key:'folder-open',parent_id:parent,confirmed:true,request_id:request});id=result.id;setTarget(id)}
   const failed:string[]=[];let done=0
   for(const messageId of ids){try{await mailboxApi.move(account,messageId,id,'');done++}catch{failed.push(messageId)}setMessage(`${done} / ${ids.length} added`)}
   if(!ids.length)setMessage('Section created. Select messages to add them.')
   else setMessage(failed.length?`${done} added · ${failed.length} failed. Select the section and retry.`:`${done} messages added`)
   onDone(failed);setRequest(randomID())
  }catch(e){setMessage(e instanceof Error?e.message:'Section could not be saved')}finally{setBusy(false)}
 }
 return <div className="pm-manual-section"><button className="v5-small-button" onClick={()=>setOpen(v=>!v)}>{selected.length?`Add ${selected.length} to section`:'New section'}</button>
 {open&&<div className="pm-section-fields"><label>Section<select value={target} disabled={busy} onChange={e=>{setTarget(e.target.value);setMessage('')}}><option value="__new__">Create new section</option>{sections.map(s=><option key={s.id} value={s.id}>{s.name}</option>)}</select></label>{target==='__new__'&&<label>Name<input value={name} maxLength={60} disabled={busy} onChange={e=>{setName(e.target.value);setRequest(randomID())}}/></label>}<button className="v5-small-button primary" disabled={busy||target==='__new__'&&!name.trim()||target!=='__new__'&&!selected.length} onClick={()=>void save()}>{busy?'Saving…':target==='__new__'?'Create section':`Add ${selected.length} messages`}</button><button className="v5-small-button" disabled={busy} onClick={()=>setOpen(false)}>Cancel</button></div>}
 {message&&<p role="status" className="v5-actions-note">{message}</p>}</div>
}

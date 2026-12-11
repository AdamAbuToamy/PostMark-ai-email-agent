import {Inspector} from './Inspector'
import {useEffect,useState} from 'react'
import type {AccountId} from '../api/emails'
import {readLocal} from '../api/mailboxes'
import {postLocal} from '../api/actions'
export function CanonicalRootSettings({account,onChanged}:{account:AccountId;onChanged:()=>void}){
 const [roots,setRoots]=useState<{id:string;name:string}[]>([]),[names,setNames]=useState<Record<string,string>>({}),[error,setError]=useState(''),[busy,setBusy]=useState(false)
 useEffect(()=>{const c=new AbortController();readLocal<{roots:{id:string;name:string}[]}>(`/api/taxonomy/${account}`,c.signal).then(d=>setRoots(d.roots)).catch(()=>{});return()=>c.abort()},[account])
 async function save(id:string){if(!window.confirm('Rename this primary category for both accounts? Existing assignments are preserved.'))return;setBusy(true);try{const r=await postLocal<{id:string;name:string}>(`/api/taxonomy-system/roots/${id}`,{name:names[id],confirmed:true});setRoots(rows=>rows.map(row=>row.id===id?r:row));onChanged()}catch(e){setError(String(e))}finally{setBusy(false)}}
 if(!roots.length)return null
 return <Inspector className="pm-settings-section"><summary>Primary category names</summary>{error&&<p role="alert">{error}</p>}{roots.map(root=><div className="pm-legacy-parent" key={root.id}><label>{root.name}<input aria-label={`Rename ${root.name}`} maxLength={80} value={names[root.id]??root.name} onChange={e=>setNames(n=>({...n,[root.id]:e.target.value}))}/></label><button className="v5-small-button" disabled={busy||!names[root.id]?.trim()||names[root.id]===root.name} onClick={()=>void save(root.id)}>Confirm rename</button></div>)}</Inspector>
}

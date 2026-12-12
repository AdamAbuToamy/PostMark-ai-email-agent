import { appURL } from '../deployment.ts'
import {Inspector} from './Inspector'
import {useEffect,useState} from 'react'
import type {AccountId} from '../api/emails'
import {readLocal} from '../api/mailboxes'
import {postLocal} from '../api/actions'
interface RecordItem {id:string;kind:string;fields:Record<string,string|null>;manual_fields:string[];updated_at:string;sources:{message_id:string;provider?:string;model?:string}[]}
const labels:Record<string,string>={provider:'Provider',document_type:'Document',invoice_number:'Invoice',amount:'Amount',currency:'Currency',due_date:'Due date',payment_status:'Payment',payment_host:'Payment link host',employer:'Employer',position:'Position',application_date:'Applied on',interview_date:'Interview',status:'Status',course_id:'Course ID',course_name:'Course',assignment_id:'Assignment ID',assignment_title:'Assignment',assignment_due:'Assignment due',exam_date:'Exam',association:'Association'}
export function DomainRecordsPanel({account,category}:{account:AccountId;category:string}){
 const kind=category==='finance'?'bill':category==='career'?'application':category==='education'?'academic':null
 const [open,setOpen]=useState(false),[rows,setRows]=useState<RecordItem[]>([]),[error,setError]=useState(''),[revision,setRevision]=useState(0),[busy,setBusy]=useState(false)
 useEffect(()=>{if(!open||!kind)return;const c=new AbortController();readLocal<RecordItem[]>(`/api/domain-records/${account}?kind=${kind}`,c.signal).then(async records=>{if(kind==='academic'){const tasks=await readLocal<RecordItem[]>('/api/domain-records/'+account+'?kind=academic_task',c.signal);if(!c.signal.aborted)setRows([...records,...tasks])}else if(!c.signal.aborted)setRows(records)}).catch(e=>{if(!c.signal.aborted)setError(String(e))});return()=>c.abort()},[account,kind,open,revision])
 if(!kind)return category==='people'?<ContactPreference account={account}/>:null
 async function status(row:RecordItem,value:string){if(!window.confirm(`Save your manual status: ${value}? This makes no Gmail or payment change.`))return;setBusy(true);try{await postLocal(`/api/domain-records/${account}/${row.id}/status`,{field:kind==='bill'?'payment_status':'status',value});setRevision(v=>v+1)}catch(e){setError(String(e))}finally{setBusy(false)}}
 return <Inspector className="pm-domain-records" onToggle={e=>setOpen(e.currentTarget.open)}><summary>{kind==='bill'?'Bills & payments':kind==='application'?'Job applications':'Course references'}</summary>
  {error&&<p role="alert">{error}</p>}{open&&!rows.length&&<p className="v5-actions-note">No evidenced records available yet. Missing values remain unknown.</p>}
  {open&&rows.map(row=><article key={row.id} className="pm-section-proposal"><dl className="pm-record-fields">{Object.entries(row.fields).map(([key,value])=><div key={key}><dt>{labels[key]??key}</dt><dd dir="auto">{value??'Unknown'}{row.manual_fields.includes(key)&&' · manual'}</dd></div>)}</dl>
   {kind!=='academic'&&<label>Set manual status <select aria-label={`Status for record ${row.id}`} disabled={busy} value="" onChange={e=>void status(row,e.target.value)}><option value="">Choose…</option>{(kind==='bill'?['unknown','paid','unpaid','overdue']:['unknown','applied','interview','offer','rejected','accepted']).map(s=><option key={s}>{s}</option>)}</select></label>}
   <Inspector><summary>Sources · {row.sources.length}</summary>{row.sources.slice(-5).map(s=><a className="pm-section-evidence-link" key={s.message_id} href={appURL(`/inbox?account=${account}&message=${s.message_id}`)}>Source message · {s.provider??'local'}</a>)}</Inspector></article>)}
  {kind==='academic'&&<CourseAlias account={account} onChanged={()=>setRevision(v=>v+1)}/>}
 </Inspector>
}
function CourseAlias({account,onChanged}:{account:AccountId;onChanged:()=>void}){
 const [alias,setAlias]=useState(''),[id,setId]=useState(''),[name,setName]=useState(''),[notice,setNotice]=useState(''),[busy,setBusy]=useState(false)
 async function save(){setBusy(true);try{await postLocal(`/api/domain-records/${account}/course-alias`,{alias,course_id:id,name,confirmed:true});setNotice('Course reference saved.');onChanged()}catch(e){setNotice(String(e))}finally{setBusy(false)}}
 return <Inspector><summary>Confirm a course reference</summary><div className="pm-section-fields"><label>Observed identifier<input value={alias} maxLength={80} onChange={e=>setAlias(e.target.value)}/></label><label>Course ID<input value={id} maxLength={80} onChange={e=>setId(e.target.value)}/></label><label>Course name<input value={name} maxLength={80} onChange={e=>setName(e.target.value)}/></label></div><button className="v5-small-button" disabled={busy||!alias.trim()||!id.trim()||!name.trim()} onClick={()=>void save()}>Confirm reference</button>{notice&&<p role="status">{notice}</p>}</Inspector>
}
function ContactPreference({account}:{account:AccountId}){
 const [address,setAddress]=useState(''),[name,setName]=useState(''),[notice,setNotice]=useState(''),[busy,setBusy]=useState(false)
 async function save(){setBusy(true);try{await postLocal(`/api/domain-records/${account}/important-contact`,{address,name,confirmed:true});setAddress('');setNotice('Important contact saved. Message meaning still determines its category.')}catch(e){setNotice(String(e))}finally{setBusy(false)}}
 return <Inspector className="pm-domain-records"><summary>Important contacts</summary><div className="pm-section-fields"><label>Email address<input type="email" value={address} onChange={e=>setAddress(e.target.value)}/></label><label>Display name<input maxLength={80} value={name} onChange={e=>setName(e.target.value)}/></label></div><button className="v5-small-button" disabled={busy||!address.trim()} onClick={()=>void save()}>Save contact</button>{notice&&<p role="status">{notice}</p>}</Inspector>
}

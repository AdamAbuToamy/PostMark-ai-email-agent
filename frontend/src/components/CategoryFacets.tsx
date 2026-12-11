import type {MailboxResult} from '../api/mailboxes'
type Key='section'|'workflow'|'outcome'|'document'|'topic'
export function CategoryFacets({data,values,onChange}:{data:MailboxResult;values:Record<Key,string>;onChange:(key:Key,value:string)=>void}){
 const groups:{key:Key;label:string;items:{id:string;name?:string;count:number}[]|undefined}[]=[
  {key:'section',label:'Saved group',items:data.sections},
  {key:'document',label:'Document type',items:data.document_counts},
  {key:'outcome',label:'Status',items:data.status_counts},
  {key:'topic',label:'Topic',items:data.topic_counts},
  {key:'workflow',label:'Workflow',items:data.workflow_counts},
 ]
 const shortcuts=groups.filter(g=>g.key!=='workflow'&&g.key!=='section').flatMap(g=>(g.items??[]).filter(v=>v.count>0&&v.id!=='unknown'&&(g.key==='topic'||['receipt','invoice','pickup','delivered','shipped','paid','unpaid','overdue','applied','interview','offer','rejected','accepted'].includes(v.id))).map(v=>({...v,key:g.key}))).slice(0,12)
 return <><div className="pm-organization-shortcuts" role="group" aria-label="Organized views">{shortcuts.map(v=><button key={`${v.key}:${v.id}`} aria-pressed={values[v.key]===v.id} onClick={()=>onChange(v.key,values[v.key]===v.id?'all':v.id)}><strong>{v.count.toLocaleString()}</strong><span>{v.name??v.id.replaceAll('_',' ')}</span></button>)}</div><div className="pm-category-facets" aria-label="Message dimensions">{groups.filter(g=>g.items?.length&&(g.key==='document'||g.key==='outcome'||g.items.some(v=>v.id!=='unknown')||values[g.key]!=='all')).map(g=><label key={g.key}>{g.label}<select aria-label={`Filter ${g.label.toLowerCase()}`} value={values[g.key]} onChange={e=>onChange(g.key,e.target.value)}><option value="all">All</option>{g.items?.map(v=><option key={v.id} value={v.id}>{v.name??v.id.replaceAll('_',' ')} · {v.count}</option>)}</select></label>)}</div></>
}

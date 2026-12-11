import { appURL } from '../deployment.ts'
import {ProposalEvidence} from './ProposalEvidence'
import {Inspector} from './Inspector'
import {Fragment,useEffect,useRef,useState} from 'react'
import {invalidateMailboxSnapshots} from '../api/mailboxCache'
import {ArrowRight,GitMerge,Plus} from 'lucide-react'
import type {AccountId} from '../api/emails'
import {readLocal} from '../api/mailboxes'
import {postLocal} from '../api/actions'
import {getCategoryIcon} from './categoryIcons'
interface Node {id:string;name:string;icon_key:string;parent_id:string|null;count:number}
interface MergeSource {id:string;name:string;category_id:string|null;state:'published'|'proposed'|'unavailable'}
interface Proposal {approval_ready?:boolean|null;merge_sources?:MergeSource[];merge_target?:MergeSource|null;merge_kind?:'existing_categories'|'expand_category'|'combine_proposals';merge_preview_ready?:boolean;scope_review_ready?:boolean;merge_roots?:string[];merge_reason?:string|null;converted_from_category?:boolean;review_policy?:string;requires_approval?:boolean;source?:string;supporting_count?:number;proposal_kind?:'category'|'section'|'unresolved';id:string;name:string;parent_id:string|null;icon_key:string;state:string;fingerprint:string;count:number;evidence_count:number;summary:string;duplicate_risk:string;uncertainty:string|null;existing_considered:string[];message_ids:string[];category_ids:string[]}
interface Taxonomy {enabled:boolean;roots:Node[];sections:Node[];unmapped:Node[];proposals:Proposal[];merges?:{proposal_id:string;source_category_id:string|null;target_category_id:string|null;state:string;remaining_messages:number}[]}
interface Edit {name:string;parent_id:string;use_existing:string}
interface SuggestedSectionsProps {account:AccountId;onChanged:()=>void}
export function SuggestedSections(props:SuggestedSectionsProps){
 return <AccountSuggestedSections key={props.account} {...props}/>
}
function AccountSuggestedSections({account,onChanged}:SuggestedSectionsProps){
 const [data,setData]=useState<Taxonomy|null>(null),[error,setError]=useState(''),[actionError,setActionError]=useState(''),[notice,setNotice]=useState(''),[applying,setApplying]=useState<Record<string,string>>({}),[saving,setSaving]=useState<Record<string,string>>({}),[busy,setBusy]=useState(false),[revision,setRevision]=useState(0),[selected,setSelected]=useState<string[]>([]),[edits,setEdits]=useState<Record<string,Edit>>({}),[view,setView]=useState('pending'),[visibleCount,setVisibleCount]=useState(12),[legacyOpen,setLegacyOpen]=useState(false)
 const onChangedRef=useRef(onChanged),treeSignature=useRef('')
 const publicationPending=Object.keys(applying).length>0||!!data?.proposals.some(p=>p.state==='approved')
 useEffect(()=>{onChangedRef.current=onChanged},[onChanged])
 useEffect(()=>{const c=new AbortController();let loading=false;async function load(){if(loading)return;loading=true;try{const d=await readLocal<Taxonomy>(`/api/taxonomy/${account}${view==='pending'||view==='early'?'?active_only=true':''}`,c.signal,{attemptMs:8000});if(!c.signal.aborted){const signature=JSON.stringify([account,d.roots.map(r=>[r.id,r.name]).sort(),d.sections.map(s=>[s.id,s.parent_id,s.name]).sort()]);if(treeSignature.current&&treeSignature.current!==signature){invalidateMailboxSnapshots();onChangedRef.current()}treeSignature.current=signature;setData(d);if(!d.proposals.some(p=>p.state==='approved'))setNotice(current=>current.startsWith('Approved ·')?'':current);setApplying(current=>Object.fromEntries(Object.entries(current).filter(([id])=>d.proposals.some(p=>p.id===id&&p.state==='approved'))));setError('')}}catch(e){if(!c.signal.aborted)setError(e instanceof Error?e.message:'Sections unavailable')}finally{loading=false}}void load();const timer=setInterval(()=>{if(!document.hidden)void load()},publicationPending?2000:30000);return()=>{c.abort();clearInterval(timer)}},[account,revision,view,publicationPending])
 const [sectionFor,setSectionFor]=useState<string|null>(null),[sectionParent,setSectionParent]=useState(''),[sectionExisting,setSectionExisting]=useState('')
 function edit(p:Proposal){return edits[p.id]??{name:p.name,parent_id:p.parent_id||'__root__',use_existing:''}}
 function canApprove(p:Proposal){return p.approval_ready??p.scope_review_ready!==false}
 function change(p:Proposal,value:Partial<Edit>){setEdits(e=>({...e,[p.id]:{...edit(p),...value}}))}
 async function act(items:Proposal[],approve:boolean,placement?:{parent_id:string;use_existing:string}){
  items=items.filter(p=>!approve||p.state!=='approved'&&applying[p.id]!==p.fingerprint)
  if(!items.length||busy)return
  if(approve&&!window.confirm(`Approve ${items.length} proposal${items.length===1?'':'s'} for ${account}?\n${items.map(p=>{const e={...edit(p),...placement};return p.merge_roots?.length&&p.merge_kind!=='combine_proposals'?`Merge ${p.merge_roots.join(' + ')} into ${p.merge_target?.name??'a proposed category'}${p.merge_target?.name!==p.name?`; proposed name: ${p.name}`:''}`:`${data?.sections.find(section=>section.id===e.use_existing)?.name??e.name} · ${p.count} messages · ${e.parent_id==='__root__'?'New category':`Inside ${data?.roots.find(r=>r.id===e.parent_id)?.name??'category'}`}`}).join('\n')}`))return
  setBusy(true);setError('');setActionError('');setNotice('');if(approve)setSaving(Object.fromEntries(items.map(p=>[p.id,p.fingerprint])))
  try{
   const prepared:{id:string;fingerprint:string}[]=[]
   for(const p of items){const e={...edit(p),...placement};let fingerprint=p.fingerprint
    if(approve&&(e.name!==p.name||e.parent_id!==(p.parent_id||'__root__')||!!e.use_existing)){if(!e.parent_id)throw new Error('Choose a top-level category or a parent.');const r=await postLocal<{fingerprint:string}>(`/api/taxonomy/${account}/proposals/${p.id}/revise`,{fingerprint,name:e.name,parent_id:e.parent_id,use_existing:e.use_existing||null});fingerprint=r.fingerprint}
    prepared.push({id:p.id,fingerprint})
   }
   const result=await postLocal<{results:{id:string;status:string;reason?:string;publication_pending?:boolean;review_pending?:boolean}[]}>(`/api/taxonomy/${account}/proposals/decide`,{items:prepared,approved:approve,confirmed:true,enqueue:true})
   if(result.results.some(r=>r.publication_pending)){
    setNotice(result.results.some(r=>r.review_pending)?'Approved · waiting for review':'Approved · queued');
    setApplying(previous=>({...previous,...Object.fromEntries(prepared.filter(item=>result.results.some(r=>r.id===item.id&&r.publication_pending)).map(item=>[item.id,item.fingerprint]))}));
   }
   if(approve)setData(current=>current?{...current,proposals:current.proposals.map(p=>result.results.some(r=>r.id===p.id&&r.status==='approved')?{...p,state:'approved'}:p)}:current)
   const failed=result.results.filter(r=>r.status==='failed');if(failed.length)throw new Error(failed.map(r=>r.reason).join('; '))
   invalidateMailboxSnapshots();setSelected([]);setEdits({});setSectionFor(null);onChanged();setRevision(v=>v+1)
  }catch(e){setActionError(e instanceof Error?e.message:'Section decision failed');setRevision(v=>v+1)}finally{setBusy(false);setSaving({})}
 }
 const categories=data?.proposals.filter(p=>p.converted_from_category||p.requires_approval&&!p.parent_id&&p.proposal_kind!=='section')??[]
 const candidates=categories.filter(p=>['draft','proposed','approved'].includes(p.state))
 const early=candidates.filter(p=>(p.state==='draft'||p.review_policy!=='direct-review-1'&&p.source==='local'&&p.evidence_count<3)&&p.state!=='approved')
 const pending=candidates.filter(p=>!early.includes(p))
 const matches=(view==='pending'?pending:view==='early'?early:categories.filter(p=>view==='published'?['published','merged_into_existing'].includes(p.state):['rejected','rolled_back','superseded'].includes(p.state))??[])
 const visible=matches.slice(0,visibleCount)
 const queued=pending.filter(p=>p.state==='approved'||applying[p.id]===p.fingerprint).length
 if(data&&!data.enabled)return null
 return <section className="v5-mail-section pm-section-review" aria-label="Suggested Categories"><div className="pm-settings-title"><h2>Suggested Categories</h2><small>{data?`${pending.length-queued} awaiting review${queued?` · ${queued} queued`:''}`:error?'Unavailable':'Loading…'}</small></div>
  <div className="pm-section-chips" role="group" aria-label="Section review status">{[['pending','Suggested'],['published','Published'],['early','Gathering evidence'],['history','Rejected / rolled back']].map(([id,label])=><button key={id} aria-pressed={view===id} onClick={()=>{setView(id);setSelected([]);setVisibleCount(12)}}>{label}</button>)}</div>
  {notice&&<p role="status">{notice}</p>}
  {!!data?.merges?.length&&<p className="v5-actions-note" role="status">{data.merges.every(m=>m.state==='refining')?'Merged · Refining sections':'Merging'} · {data.merges.reduce((n,m)=>n+m.remaining_messages,0)} messages pending.</p>}
  {(actionError||error)&&<p role="alert">{actionError||error}<button className="v5-small-button" onClick={()=>{setActionError('');setRevision(v=>v+1)}}>Retry</button></p>}
  {!data&&!error&&<p role="status">Loading sections…</p>}
  {selected.length>0&&<div className="pm-section-actions"><span>{selected.length} selected</span><button className="v5-small-button primary" disabled={busy} onClick={()=>void act(matches.filter(p=>selected.includes(p.id)),true)}>Approve selected</button><button className="v5-small-button" disabled={busy} onClick={()=>void act(matches.filter(p=>selected.includes(p.id)),false)}>Reject selected</button></div>}
  {data&&!visible.length&&<p className="v5-actions-note">No {view==='pending'?'pending categories':'records in this view'}.</p>}
  {visible.map(p=>{const merging=!!p.merge_roots?.length&&p.merge_kind!=='combine_proposals',Icon=merging?GitMerge:getCategoryIcon(p.icon_key),e=edit(p),reviewable=['draft','proposed','approved'].includes(p.state);return <article className={`pm-section-proposal${merging?' pm-merge-proposal':''}`} key={p.id}>
   <div className="pm-section-proposal-heading">{reviewable&&<input type="checkbox" disabled={p.state==='approved'||applying[p.id]===p.fingerprint||!canApprove(p)} aria-label={`Select ${p.name}`} checked={selected.includes(p.id)} onChange={event=>setSelected(ids=>event.target.checked?[...ids,p.id]:ids.filter(id=>id!==p.id))}/>}<Icon size={19}/><strong dir="auto">{merging?(p.merge_kind==='expand_category'?'Expand category':'Merge categories'):p.name}</strong>{p.parent_id&&<span>{data?.roots.find(r=>r.id===p.parent_id)?.name}</span>}<small>{p.supporting_count??p.evidence_count} supporting · {reviewable&&!p.merge_roots?.length&&<>{p.count} to assign · </>}{saving[p.id]===p.fingerprint?'Saving approval…':p.state==='draft'?'Gathering evidence / scope review':p.state==='approved'||applying[p.id]===p.fingerprint?(canApprove(p)?'Approved · queued':'Approved · waiting for review'):p.state==='proposed'?'Suggested':data?.merges?.some(m=>m.proposal_id===p.id)?(data.merges.some(m=>m.proposal_id===p.id&&m.state!=='refining')?'Merging…':'Merged · Refining sections'):p.state.replaceAll('_',' ')}</small></div>
   {merging&&<div className="pm-merge-flow" aria-label={`Merge ${p.merge_roots!.join(' and ')} into ${p.merge_target?.name??'a proposed category'}`}>
    <div className="pm-merge-sources">{(p.merge_sources??p.merge_roots!.map(name=>({id:name,name,category_id:null,state:'proposed' as const}))).map((source,i)=><Fragment key={source.id}>{i>0&&<Plus size={13} aria-hidden="true"/>}<span dir="auto">{source.name}{source.state!=='published'&&<small className="v5-status-badge">{source.state==='proposed'?'Proposed':'Unavailable'}</small>}</span></Fragment>)}</div>
    <ArrowRight className="pm-merge-arrow" size={18} aria-hidden="true"/><div className="pm-merge-target">{p.merge_target?.category_id?<a href={appURL(`/categories/${encodeURIComponent(p.merge_target.category_id)}?account=${account}`)} dir="auto">{p.merge_target.name}</a>:<strong dir="auto">Proposed category</strong>}{p.name!==p.merge_target?.name&&<small>Proposed name: <bdi>{p.name}</bdi></small>}</div>
   </div>}
   {merging&&p.merge_preview_ready===false&&reviewable&&<small role="status">Waiting for an updated merge review.</small>}
   {reviewable&&<>{!p.merge_roots?.length&&p.merge_kind!=='combine_proposals'&&<Inspector><summary>Edit category</summary><div className="pm-section-fields"><label>Name<input aria-label={`Section name ${p.name}`} maxLength={60} value={e.name} onChange={event=>change(p,{name:event.target.value})}/></label></div></Inspector>}<div className="pm-section-actions"><button className="v5-small-button primary" disabled={busy||p.state==='approved'||applying[p.id]===p.fingerprint||!canApprove(p)||sectionFor===p.id||!e.parent_id||!e.name.trim()} onClick={()=>void act([p],true)}>{saving[p.id]===p.fingerprint?'Saving…':p.state==='approved'||applying[p.id]===p.fingerprint?'Queued':merging?'Approve merge':p.parent_id?'Approve section':'Approve category'}</button>{!p.merge_roots?.length&&p.merge_kind!=='combine_proposals'&&<button className="v5-small-button" disabled={busy} onClick={()=>{setSectionFor(p.id);setSectionParent(p.parent_id??'');setSectionExisting('')}}>Add as section</button>}<button className="v5-small-button" disabled={busy} onClick={()=>void act([p],false)}>Reject</button></div></>}
   {reviewable&&sectionFor===p.id&&<div className="pm-section-fields">
    {data?.roots.length?<><label>Inside category<select aria-label={`Parent category for ${p.name}`} value={sectionParent} onChange={event=>{setSectionParent(event.target.value);setSectionExisting('')}}><option value="">Choose category</option>{data.roots.map(root=><option key={root.id} value={root.id}>{root.name}</option>)}</select></label>
    {!!data.sections.filter(section=>section.parent_id===sectionParent).length&&<label>Section<select aria-label={`Existing section for ${p.name}`} value={sectionExisting} onChange={event=>setSectionExisting(event.target.value)}><option value="">Create new section</option>{data.sections.filter(section=>section.parent_id===sectionParent).map(section=><option key={section.id} value={section.id}>{section.name}</option>)}</select></label>}
    <button className="v5-small-button primary" disabled={busy||!data.roots.some(root=>root.id===sectionParent)} onClick={()=>void act([p],true,{parent_id:sectionParent,use_existing:sectionExisting})}>{sectionExisting?'Use existing section':'Add section'}</button></>:<p className="v5-actions-note">Approve a main category first.</p>}
    <button className="v5-small-button" disabled={busy} onClick={()=>setSectionFor(null)}>Cancel</button>
   </div>}
   {p.category_ids.map(id=><a key={id} href={appURL(`/categories/${id}?account=${account}`)}>{p.parent_id?'Open section':'Open category'}</a>)}
   <Inspector><summary>Evidence · {p.evidence_count}</summary><ProposalEvidence key={`${account}:${p.id}:${p.fingerprint}`} account={account} id={p.id} fingerprint={p.fingerprint} reasonLabel={merging?'Why merge':undefined}/></Inspector>
  </article>})}
  {matches.length>visibleCount&&<button className="v5-small-button" onClick={()=>setVisibleCount(v=>v+12)}>Show more</button>}
  {!!data?.unmapped.length&&<Inspector onToggle={e=>setLegacyOpen(e.currentTarget.open)}><summary>Older categories · {data.unmapped.length}</summary><p className="v5-actions-note">Existing messages are preserved.</p>{legacyOpen&&data.unmapped.map(n=><LegacyParent key={n.id} account={account} node={n} roots={data.roots} busy={busy} onChanged={()=>{setRevision(v=>v+1);onChanged()}}/>)}</Inspector>}
 </section>
}
function LegacyParent({account,node,roots,busy,onChanged}:{account:AccountId;node:Node;roots:Node[];busy:boolean;onChanged:()=>void}){
 const [parent,setParent]=useState(''),[saving,setSaving]=useState(false),[error,setError]=useState('')
 const standalone=parent==='__root__',valid=standalone||roots.some(r=>r.id===parent)
 async function save(){if(!valid||!window.confirm(standalone?`Show “${node.name}” as a separate sidebar category for this account? Existing ${node.count} message assignments are preserved.`:`Place “${node.name}” under ${roots.find(r=>r.id===parent)?.name}? Existing ${node.count} message assignments are preserved.`))return;setSaving(true);try{await postLocal(`/api/taxonomy/${account}/legacy/${node.id}/parent`,{parent_id:parent,confirmed:true});onChanged()}catch(e){setError(e instanceof Error?e.message:'Unable to save category')}finally{setSaving(false)}}
 return <div className="pm-legacy-parent"><a href={appURL(`/categories/${node.id}?account=${account}`)} dir="auto">{node.name} · {node.count}</a><div className="pm-legacy-placement"><div className="pm-tabs" role="group" aria-label={`Placement for ${node.name}`}><button type="button" aria-pressed={standalone} onClick={()=>{setParent('__root__');setError('')}}>Separate category</button><button type="button" aria-pressed={!standalone} onClick={()=>{setParent('');setError('')}}>Inside a category</button></div>{!standalone&&<select aria-label={`Parent for legacy ${node.name}`} value={parent} onChange={e=>{setParent(e.target.value);setError('')}}><option value="">Choose category</option>{roots.filter(r=>r.id!==node.id).map(r=><option value={r.id} key={r.id}>{r.name}</option>)}</select>}</div><button className="v5-small-button" disabled={busy||saving||!valid} onClick={()=>void save()}>{saving?'Saving…':standalone?'Add to sidebar':'Save parent'}</button>{error&&<small role="alert">{error}</small>}</div>
}

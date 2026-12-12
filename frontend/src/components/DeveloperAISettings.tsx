import { randomID } from '../deployment.ts'
import {Inspector} from './Inspector'
import {useEffect,useState} from 'react'
import type {AccountId} from '../api/emails'
import {readLocal} from '../api/mailboxes'
import {postLocal} from '../api/actions'
import {useConfirmation} from './ConfirmAction'
import {ChatAISettings} from './ChatAISettings'

import {activeAIProviders as aiProviders,type Provider} from '../aiProviders'
interface EngineState {
 preference:string;mode:string;local:string;cloud:string
 active:{provider:string;model:string;status:string}|null
 providers:{provider:Provider;enabled:number;trust_lan:number;configured:boolean;discovery_info?:{account_free_verified?:boolean};endpoint:string|null;last_state:string|null}[]
 models:{provider:Provider;model:string;free_until:number;payload:{validated:boolean;structured:boolean;free:boolean;quality:Record<string,number>;latency:number}}[]
 health:unknown[];grants:unknown[];attempt_counts:unknown[]
}
export function DeveloperAISettings({account,onChanged}:{account:AccountId;onChanged?:()=>Promise<void>}){
 const [state,setState]=useState<EngineState|null>(null),[provider,setProvider]=useState<Provider>('ollama'),[model,setModel]=useState(''),[busy,setBusy]=useState(false),[notice,setNotice]=useState('')
 const {confirm,dialog}=useConfirmation(),base=`/api/hybrid/${account}`
 async function reload(){setState(await readLocal<EngineState>(base))}
 useEffect(()=>{const c=new AbortController();void readLocal<EngineState>(base,c.signal).then(setState).catch(()=>{if(!c.signal.aborted)setNotice('AI engine status unavailable')});return()=>c.abort()},[base])
 async function run(action:()=>Promise<unknown>){setBusy(true);setNotice('');try{await action();await reload();await onChanged?.();setNotice('Saved.')}catch(e){setNotice(e instanceof Error?e.message:'Unable to update AI engine')}finally{setBusy(false)}}
 const configured=state?.providers.find(p=>p.provider===provider),models=state?.models.filter(m=>m.provider===provider&&(provider==='bytez'||m.payload.validated&&m.payload.free&&m.payload.structured))??[]
 const bytezBlocked=provider==='bytez'&&!configured?.discovery_info?.account_free_verified
 return <section className="pm-settings-section" aria-label="Developer AI settings">{dialog}<Inspector className="pm-engine-advanced"><summary>Advanced providers</summary><label className="v5-field-label">Provider<select aria-label="AI provider" value={provider} disabled={busy} onChange={e=>{setProvider(e.target.value as Provider);setModel('');setNotice('')}}>{aiProviders.map(p=><option key={p} value={p}>{p}</option>)}</select></label>
 <p className="v5-actions-note">{configured?.configured?'Credential configured':'Credential not configured'} · {configured?.enabled?'Enabled':'Disabled'}</p>
 <form key={`${provider}-${configured?.enabled}-${configured?.endpoint}-${configured?.trust_lan}`} onSubmit={e=>{e.preventDefault();const form=e.currentTarget,data=new FormData(form),key=String(data.get('key')??''),endpoint=String(data.get('endpoint')??'');void run(async()=>{try{return await postLocal(base+'/providers/'+provider,{enabled:data.get('enabled')==='on',...(key?{key}:{}),...(provider==='ollama'&&endpoint?{endpoint}:{}),trusted_lan:data.get('trust')==='on'})}finally{form.reset()}})}}>
 <label className="v5-confirm-check"><input type="checkbox" name="enabled" defaultChecked={!!configured?.enabled} disabled={busy}/>Enable provider</label>
 <label className="v5-field-label">{provider==='ollama'?'Optional endpoint authentication':'Private API key'}<input name="key" type="password" autoComplete="new-password" disabled={busy} placeholder={configured?.configured?'Saved securely · leave blank to retain':'Enter key'}/></label>
 {provider==='ollama'&&<><label className="v5-field-label">Ollama endpoint<input name="endpoint" type="url" defaultValue={configured?.endpoint??'http://127.0.0.1:11434'} disabled={busy}/></label><label className="v5-confirm-check"><input name="trust" type="checkbox" defaultChecked={!!configured?.trust_lan} disabled={busy}/>Trusted LAN endpoint (requires HTTPS, authentication and separate account consent)</label></>}
 <button className="v5-small-button" disabled={busy}>Save provider</button></form>
 <div className="pm-engine-controls"><button className="v5-small-button" disabled={busy} onClick={async()=>{if(await confirm('Discover models using up to 3 metadata requests? No email contents or generation.'))void run(()=>postLocal(base+'/providers/'+provider+'/discover',{approved:true,request_id:randomID()}))}}>Test connection / discover models</button></div>
 {bytezBlocked&&<p role="status">Bytez uses credits. Free balance and billing settings must be verified before tests or email processing.</p>}
 <label className="v5-field-label">Discovered model<select aria-label="Discovered AI model" value={model} onChange={e=>setModel(e.target.value)} disabled={busy||!models.length}><option value="">{models.length?'Select model':'No compatible models discovered'}</option>{models.map(m=><option key={m.model} value={m.model}>{m.model} · {m.payload.validated?'Evaluated':'Not evaluated'}</option>)}</select></label>
 {model&&<p className="v5-actions-note">{JSON.stringify(models.find(m=>m.model===model)?.payload.quality??{})} · Only evaluated languages and verified free eligibility can route automatically.</p>}
 <button className="v5-small-button" disabled={busy||!model||bytezBlocked} onClick={async()=>{if(await confirm(`Evaluate ${model} using exactly 40 synthetic multilingual cases (at most 40 requests)? No mailbox contents. Cloud tests require a saved budget and verified free eligibility; OpenAI requires a separate paid scope and payment-mode approval.`))void run(async()=>{const result=await postLocal(base+'/providers/'+provider+'/evaluate',{approved:true,model,free_account_confirmed:provider!=='ollama'&&provider!=='openai',request_id:randomID()});setNotice(JSON.stringify(result));return result})}}>Evaluate multilingual quality</button>
 {(!bytezBlocked&&provider!=='openai'&&(provider!=='ollama'||!!configured?.trust_lan))&&<form onSubmit={e=>{e.preventDefault();const data=new FormData(e.currentTarget);void(async()=>{if(!await confirm(`Authorize ${provider} to process complete message text for ${account}, including ambiguity escalation, within these exact finite Free-only limits? No Gmail authority or paid fallback. This is a new budget; old usage is preserved.`))return;void run(()=>postLocal(base+'/providers/'+provider+'/grant',{approved:true,models:data.getAll('models').map(String),requests:Number(data.get('requests')),input_tokens:Number(data.get('input')),output_tokens:Number(data.get('output')),messages:Number(data.get('messages')),free_only_confirmed:true,request_id:randomID()}))})()}}><h3>Account consent and finite budget</h3><fieldset className="pm-engine-models"><legend>Models covered by this shared budget</legend>{models.map(m=><label key={m.model} className="v5-confirm-check"><input name="models" type="checkbox" value={m.model} defaultChecked={m.model===model} disabled={busy}/>{m.model}</label>)}</fieldset><div className="pm-engine-budget">{[['requests','Requests'],['input','Input tokens'],['output','Output tokens'],['messages','Distinct messages']].map(([name,label])=><label key={name} className="v5-field-label">{label}<input name={name} type="number" min={1} required disabled={busy}/></label>)}</div><label className="v5-confirm-check"><input type="checkbox" required disabled={busy}/>I verified this provider/account/model is free with billing disabled, and approve sharing complete message text for this account.</label><button className="v5-small-button" disabled={busy||!models.length}>Authorize this scope</button><button type="button" className="v5-small-button" disabled={busy} onClick={()=>void run(()=>postLocal(base+'/providers/'+provider+'/revoke',{}))}>Revoke account consent</button></form>}
 <Inspector><summary>Diagnostics</summary><pre>{JSON.stringify({models:state?.models,health:state?.health,grants:state?.grants,usage:state?.attempt_counts},null,2)}</pre></Inspector>
 <Inspector><summary>Existing Gemini chat configuration</summary><ChatAISettings account={account} compact/></Inspector></Inspector>
 {notice&&<p role="status" className="v5-mailbox-feedback">{notice}</p>}</section>
}

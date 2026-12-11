import {useState} from 'react'
import {SlidersHorizontal,Cpu,Mail} from 'lucide-react'
import {AppInstall} from './AppInstall'
import {MailLifecycleSettings} from './MailLifecycleSettings'
import {MailRecoverySettings} from './MailRecoverySettings'
import {Inspector} from './Inspector'
import {CanonicalRootSettings} from './CanonicalRootSettings'
import type {AccountId,EmailMessage} from '../api/emails'
import {AccountSelect} from './AccountSelect'
import {HybridAISettings} from './HybridAISettings'
import {AutomaticCleanup} from './AutomaticCleanup'
export function SettingsPage({account,onAccountChange,onOpen,onChanged}:{account:AccountId;onAccountChange:(account:AccountId)=>void;onOpen:(message:EmailMessage)=>void;onChanged:()=>void}){
 const [tab,setTab]=useState<'general'|'ai'|'mail'>('general')
 return <div className="pm-settings-workspace">
  <header className="pm-settings-account"><span>Account</span><AccountSelect account={account} onChange={onAccountChange}/></header>
  <nav className="pm-dashboard-tabs" aria-label="Settings sections">{[{id:'general',label:'General',icon:SlidersHorizontal},{id:'ai',label:'AI providers',icon:Cpu},{id:'mail',label:'Mail & cleanup',icon:Mail}].map(({id,label,icon:Icon})=><button key={id} aria-pressed={tab===id} onClick={()=>setTab(id as typeof tab)}><Icon size={16}/>{label}</button>)}</nav>
  <div className="pm-settings-content">{tab==='general'?<><MailLifecycleSettings key={account} account={account} onChanged={onChanged}/><AppInstall/><Inspector className="pm-settings-section"><summary>Category settings</summary><CanonicalRootSettings account={account} onChanged={onChanged}/></Inspector></>:tab==='ai'?<HybridAISettings key={account} account={account}/>:<><MailRecoverySettings key={account} account={account}/><AutomaticCleanup key={'cleanup-'+account} account={account} onAccountChange={onAccountChange} onOpen={onOpen} onChanged={onChanged} compact/></>}</div>
 </div>
}
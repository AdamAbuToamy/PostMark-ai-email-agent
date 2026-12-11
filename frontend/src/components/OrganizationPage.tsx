import { appURL } from '../deployment.ts'
import type {AccountId,EmailMessage} from '../api/emails'
import {AccountSelect} from './AccountSelect'
import {OrganizationPanel} from './OrganizationPanel'
import {HybridStatus} from './HybridStatus'
export function OrganizationPage({account,onAccountChange,onOpen,onChanged}:{account:AccountId;onAccountChange:(a:AccountId)=>void;onOpen:(m:EmailMessage)=>void;onChanged:()=>void}){
 return <div className="pm-organization-page">
  <div className="pm-settings-title"><AccountSelect account={account} onChange={onAccountChange}/><a className="v5-small-button" href={appURL(`/categories?account=${account}`)}>Manage categories</a></div>
  <HybridStatus account={account} compact/>
  <OrganizationPanel account={account} onOpen={onOpen} onChanged={onChanged}/>
 </div>
}

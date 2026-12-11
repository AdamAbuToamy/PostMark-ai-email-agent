import {useState} from 'react'
import {RefreshCw} from 'lucide-react'
import type {AccountId} from '../api/emails'
import {postLocal} from '../api/actions'
import {useControl,invalidateControl} from '../api/liveControl'
export function SyncHistoryCard({account}:{account:AccountId}){
 const {data,failed}=useControl(account),[busy,setBusy]=useState(false),[notice,setNotice]=useState('')
 const sync=data?.sync
 async function control(action:'resume'|'pause'|'retry'){
  setBusy(true);setNotice('')
  try{const result=await postLocal<{changed:number}>(`/api/control/${account}/sync`,{action});invalidateControl(account);setNotice(action==='retry'?`${result.changed} retries queued`:action==='resume'?'Sync on':'Sync off')}
  catch(e){setNotice(e instanceof Error?e.message:'Could not update sync')}finally{setBusy(false)}
 }
 return <section className="pm-dashboard-panel" aria-label="Gmail synchronization"><header><h2>Gmail sync</h2><button role="switch" aria-label="Gmail sync" aria-checked={!!sync?.enabled} className="pm-switch" disabled={busy||!sync} onClick={()=>void control(sync?.enabled?'pause':'resume')}>{sync?.enabled?'On':'Off'}</button></header><div className="pm-dashboard-mini">{[['Discovered',sync?.discovered],['Content available',sync?.bodies_available],['Waiting for content',sync?.bodies_remaining],['Retries',sync?.retries]].map(([label,count])=><div key={label}><strong>{typeof count==='number'?count.toLocaleString():'—'}</strong><span>{label}</span></div>)}</div><footer className="pm-dashboard-foot"><span role="status">{failed?'Reconnecting':notice||sync?.state||'Loading…'}</span><div className="pm-toolbar"><button className="v5-small-button" disabled={busy||!sync?.retryable} onClick={()=>void control('retry')}>Retry · {sync?.retryable??0}</button><button className="v5-small-button" aria-label="Refresh sync status" onClick={()=>invalidateControl(account)}><RefreshCw size={15}/></button></div></footer></section>
}
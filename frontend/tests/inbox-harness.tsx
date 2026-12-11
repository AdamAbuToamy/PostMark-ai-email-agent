import { useState } from 'react'
import { createRoot } from 'react-dom/client'
import { LocalCategory } from '../src/components/LocalCategory'
import type { AccountId } from '../src/api/emails'
function Harness() {
 const [account,setAccount]=useState<AccountId>('personal')
 const [revision,setRevision]=useState(0)
 return <><button onClick={()=>setRevision(v=>v+1)}>Refresh fixture</button><LocalCategory account={account} categoryId="other" title="Inbox" initialState="all" onOpen={()=>{}} onAccountChange={setAccount} revision={revision} onChanged={()=>setRevision(v=>v+1)}/></>
}
createRoot(document.getElementById('root')!).render(<Harness/> )
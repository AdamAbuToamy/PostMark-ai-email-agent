import {useState} from 'react'
import {createRoot} from 'react-dom/client'
import {MailRecoverySettings} from '../src/components/MailRecoverySettings'
import type {AccountId} from '../src/api/emails'
import '../src/styles/v5.css'
function Harness(){const [account,setAccount]=useState<AccountId>('personal');return <><button onClick={()=>setAccount('university')}>University fixture</button><MailRecoverySettings account={account}/></>}
createRoot(document.getElementById('root')!).render(<Harness/> )
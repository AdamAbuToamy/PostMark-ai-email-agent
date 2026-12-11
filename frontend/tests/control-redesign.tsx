import {createRoot} from 'react-dom/client'
import {SettingsPage} from '../src/components/SettingsPage'
import {UsageDashboard} from '../src/components/UsageDashboard'
import {CleanDashboard} from '../src/components/CleanDashboard'
import '../src/styles/v5.css'
import '../src/styles/control-pages.css'
const page=new URLSearchParams(location.search).get('surface'),props={account:'personal' as const,onAccountChange:()=>{},onOpen:()=>{},onChanged:()=>{}}
createRoot(document.getElementById('root')!).render(page==='settings'?<SettingsPage {...props}/>:page==='clean'?<CleanDashboard {...props}/>:<UsageDashboard {...props}/>)
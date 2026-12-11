import {createRoot} from 'react-dom/client'
import {AutomaticCleanup} from '../src/components/AutomaticCleanup'
import '../src/styles/v5.css'
createRoot(document.getElementById('root')!).render(<AutomaticCleanup account="personal" onAccountChange={()=>{}} onOpen={()=>{}} onChanged={()=>{}} compact/>)

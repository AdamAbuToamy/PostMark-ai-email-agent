import { createRoot } from 'react-dom/client'
import { SuggestedSections } from '../src/components/SuggestedSections'
import '../src/styles/v5.css'
createRoot(document.getElementById('root')!).render(<SuggestedSections account="personal" onChanged={()=>{}}/> )
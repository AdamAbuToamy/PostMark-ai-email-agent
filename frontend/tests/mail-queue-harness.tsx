import {createRoot} from 'react-dom/client'
import {MailActionQueue} from '../src/components/MailActionQueue'
import '../src/styles/v5.css'
createRoot(document.getElementById('root')!).render(<MailActionQueue account="personal"/>)

import {createRoot} from 'react-dom/client'
import {useControl} from '../src/api/liveControl'
function Harness(){const {data,failed}=useControl('personal');return <><span data-testid="total">{data?.progress.total??'Waiting'}</span><span data-testid="failed">{String(failed)}</span></>}
createRoot(document.getElementById('root')!).render(<Harness/>)

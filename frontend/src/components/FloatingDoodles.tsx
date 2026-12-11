import {memo,useEffect,useRef} from 'react'

const symbols=['✉️','📎','✏️','🧾','📚','💼','🎓','🔔','📩','🗂️','📬','📌']

/** Decorative transforms run in CSS, independently of live mailbox renders. */
export const FloatingDoodles=memo(function FloatingDoodles(){
 const root=useRef<HTMLDivElement>(null)
 useEffect(()=>{
  const update=()=>{if(root.current)root.current.dataset.paused=String(document.hidden)}
  update();document.addEventListener('visibilitychange',update)
  return()=>document.removeEventListener('visibilitychange',update)
 },[])
 return <div ref={root} className="v5-floating-doodles" aria-hidden="true">{symbols.map((symbol,index)=><span key={symbol} className={`v5-doodle d${index+1}`}>{symbol}</span>)}</div>
})

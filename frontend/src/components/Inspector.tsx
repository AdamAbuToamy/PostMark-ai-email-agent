import {Children,isValidElement,useCallback,useEffect,useId,useRef,useState,type DetailsHTMLAttributes,type ReactNode,type HTMLAttributes} from 'react'
import {createPortal} from 'react-dom'
import {Ellipsis,X} from 'lucide-react'

function titleText(node:ReactNode):string {
 if(typeof node==='string'||typeof node==='number')return String(node)
 if(Array.isArray(node))return node.map(titleText).join(' ')
 if(isValidElement<{children?:ReactNode}>(node))return titleText(node.props.children)
 return ''
}
function InspectorDialog({title,children,dismiss,id}:{title:ReactNode;children:ReactNode;dismiss:()=>void;id:string}){
 const dialog=useRef<HTMLDialogElement>(null),latestDismiss=useRef(dismiss)
 useEffect(()=>{latestDismiss.current=dismiss},[dismiss])
 useEffect(()=>{
  const node=dialog.current,previous=document.activeElement as HTMLElement|null
  if(!node)return
  node.showModal()
  const navigate=()=>latestDismiss.current()
  window.addEventListener('postmark:navigate',navigate);window.addEventListener('popstate',navigate)
  return()=>{window.removeEventListener('postmark:navigate',navigate);window.removeEventListener('popstate',navigate);node.close();if(previous?.isConnected&&!previous.closest('[inert]'))previous.focus({preventScroll:true})}
 },[])
 return <dialog ref={dialog} className="pm-inspector-dialog" aria-labelledby={id} onCancel={event=>{event.preventDefault();dismiss()}} onClose={dismiss} onClick={event=>{if(event.target===event.currentTarget)dismiss()}}><header className="pm-inspector-header"><div><small>POSTMARK</small><h2 id={id}>{title}</h2></div><button type="button" className="pm-icon-button" aria-label={`Close ${titleText(title)}`} onClick={dismiss}><X size={20}/></button></header><div className="pm-inspector-content">{children}</div></dialog>
}
/** Native toggle semantics preserve existing lazy reads; content opens in a focused sheet. */
export function Inspector({children,onToggle,className='',...props}:DetailsHTMLAttributes<HTMLDetailsElement>){
 const details=useRef<HTMLDetailsElement>(null),[active,setActive]=useState(false),id=useId()
 const items=Children.toArray(children)
 const heading=items.find(child=>isValidElement(child)&&child.type==='summary')
 const summary=isValidElement<HTMLAttributes<HTMLElement>>(heading)?heading.props:undefined
 const content=items.filter(child=>child!==heading)
 const inline=props.open===true
 const dismiss=useCallback(()=>{if(details.current)details.current.open=false},[])
 return <details {...props} ref={details} className={`pm-inspector ${className}`} onToggle={event=>{if(event.target!==event.currentTarget)return;setActive(event.currentTarget.open);onToggle?.(event)}}><summary {...summary} className={`pm-inspector-trigger ${summary?.className??''}`} aria-haspopup={inline?undefined:"dialog"}>{summary?.children??'Options'}<Ellipsis size={17} aria-hidden="true"/></summary>{inline&&<div className="pm-inspector-inline">{content}</div>}{!inline&&active&&createPortal(<InspectorDialog title={summary?.children??'Options'} dismiss={dismiss} id={id}>{content}</InspectorDialog>,document.body)}</details>
}

/** For transient action previews; confirmation handlers remain owned by the caller. */
export function FocusPanel({title,children,onClose}:{title:ReactNode;children:ReactNode;onClose:()=>void}){
 const id=useId()
 return createPortal(<InspectorDialog title={title} dismiss={onClose} id={id}>{children}</InspectorDialog>,document.body)
}

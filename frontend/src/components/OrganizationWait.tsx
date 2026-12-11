import {Inspector} from './Inspector'
export interface RuntimeWait {
 wait_detail?:{code:string;summary:string;retry_at:number|null}
 provider_waits?:{provider:string;model:string;reason:string;retry_at:number}[]
}
export function OrganizationWait({value}:{value:RuntimeWait}){
 const wait=value.wait_detail
 if(!wait||wait.code==='processing'||wait.code==='idle')return null
 return <div className="pm-organization-wait"><p role="status">{wait.summary}{wait.retry_at?<> · Next check <time>{new Date(wait.retry_at*1000).toLocaleString()}</time></>:null}</p>{!!value.provider_waits?.length&&<Inspector><summary>Provider cooldowns</summary>{value.provider_waits.map(p=><p key={p.provider+p.model}><bdi>{p.provider} · {p.model}</bdi> · {p.reason==='provider_rate_limited'?'429 cooldown':p.reason.replaceAll('_',' ')} · <time>{new Date(p.retry_at*1000).toLocaleString()}</time></p>)}</Inspector>}</div>
}

import type {ReactNode} from 'react'
export function MetricCards({items}:{items:{label:string;value:ReactNode;note?:ReactNode;tone?:'green'|'amber'}[]}){
 return <dl className="pm-metric-grid">{items.map(item=><div key={item.label} className={item.tone?`is-${item.tone}`:undefined}><dt>{item.label}</dt><dd>{typeof item.value==='number'?<data value={String(item.value)} title={item.value.toLocaleString()}>{Math.abs(item.value)>=1000000?new Intl.NumberFormat(undefined,{notation:'compact',maximumFractionDigits:1}).format(item.value):item.value.toLocaleString()}</data>:item.value}</dd>{item.note&&<small>{item.note}</small>}</div>)}</dl>
}

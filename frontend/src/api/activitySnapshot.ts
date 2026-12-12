import type {Activity,Operational} from './liveControl'

export function recentActivity(timestamp:number|undefined,now=Date.now()/1000){
 return timestamp!==undefined&&Number.isFinite(timestamp)&&timestamp<=now+5&&timestamp>now-20
}

/** Keep a slow full-control snapshot from overwriting newer live progress. */
export function activitySnapshot(feed:{data:Activity|null;failed:boolean},full:Operational|null,now=Date.now()/1000){
 const live=feed.failed?undefined:feed.data&&recentActivity(feed.data.refreshed_at,now)?feed.data:
  !full?.stale&&recentActivity(full?.activity.refreshed_at,now)?full?.activity:undefined
 const counts=live&&(!full?.observed_at||live.refreshed_at>=full.observed_at||full.stale)?live.message_counts:undefined
 const review=full?.progress.review
 return {live,total:counts?.total??review?.total,analyzed:counts?.analyzed??review?.analyzed,
  assigned:counts?.assigned??review?.assigned??review?.complete}
}

import test from 'node:test'
import assert from 'node:assert/strict'
import {activitySnapshot,recentActivity} from '../src/api/activitySnapshot.ts'
const live={refreshed_at:100,message_counts:{total:1000,analyzed:120,assigned:80},state:'Processing',active:[]}
const full={observed_at:90,stale:true,activity:{...live,refreshed_at:90},progress:{review:{total:1000,analyzed:100,assigned:70}}}
test('new live counters advance despite a delayed full-control refresh',()=>{
 const value=activitySnapshot({data:live,failed:false},full,101)
 assert.equal(value.analyzed,120);assert.equal(value.assigned,80);assert.equal(value.live.state,'Processing')
})
test('failed, expired and future-dated feeds are never represented as live',()=>{
 assert.equal(activitySnapshot({data:live,failed:true},full,101).live,undefined)
 assert.equal(activitySnapshot({data:live,failed:false},full,121).live,undefined)
 assert.equal(activitySnapshot({data:{...live,refreshed_at:200},failed:false},full,101).live,undefined)
 assert.equal(recentActivity(NaN,101),false)
 assert.equal(activitySnapshot({data:null,failed:false},null,101).analyzed,undefined)
})
test('a genuinely newer full snapshot wins; a fresh full feed can cover an old light snapshot',()=>{
 const newer={...full,stale:false,observed_at:102,activity:{...live,refreshed_at:102},progress:{review:{total:1000,analyzed:125,assigned:90}}}
 assert.equal(activitySnapshot({data:live,failed:false},newer,103).analyzed,125)
 assert.equal(activitySnapshot({data:{...live,refreshed_at:70},failed:false},newer,103).live.refreshed_at,102)
})

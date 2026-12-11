import test from 'node:test'
import assert from 'node:assert/strict'
import { readJson } from '../src/api/safeRead.ts'
const json = (value, status = 200) => new Response(JSON.stringify(value), {status})
test('successful GET preserves data and headers without a retry', async () => {
  let calls=0
  const value=await readJson('/api/example', {headers:{'X-Test':'present'},fetcher:async (url,init)=>{calls++;assert.equal(init.method,undefined);assert.equal(init.headers['X-Test'],'present');return json({count:7})}})
  assert.deepEqual(value,{count:7});assert.equal(calls,1)
})
test('a failed transport retries once and does not manufacture empty results', async () => {
 let calls=0
 const value=await readJson('/api/example',{backoffMs:0,fetcher:async()=>{if(++calls===1)throw new TypeError('Network unavailable');return json({messages:['a']})}})
 assert.deepEqual(value,{messages:['a']});assert.equal(calls,2)
})
test('authentication, validation and quota errors are never retried', async () => {
 for(const status of [400,401,403,404,409,429]){
  let calls=0
  await assert.rejects(readJson('/api/example',{fetcher:async()=>{calls++;return json({detail:'Specific error'},status)}}),/Specific error/)
  assert.equal(calls,1)
 }
})
test('temporary service failure may retry exactly once', async () => {
 let calls=0
 const value=await readJson('/api/example',{backoffMs:0,fetcher:async()=>++calls===1?json({detail:'Busy'},503):json({ok:true})})
 assert.equal(value.ok,true);assert.equal(calls,2)
})
test('caller cancellation never launches another read', async () => {
 let calls=0;const controller=new AbortController()
 await assert.rejects(readJson('/api/example',{signal:controller.signal,backoffMs:0,fetcher:async()=>{calls++;controller.abort(new DOMException('Account changed','AbortError'));throw controller.signal.reason}}),/Account changed/)
 assert.equal(calls,1)
})
test('a stuck connection has a finite deadline and one recovery attempt', async () => {
 let calls=0
 const value=await readJson('/api/example',{attemptMs:20,backoffMs:0,fetcher:async(_url,init)=>{
  if(++calls===2)return json({recovered:true})
  return new Promise((_resolve,reject)=>init.signal.addEventListener('abort',()=>reject(init.signal.reason),{once:true}))
 }})
 assert.equal(value.recovered,true);assert.equal(calls,2)
})
test('persistent transport failures stop after two attempts', async () => {
 let calls=0
 await assert.rejects(readJson('/api/example',{backoffMs:0,fetcher:async()=>{calls++;throw new TypeError('Still unavailable')}}),/Still unavailable/)
 assert.equal(calls,2)
})

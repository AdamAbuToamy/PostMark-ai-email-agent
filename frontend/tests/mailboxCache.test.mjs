import test from 'node:test'
import assert from 'node:assert/strict'
import {lastMailboxSnapshot, saveMailboxSnapshot, invalidateMailboxSnapshots, mailboxCacheGeneration} from '../src/api/mailboxCache.ts'
class MemoryStorage {
 values=new Map()
 get length(){return this.values.size}
 key(index){return [...this.values.keys()][index]??null}
 getItem(key){return this.values.get(key)??null}
 setItem(key,value){this.values.set(key,String(value))}
 removeItem(key){this.values.delete(key)}
}
const storage=new MemoryStorage()
Object.defineProperty(globalThis,'sessionStorage',{value:storage,configurable:true})
const url='/api/category-mailbox/personal/root?state=all&offset=0'
function put(path=url,value={items:[{message_id:'fixture'}]}){saveMailboxSnapshot(path,{counts:{all:1,new:1,done:0},total:1,...value},mailboxCacheGeneration())}
test.beforeEach(()=>invalidateMailboxSnapshots())
test('an exact list survives a page module reload, isolated by account/filter/page',async()=>{
 put()
 const reloaded=await import('../src/api/mailboxCache.ts?reload')
 assert.equal(reloaded.lastMailboxSnapshot(url).items[0].message_id,'fixture')
 for(const other of [url.replace('personal','university'),url.replace('state=all','state=new'),url.replace('offset=0','offset=50')])assert.equal(lastMailboxSnapshot(other),undefined)
})
test('mutations clear snapshots and prevent a pre-mutation read from resurrecting them',()=>{
 const previous=mailboxCacheGeneration();put();storage.setItem('unrelated','keep')
 invalidateMailboxSnapshots();saveMailboxSnapshot(url,{items:['obsolete']},previous)
 assert.equal(lastMailboxSnapshot(url),undefined);assert.equal(storage.getItem('unrelated'),'keep')
})
test('expired, future-dated and corrupt snapshots are not displayed',()=>{
 put();const now=Date.now
 try{Date.now=()=>now()+181000;assert.equal(lastMailboxSnapshot(url),undefined)}finally{Date.now=now}
 const key='postmark:mailbox-list:v1:'+url
 storage.setItem(key,JSON.stringify({at:Date.now()+5000,value:{items:['future']}}));assert.equal(lastMailboxSnapshot(url),undefined)
 storage.setItem(key,'broken');assert.equal(lastMailboxSnapshot(url),undefined)
 storage.setItem(key,JSON.stringify({at:Date.now(),value:{wrong:'shape'}}));assert.equal(lastMailboxSnapshot(url),undefined)
})
test('bodies, authentication, approval and unscoped endpoints cannot be cached',()=>{
 for(const path of ['/api/messages/personal/id/content','/api/local-messages/personal/id','/api/taxonomy/personal','/api/messages?limit=100','https://elsewhere/api/messages?account_id=personal']){
  put(path,{body:'must not be cached'});assert.equal(lastMailboxSnapshot(path),undefined)
 }
})
test('quota and unavailable storage cannot break successful list reads',()=>{
 Object.defineProperty(globalThis,'sessionStorage',{get(){throw new Error('Storage unavailable')},configurable:true})
 try{assert.doesNotThrow(()=>put());assert.equal(lastMailboxSnapshot(url).items.length,1)}finally{Object.defineProperty(globalThis,'sessionStorage',{value:storage,configurable:true})}
})
test('storage stays bounded and oversized entries are skipped',()=>{
 for(let i=0;i<40;i++)put(url+'&search='+i,{items:['x'.repeat(40000)]})
 const entries=[...storage.values.entries()].filter(([key])=>key.startsWith('postmark:mailbox-list:v1:'))
 assert.ok(entries.length<=24);assert.ok(entries.reduce((n,[,value])=>n+value.length,0)<=750000)
 put(url,{items:['x'.repeat(150001)]});assert.equal(lastMailboxSnapshot(url),undefined)
})

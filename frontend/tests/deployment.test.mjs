import test from 'node:test'
import assert from 'node:assert/strict'
import {appURL,randomID} from '../src/deployment.ts'

test('application URLs keep the prefix exactly once and preserve external URLs',()=>{
 const base='/apps/email-agent'
 assert.equal(appURL('/api/accounts',base),base+'/api/accounts')
 assert.equal(appURL('/categories?account=university',base),base+'/categories?account=university')
 assert.equal(appURL(base+'/assets/chunk.js',base),base+'/assets/chunk.js')
 for(const external of ['https://example.invalid/path','//example.invalid/path','blob:synthetic'])assert.equal(appURL(external,base),external)
 assert.equal(appURL('/api/accounts',''),'/api/accounts')
})

test('private HTTP UUID fallback uses cryptographic randomness without randomUUID',()=>{
 const descriptor=Object.getOwnPropertyDescriptor(globalThis,'crypto')
 const native=globalThis.crypto
 try{
  Object.defineProperty(globalThis,'crypto',{configurable:true,value:{getRandomValues:native.getRandomValues.bind(native)}})
  const values=Array.from({length:100},()=>randomID())
  assert.equal(new Set(values).size,100)
  assert.ok(values.every(value=>/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(value)))
 }finally{Object.defineProperty(globalThis,'crypto',descriptor)}
})

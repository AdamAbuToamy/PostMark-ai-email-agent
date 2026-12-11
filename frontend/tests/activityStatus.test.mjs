import test from 'node:test'
import assert from 'node:assert/strict'
import {activityStatus} from '../src/components/activityStatus.ts'
test('failed activity gives the actual cause, not one generic request error',()=>{
 for(const [code,expected] of Object.entries({provider_rate_limited:'Waiting for provider quota',provider_budget_exhausted:'Provider budget exhausted',context_exceeded:'Request exceeds model capacity',provider_request_rejected:'Provider rejected the request settings',network_unavailable:'Provider connection interrupted'}))assert.equal(activityStatus('failed',code),expected)
 assert.equal(activityStatus('failed',null),'Analysis could not finish')
})
test('successful work stays successful and validation is not called a network failure',()=>{
 assert.equal(activityStatus('saved',null),'Result saved');assert.equal(activityStatus('analyzing',null),'Reading and analyzing');assert.equal(activityStatus('needs_evidence',null),'Response needs a validation recheck')
})

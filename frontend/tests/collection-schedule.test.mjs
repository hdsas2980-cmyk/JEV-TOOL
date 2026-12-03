import test from 'node:test';
import assert from 'node:assert/strict';
import {executionFromValues,scheduleFields,scheduleLabel,scheduleEnableMessage} from '../src/collection/schedule.js';
import {draftFromValues} from '../src/collection/model.js';
test('manual excludes stale schedule inputs',()=>assert.deepEqual(executionFromValues({invocation:'manual',daily_at:'02:00',interval_seconds:'60'}),{lifecycle:'finite',invocation:'manual'}));
test('interval backwards compatible and daily excludes interval',()=>{
 assert.deepEqual(executionFromValues({invocation:'schedule',interval_seconds:'60'}),{lifecycle:'finite',invocation:'schedule',interval_seconds:60});
 assert.deepEqual(executionFromValues({invocation:'schedule',schedule_kind:'daily',daily_at:'02:00',interval_seconds:'60'}),{lifecycle:'finite',invocation:'schedule',daily_at:'02:00'});
 for(const value of ['24:00','2:00','02:61','02:00:00',''])assert.throws(()=>executionFromValues({invocation:'schedule',schedule_kind:'daily',daily_at:value}));
});
test('DingTalk draft uses shared schedule and explicit timezone label',()=>{
 const draft=draftFromValues({name:'x',application_ref:'a',people_scope:'all',window:'previous_day',connection_ref:'t',invocation:'schedule',schedule_kind:'daily',daily_at:'02:00'});
 assert.equal(draft.execution.daily_at,'02:00');assert.equal(draft.execution.interval_seconds,undefined);
 assert.match(scheduleFields,/北京时间 UTC\+8/);assert.match(scheduleLabel(draft.execution),/每日 02:00/);
});

test('enable confirmation distinguishes published daily plan from interval',()=>{
 assert.match(scheduleEnableMessage({daily_at:'02:15'}),/每天 02:15（北京时间）/);
 assert.doesNotMatch(scheduleEnableMessage({daily_at:'02:15'}),/间隔|undefined/);
 assert.match(scheduleEnableMessage({interval_seconds:120}),/每 120 秒.*完整间隔/);
 assert.match(scheduleEnableMessage({daily_at:'02:15'}),/不追补/);
});

import test from 'node:test';
import assert from 'node:assert/strict';
import {setNotificationPreferences,getNotificationPosition,isProgressNotice} from '../src/notification-preferences.js';
test('notification placements use an allowlist and safe fallback',()=>{
 for(const notification_position of ['top-left','top-center','top-right','bottom-left','bottom-center','bottom-right']){setNotificationPreferences({notification_position});assert.equal(getNotificationPosition(),notification_position);}
 setNotificationPreferences({notification_position:'arbitrary-css'});assert.equal(getNotificationPosition(),'top-right');
});
test('progress notices suppressed without hiding errors, warnings or outcomes',()=>{
 assert.equal(isProgressNotice('正在读取来源表与字段目录…'),true);
 assert.equal(isProgressNotice('正在保存草稿…'),true);
 assert.equal(isProgressNotice('正在提交，请等待结果后再关闭。','warning'),false);
 assert.equal(isProgressNotice('正在读取时发生错误','error'),false);
 assert.equal(isProgressNotice('正在读取失败'),false);
 assert.equal(isProgressNotice('来源目录已读取','success'),false);
});

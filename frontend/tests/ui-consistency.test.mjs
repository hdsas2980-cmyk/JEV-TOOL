import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {renderDashboard} from '../src/dashboard.js';
const read=path=>readFileSync(new URL(path,import.meta.url),'utf8');
test('login uses actual shared Element Plus components, not handwritten input skins',()=>{
 const login=read('../src/auth-dialog.js'),shared=read('../src/shared/form-components.js');
 for(const name of ['ElForm','ElFormItem','ElInput','ElButton']){assert.match(login,new RegExp(name));assert.match(shared,new RegExp(name));}
 assert.match(login,/h\(ElForm/);assert.match(login,/h\(ElInput/);assert.doesNotMatch(login,/<input|<button|login-introduction|login-vision|login-eyebrow/);
 assert.match(login,/fields.password = ''; fields.revealed = false/);
 assert.match(login,/autocomplete: 'current-password'/);
});
test('login has one CSS owner and identical component wrapper sizing',()=>{
 const css=read('../src/login.css'),legacy=read('../src/styles.css');
 assert.match(css,/\.login-form \.el-input__wrapper[^}]+min-height:40px/);
 assert.match(css,/\.login-form \.el-input[^}]+width:100%/);
 assert.doesNotMatch(legacy,/\.auth-card input|\.auth-password-field|\.login-introduction/);
 assert.doesNotMatch(css,/gradient|https?:\/\//);
});
test('legacy forms opt into shared controls in shell, managed dialogs, and gateway shadow DOM',()=>{
 assert.match(read('../index.html'),/app-shell jev-controls/);
 assert.match(read('../src/ui.js'),/classList.add\('jev-dialog','jev-controls'\)/);
 const gateway=read('../src/gateway/workspace.js');
 assert.match(gateway,/form-controls.css\?inline/);assert.match(gateway,/\$\{formStyles\}/);assert.match(gateway,/workspace jev-controls/);
 const css=read('../src/shared/form-controls.css');
 assert.match(css,/:not\(\[type=checkbox\]\)/);assert.match(css,/:not\(\[type=file\]\)/);assert.match(css,/:not\(\.el-input__inner\)/);
 assert.match(css,/prefers-reduced-motion/);
});
test('gateway uses the shared icon library and no longer defines private SVG paths',()=>{
 const source=read('../src/gateway/workspace.js');assert.match(source,/icon as sharedIcon/);assert.doesNotMatch(source,/const paths =|<path d="\$\{paths/);
});
test('host dashboard is not an obsolete editable Web settings entry',()=>{
 const html=renderDashboard({ready:true,summary:{},modules:[{key:'system',name:'主机服务',state:'ready',detail:'JEV 服务',resources:[],traffic:{}}]});
 assert.match(html,/主机服务/);assert.match(html,/参数在桌面端管理/);assert.doesNotMatch(html,/data-module="system"|进入系统设置/);
});

 test('gateway chrome consumes the canonical design tokens and has no marketing eyebrow',()=>{
 const css=read('../src/gateway/styles.css'),workspace=read('../src/gateway/workspace.js');
 const tokens=JSON.parse(read('../../design/design-tokens.json')).tokens;
 const names=new Set(Object.entries(tokens).flatMap(([group,values])=>Object.keys(values).map(name=>group+'-'+name)));
 for(const match of css.matchAll(/var\(--((?:color|font|space|size|layout|radius|motion)-[\w-]+)/g)) assert.ok(names.has(match[1]),match[1]);
 for(const selector of ['.page-head','.btn','.panel','.toolbar','th','td']){
 const escaped=selector.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
 const rule=css.match(new RegExp('(?:^|[}\\n])'+escaped+'\\{([^}]*)\\}'));
 assert.ok(rule,selector);assert.match(rule[1],/var\(--/);assert.doesNotMatch(rule[1],/#[\da-f]{3,8}\b/i);
 }
 assert.doesNotMatch(workspace,/JEV · GATEWAY|统一查看模块接口与SQL接口/);
 assert.doesNotMatch(css,/backdrop-filter:blur/);
 });

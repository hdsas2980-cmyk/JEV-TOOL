"""Run with Python Playwright and Edge/Chrome (or set JEV_VISUAL_BROWSER to a binary).
Starts its own loopback Vite server with no repository config or proxy.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from playwright.sync_api import expect, sync_playwright

FRONTEND = Path(__file__).resolve().parents[1]
SERVER = """
import {createServer} from 'vite';
const vite = await createServer({configFile:false,server:{host:'127.0.0.1',port:0,hmr:false},logLevel:'error'});
await new Promise((resolve,reject)=>vite.httpServer.once('error',reject).listen(0,'127.0.0.1',resolve));
console.log(vite.httpServer.address().port);
"""


def capture(page, path):
    page.screenshot(path=str(path), animations='disabled')


def fits(locator, container):
    a, b = locator.bounding_box(), container.bounding_box()
    assert a and b, (locator, a, b)
    assert a['x'] >= b['x'] - 1 and a['y'] >= b['y'] - 1, (locator, a, b)
    assert a['x'] + a['width'] <= b['x'] + b['width'] + 1, (locator, a, b)
    assert a['y'] + a['height'] <= b['y'] + b['height'] + 1, (locator, a, b)


def run(browser, address, evidence):
    for width, height, size in [(1280, 720, 'desktop'), (390, 700, 'narrow')]:
        page = browser.new_page(viewport={'width': width, 'height': height}, locale='zh-CN')
        network, errors = [], []

        def sandbox(route):
            if route.request.url.startswith(address + '/') and '/v1/' not in route.request.url:
                route.continue_()
            else:
                network.append(route.request.url)
                route.abort()

        page.route('**/*', sandbox)
        page.on('pageerror', lambda error: errors.append(error))
        page.goto(address + '/tests/fixtures/integration-wizard.html')
        page.locator('#new-task').click()
        task = page.locator('#task-editor-dialog')
        step = lambda name: task.locator(f'.editor-steps [data-step="{name}"]')
        action = lambda name: task.locator(f'[data-action="{name}"]')
        field = lambda name: task.locator(f'[data-path="{name}"]')
        content = task.locator('#editor-content')
        footer = task.locator('.editor-foot')
        expect(field('name')).to_be_visible()
        fits(action('pick-object'), content)
        for key in ('name',):
            fits(field(key), content)
        assert task.locator('.editor-head').bounding_box()['height'] <= 50
        assert task.locator('.editor-steps').bounding_box()['height'] <= 50
        expect(field('source_database')).to_have_count(0)
        expect(field('target_account')).to_have_count(0)
        expect(task.locator('.task-binding-grid,[data-test]')).to_have_count(0)
        if size == 'desktop':
            name_box,remark_box=field('name').bounding_box(),field('remark').bounding_box()
            assert abs(name_box['y']-remark_box['y'])<2
            assert remark_box['x']>name_box['x']+name_box['width']
        expect(field('schedule')).to_have_count(0)
        verify = field('target_options/action_options/verify_base_data')
        expect(verify).to_be_checked()
        verify.uncheck()
        expect(verify).not_to_be_checked()
        if size == 'desktop':
            fits(verify, content)
            fits(task.locator('.kingdee-options'), content)
        verify.check()
        delete = field('target_options/action_options/delete_missing_entries')
        expect(delete).not_to_be_checked()
        delete.check()
        expect(delete).to_be_checked()
        if size == 'desktop':
            fits(delete, content)
        delete.uncheck()
        capture(page, evidence / f'{size}-01-basic-empty.png')
        action('next').click()
        expect(task.locator('[data-org-picker]')).to_be_focused()
        expect(field('name')).to_have_attribute('aria-invalid', 'true')
        expect(field('name').locator('..')).to_contain_text('任务名称。')
        expect(step('basic')).to_have_attribute('aria-current', 'step')
        field('name').fill('只保存未完成草稿')
        remark = '\n采购说明 <A>\n到货后复核'
        expect(task.locator('textarea[data-path=remark]')).to_have_attribute('rows', '3')
        field('remark').fill(remark)
        expect(field('name')).not_to_have_attribute('aria-invalid', 'true')
        action('save').click()
        expect(footer).to_contain_text('草稿已保存')
        expect(field('remark')).to_have_value(remark)
        assert page.evaluate('fixtureCalls.save === 1 && fixtureCalls.validate === 0 && fixtureCalls.publish === 0')
        action('close').click()
        expect(task).not_to_be_visible()
        expect(page.locator('#new-task')).to_be_focused()

        page.locator('#sample-task').click()
        expect(field('name')).to_have_value('示例集成任务')
        # Feedback must occupy its own grid cell and leave both action groups fixed.
        controls = [action('check-step'), action('save'), action('next')]
        positions = [control.bounding_box() for control in controls]
        action('check-step').click()
        expect(task.locator('#editor-feedback')).to_contain_text('基本信息检查通过')
        for control, previous in zip(controls, positions):
            current = control.bounding_box()
            assert abs(current['x'] - previous['x']) <= 1, (previous, current)
            assert abs(current['y'] - previous['y']) <= 1, (previous, current)
            fits(control, footer)
        capture(page, evidence / f'{size}-02-basic-check-success.png')
        routes = task.locator('[data-org-picker]')
        expect(routes).to_contain_text('优品')
        expect(routes.locator('[data-task-org=one]')).to_be_checked()
        expect(task.locator('[data-path="source_id"],[data-path="target_profile_id"],[data-org-add]')).to_have_count(0)
        routes.locator('[data-task-org=one]').uncheck()
        expect(routes).to_have_attribute('aria-invalid','true')
        routes.locator('[data-task-org=one]').check()
        expect(routes.locator('[data-task-org=one]')).to_be_checked()
        routes.locator('[data-task-org=two]').check()
        expect(routes.locator('[data-task-org]:checked')).to_have_count(2)
        action('save').click()
        expect(footer).to_contain_text('草稿已保存')
        assert page.evaluate("fixtureCalls.lastSaved.target_options.org_routes.map(r=>r.org_code).join(',')")=='01,02'
        routes.locator('[data-task-org=two]').uncheck()
        capture(page,evidence / f'{size}-02-center-binding.png')
        field('name').fill('')
        action('check-step').click()
        expect(task.locator('#editor-feedback')).not_to_be_visible()
        expect(field('name')).to_have_attribute('aria-invalid','true')
        badge=field('name').locator('..').locator('[data-issue-tip]')
        expect(badge).to_be_visible()
        badge.focus()
        expect(task.locator('[role=tooltip]')).to_contain_text('名称')
        page.keyboard.press('Escape')
        expect(task.locator('[role=tooltip]')).to_have_count(0)
        expect(task).to_be_visible()
        for control, previous in zip(controls, positions):
            current = control.bounding_box()
            assert abs(current['x'] - previous['x']) <= 1, (previous, current)
            assert abs(current['y'] - previous['y']) <= 1, (previous, current)
            fits(control, footer)
        capture(page, evidence / f'{size}-02-basic-check-error.png')
        field('name').fill('示例集成任务')
        expect(task.locator('.org-picker [data-issue-tip]')).to_contain_text('未配置密码')
        capture(page, evidence / f'{size}-02-basic-binding-error.png')
        field('execution_mode').select_option('schedule')
        expect(field('schedule')).to_be_visible()
        field('execution_mode').select_option('manual')
        expect(field('schedule')).to_have_count(0)
        writeback=task.locator('.task-business-section [data-nx-writeback]')
        expect(writeback).not_to_be_checked()
        writeback.check()
        template=field('target_options/nx_writeback/template_id')
        expect(template).to_be_visible()
        expect(template).to_have_attribute('type','text')
        expect(template).to_have_attribute('inputmode','numeric')
        template.fill('1e2')
        action('next').click()
        expect(template).to_have_attribute('aria-invalid','true')
        template.fill('0')
        action('next').click()
        expect(template).to_have_attribute('aria-invalid','true')
        template.fill('101')
        capture(page, evidence / f'{size}-nx-writeback.png')
        step('source').click()
        expect(task.locator('[data-nx-writeback]')).to_have_count(0)
        step('basic').click()
        expect(template).to_have_value('101')
        writeback.uncheck()
        expect(field('target_options/nx_writeback/template_id')).to_have_count(0)

        step('source').click()
        expect(task.locator('.source-list-section')).to_contain_text('SourceTable')
        expect(task.locator('.join-summary-section')).to_contain_text('单表任务无需配置')
        fits(action('next'), footer)
        capture(page, evidence / f'{size}-03-source.png')
        step('filters').click()
        expr = task.locator('[aria-label="WHERE 条件表达式"]')
        expr.fill('S.Code =')
        task.locator('[data-parse]').click()
        expect(task.locator('[data-expression-feedback]')).to_contain_text('表达式缺少右侧值')
        capture(page, evidence / f'{size}-04-filter-error.png')
        step('preview').click()
        expect(content.locator('section').first).to_contain_text('配置检查')
        expect(content.locator('[data-review-field="filter"]')).to_be_visible()
        content.locator('[data-review-field="filter"]').click()
        expect(step('filters')).to_have_attribute('aria-current', 'step')
        expect(expr).to_be_focused()
        expect(expr).to_have_value('S.Code =')
        expr.fill('')
        task.locator('[data-parse]').click()
        expect(task.locator('[data-expression-feedback]')).to_contain_text('无附加条件')
        step('mapping').click()
        expect(task.locator('.mapping-table')).to_contain_text('仓库编码')
        fits(action('next'), footer)
        row_height=task.locator('[data-mapping-row="0"]').bounding_box()['height']
        capture(page, evidence / f'{size}-05-mapping.png')
        step('preview').click()
        action('check-step').click()
        expect(step('mapping')).to_have_attribute('aria-current','step')
        expect(task.locator('[data-mapping-row="0"]')).to_have_attribute('aria-invalid','true')
        expect(task.locator('#editor-feedback')).not_to_contain_text('正在检查')
        reason=task.locator('[data-mapping-row="0"] .mapping-invalid-cell [data-task-issue]')
        assert task.locator('[data-mapping-row="0"]').bounding_box()['height']==row_height
        reason.click()
        expect(task.locator('[role=tooltip]')).to_contain_text('当前目标字段不允许此值')
        capture(page,evidence / f'{size}-mapping-cause.png')
        page.keyboard.press('Escape')
        step('preview').click()
        expect(content.locator('[data-review-field="map-0"]')).to_contain_text('当前目标字段不允许此值')
        for control in (action('check-step'), action('save'), action('prev'), action('publish')):
            fits(control, footer)
        capture(page, evidence / f'{size}-06-preview-error.png')
        content.locator('[data-review-field="map-0"]').click()
        expect(step('mapping')).to_have_attribute('aria-current', 'step')
        expect(task.locator('[data-mapping-row="0"] [data-task-issue]')).to_contain_text('当前目标字段不允许此值')
        expect(action('publish')).not_to_be_visible()
        task.locator('.task-more-actions > summary').click()
        action('save-close').click()
        expect(task).not_to_be_visible()
        assert page.evaluate('fixtureCalls.save === 3 && fixtureCalls.validate === 1 && fixtureCalls.publish === 0')

        for kind in ('source', 'target'):
            page.locator(f'#{kind}-modal').click()
            modal = page.locator('.connection-editor-dialog')
            connection_action = lambda name: modal.locator(f'[data-connection-action="{name}"]')
            expect(modal).to_be_visible()
            box = modal.bounding_box()
            assert abs(box['x'] * 2 + box['width'] - width) < 2, box
            assert abs(box['y'] * 2 + box['height'] - height) < 2, box
            if size == 'desktop':
                assert box['height'] < 560, box
            fits(modal.locator('.editor-foot'), modal)
            expect(connection_action('maximize')).not_to_be_visible()
            connection_action('discover').click()
            key = 'server' if kind == 'source' else 'base_url'
            input_field = modal.locator(f'[data-connection-field="{key}"]')
            expect(input_field).to_be_focused()
            expect(input_field).to_have_attribute('aria-invalid', 'true')
            expect(input_field.locator('..').locator('.connection-field-error')).to_be_visible()
            capture(page, evidence / f'{size}-07-{kind}-modal-field-error.png')
            def check_directory():
                expect(modal.locator('[data-discover-value]')).to_have_count(21)
                boxes=modal.locator('.connection-layout > .editor-section')
                left,right=boxes.nth(0).bounding_box(),boxes.nth(1).bounding_box()
                result=modal.locator('.connection-result')
                assert result.evaluate('e=>e.scrollHeight>e.clientHeight && e.clientHeight>65')
                if size=='desktop':
                    assert abs(left['height']-right['height'])<=1, (left,right)
                    assert result.bounding_box()['height'] >= (240 if kind=='source' else 165)
                capture(page,evidence/f'{size}-{kind}-directory.png')
            if kind == 'target':
                input_field.fill('https://erp.invalid')
                expect(input_field).not_to_have_attribute('aria-invalid', 'true')
                modal.locator('[data-connection-field="username"]').fill('fixture')
                password = modal.locator('[data-connection-field="password"]')
                password.fill('fixture-only')
                connection_action('toggle-password').click()
                expect(password).to_have_attribute('type', 'text')
                connection_action('toggle-password').click()
                expect(password).to_have_attribute('type', 'password')
                connection_action('test').click()
                expect(modal.locator('#connection-error-account_id')).to_contain_text('请先发现账套')
                expect(connection_action('discover')).to_be_focused()
                connection_action('discover').click()
                check_directory()
                modal.locator('[data-discover-value="demo-account"]').click()
                expect(modal.locator('[data-connection-field="account_id"]')).to_have_value('demo-account')
                expect(modal.locator('#connection-error-account_id')).to_have_count(0)
                connection_action('test').click()
                expect(modal.locator('#connection-error-password')).to_contain_text('目标连接无法访问')
                expect(password).to_have_attribute('aria-invalid','true')
                expect(modal.locator('[data-discover-value="demo-account"]')).to_have_attribute('aria-pressed', 'true')
                capture(page, evidence / f'{size}-08-target-modal-test-error.png')
                connection_action('close').first.click()
                page.get_by_role('button', name='放弃修改', exact=True).click()
            else:
                input_field.fill('127.0.0.1')
                modal.locator('[data-connection-field="username"]').fill('fixture')
                modal.locator('[data-connection-field="password"]').fill('fixture-only')
                connection_action('discover').click()
                check_directory()
                token=modal.locator('.nx-token-sync')
                token.locator('summary').click()
                expect(token).to_have_attribute('open','')
                layout=modal.locator('.connection-layout')
                a,b=token.bounding_box(),layout.bounding_box()
                assert a['y'] >= b['y']+b['height']-1
                assert abs(a['width']-b['width'])<2
                assert token.evaluate('e=>e.scrollWidth<=e.clientWidth+1')
                assert token.locator('.nx-token-sync-grid > label').count()==8
                if size=='desktop':
                    cells=token.locator('.nx-token-sync-grid > label')
                    assert abs(cells.nth(0).bounding_box()['y']-cells.nth(3).bounding_box()['y'])<2
                token.screenshot(path=str(evidence/f'{size}-token-expanded.png'))
                capture(page,evidence/f'{size}-source-token-layout.png')
                connection_action('close').first.click()
                page.get_by_role('button', name='放弃修改', exact=True).click()
            expect(modal).not_to_be_visible()
        page.evaluate("""async () => {
          const {manageOrganization}=await import('/src/organizations.js');
          const {api}=await import('/src/api.js');
          const row={id:'internal-only-99',name:'优品',code:'01',references:[],source_id:'',target_id:''};
          api.integration.saveOrganization=async (id,data)=>{
            if(data.code==='02') throw Error('组织编码重复或使用了保留值 ALL。');
            window.orgSaved=[id,data.code];
          };
          await manageOrganization('org-edit',row.id,{items:[row],sources:[],targets:[]},()=>{});
        }""")
        org=page.locator('dialog.org-editor')
        expect(org).not_to_contain_text('internal-only-99')
        code=org.locator('[name=code]')
        expect(code).to_have_value('01')
        code.fill('ALL')
        org.locator('[data-save-org]').click()
        expect(org.locator('[data-issue-tip]')).to_contain_text('ALL 为保留值')
        code.fill('02')
        org.locator('[data-save-org]').click()
        expect(code).to_be_focused()
        expect(code).to_have_attribute('aria-invalid','true')
        org.locator('[data-issue-tip]').click()
        expect(org.locator('[role=tooltip]')).to_contain_text('组织编码重复')
        capture(page,evidence / f'{size}-org-error.png')
        page.keyboard.press('Escape')
        code.fill('01')
        expect(org.locator('[data-issue-tip]')).to_have_count(0)
        org.locator('[data-save-org]').click()
        expect(org).not_to_be_visible()
        assert page.evaluate('orgSaved')==['internal-only-99','01']
        assert page.evaluate('fixtureCalls.connectionSave === 0')
        page.evaluate("""async () => {
          const {api}=await import('/src/api.js');
          const {openInitialPush}=await import('/src/initial-push.js');
          window.pushCalls=[];
          api.integration.initialPush=async (id,body)=>{
            if(!body)return {name:'供应商',version:7,actions:['Save','Submit','Audit'],source:'YP.MMV',
              routes:[{org_code:'01',organization:'优品',name:'优品账套',account_id:'A01'},{org_code:'02',organization:'智能',name:'智能账套',account_id:'A02'}]};
            pushCalls.push(body);
            const org=body.org_code;
            const rows=[{record_id:'31',number:'V001',state:'deliver'},
              {record_id:'32',number:'V002',state:'update',fields:['Model.FName'],differences:[{path:'Model.FName',label:'名称',actual:'旧名称',expected:'新名称<测试>',source:'来源字段 · MMV.venName'}]},
              {record_id:'-9007199254740993',number:'V003',state:'bind',target_fid:org==='01'?'1001':'1002'},
              {record_id:'34',number:'V004',state:'verified'},
              {record_id:'36',number:'V006',state:'repair'},
              {record_id:'35',number:'V005',state:'target_duplicate'}];
            for(const r of rows)if(pushCalls.some(p=>p.org_code===org&&p.selected?.includes(r.record_id)))r.state='verified';
            return {status:body.mode==='preview'?'ready':'reconcile_required',rows,attempted:body.selected?.length||0,
              action:'mixed',confirm:'abc-'+org,next:null};
          };
          await openInitialPush('sample');
        }""")
        push = page.locator('.initial-push')
        abnormal = push.locator('.push-bar label:has([data-abnormal])')
        expect(abnormal).to_be_visible()
        left, right = abnormal.bounding_box(), push.locator('[data-export]').bounding_box()
        assert left['x'] + left['width'] <= right['x'] and abs((left['y']+left['height']/2)-(right['y']+right['height']/2)) < 2
        expect(push.locator('.push-bottom [data-abnormal]')).to_have_count(0)
        mode = lambda name: push.locator(f'[data-mode="{name}"]')
        expect(mode('deliver')).to_be_disabled()
        push.locator('[data-center][value="01"]').check()
        expect(mode('preview')).to_be_enabled()
        mode('preview').click()
        expect(mode('deliver')).to_be_disabled()
        push.locator('[data-all]').check()
        expect(mode('deliver')).to_have_text('更新金蝶')
        expect(push.locator('[data-system]')).to_have_count(0)
        expect(push.locator('[data-selection]')).to_have_text('已选 4 条')
        push.locator('[data-diff]').first.click()
        detail=page.locator('.push-diff')
        expect(detail).to_contain_text('旧名称')
        expect(detail).to_contain_text('新名称<测试>')
        expect(detail).to_contain_text('来源字段 · MMV.venName')
        capture(page,evidence/f'{size}-differences.png')
        detail.locator('footer [data-close]').click()
        expect(detail).not_to_be_visible()
        expect(push.locator('[data-row]:checked')).to_have_count(4)
        expect(mode('bind')).to_have_text('绑定及补回填')
        expect(push.locator('[data-origin]')).to_have_count(0)
        push.locator('[data-start]').fill('2026-12-14')
        expect(mode('deliver')).to_be_disabled()
        expect(push.locator('[data-row]')).to_have_count(0)
        push.locator('[data-end]').fill('2026-12-13')
        mode('preview').click()
        assert page.evaluate('pushCalls.length')==1
        push.locator('[data-end]').fill('2026-12-19')
        push.locator('[data-center][value="02"]').check()
        expect(mode('deliver')).to_be_disabled()
        mode('preview').click()
        expect(push.locator('thead th')).to_have_count(6)
        expect(push.locator('tbody tr')).to_have_count(12)
        assert push.locator('.push-org').evaluate_all('(tags)=>new Set(tags.map(t=>getComputedStyle(t).backgroundColor)).size')==2
        push.locator('[data-row="0"]').check()
        push.locator('[data-abnormal]').check()
        expect(push.locator('tbody tr')).to_have_count(10)
        expect(push.locator('[data-row]:checked')).to_have_count(0)
        expect(push.locator('tbody')).not_to_contain_text('映射字段一致')
        push.locator('[data-filter]').select_option('verified')
        expect(push.locator('[data-abnormal]')).not_to_be_checked()
        expect(push.locator('tbody tr')).to_have_count(2)
        push.locator('[data-filter]').select_option('')
        expect(push.locator('[data-row]')).to_have_count(8)
        expect(push.locator('[data-row]:checked')).to_have_count(0)
        push.locator('[data-row="2"]').check()
        assert push.locator('.push-targets').evaluate('(node)=>node.clientHeight >= node.scrollHeight-1')
        push.locator('.table-wrap').evaluate('(node)=>node.scrollTop=0')
        capture(page, evidence / f'{size}-09-initial-push.png')
        push.locator('[data-filter]').select_option('issue')
        expect(mode('bind')).to_be_disabled()
        push.locator('[data-filter]').select_option('bind')
        push.locator('[data-row="1"]').check()
        expect(mode('bind')).to_have_text('补回填 NX')
        mode('bind').click()
        expect(page.get_by_role('button',name='确认补回填 NX',exact=True)).to_be_visible()
        page.get_by_role('button',name='取消',exact=True).click()
        push.locator('[data-row="1"]').uncheck()
        push.locator('[data-row="0"]').check()
        push.locator('[data-row="2"]').check()
        expect(mode('bind')).to_have_text('首次绑定')
        expect(mode('deliver')).to_be_disabled()
        mode('bind').click()
        expect(page.locator('.el-message-box__message')).not_to_contain_text('历史导入')
        page.get_by_role('button',name='取消',exact=True).click()
        expect(mode('bind')).to_be_enabled()
        assert page.evaluate('pushCalls.length')==3
        mode('bind').click()
        page.get_by_role('button',name='确认绑定',exact=True).click()
        expect(push.locator('[role=status]')).to_contain_text('绑定已核实 2 / 2')
        assert page.evaluate("pushCalls.filter(p=>p.mode==='bind').map(p=>[p.org_code,p.confirm,p.selected])")==[[c,'abc-'+c,['-9007199254740993']] for c in ['01','02']]
        expect(mode('bind')).to_be_disabled()
        push.locator('[data-filter]').select_option('update')
        push.locator('[data-row="1"]').check()
        expect(mode('deliver')).to_have_text('更新金蝶')
        mode('deliver').click()
        page.get_by_role('button',name='确认更新金蝶',exact=True).click()
        expect(push.locator('[role=status]')).to_contain_text('更新金蝶已核实 1 / 1')
        assert page.evaluate("pushCalls.filter(p=>p.mode==='deliver').map(p=>[p.org_code,p.selected])")==[['02',['32']]]
        assert page.evaluate("pushCalls.slice(1).every(x=>!('origin' in x)&&x.date_from==='2026-12-14'&&x.date_to==='2026-12-19'&&x.date_field==='CreateTime')")
        push.locator('[data-date-field]').select_option('LastEditTime')
        expect(mode('deliver')).to_be_disabled()
        expect(push.locator('[data-row]')).to_have_count(0)
        if size=='desktop':
            page.evaluate("""async()=>{
              const {api}=await import('/src/api.js');
              window.bulkCalls=[];
              api.integration.initialPush=async(id,body)=>{
                bulkCalls.push(body);
                if(body.after==='50'&&body.mode==='preview')await new Promise(r=>setTimeout(r,900));
                const offset=Number(body.after||0),end=Math.min(1051,offset+body.limit);
                const rows=Array.from({length:end-offset},(_,i)=>({record_id:String(offset+i+1),number:`M${offset+i+1}`,state:body.mode==='preview'?'deliver':'verified'}));
                return {rows,confirm:body.org_code+':'+offset,attempted:body.selected?.length||0,
                  next:end<1051?String(end):null,status:body.mode==='preview'?'ready':'reconcile_required'};
              };
            }""")
            mode('preview').click()
            expect(push.locator('[role=status]')).to_contain_text('50 条 / 1 批')
            expect(push.locator('[data-export]')).to_be_disabled()
            expect(push.locator('tbody')).to_contain_text('M50')
            capture(page,evidence/'bulk-progress.png')
            expect(push.locator('[data-row]')).to_have_count(0)
            expect(push.locator('tbody tr')).to_have_count(1000)
            with page.expect_download() as downloaded:
                push.locator('[data-export]').click()
            from zipfile import ZipFile
            with ZipFile(downloaded.value.path()) as report:
                assert report.read('xl/worksheets/sheet1.xml').count(b'<row ')==2103
            push.locator('[data-abnormal]').check()
            expect(push.locator('[data-row]:checked')).to_have_count(0)
            push.locator('[data-abnormal]').uncheck()
            pager=push.locator('.el-pagination')
            expect(pager).to_contain_text('共 2102 条')
            fits(pager,push)
            assert pager.bounding_box()['y']>=push.locator('.table-wrap').bounding_box()['y']+push.locator('.table-wrap').bounding_box()['height']-1
            capture(page,evidence/'bulk-pager.png')
            push.locator('[data-all]').check()
            expect(mode('deliver')).to_have_text('更新金蝶')
            expect(push.locator('[data-selection]')).to_have_text('已选 2102 条')
            pager.locator('.btn-next').click()
            expect(push.locator('[data-row]:checked')).to_have_count(1000)
            jumper=pager.locator('.el-pagination__jump input')
            jumper.fill('3')
            jumper.press('Enter')
            expect(push.locator('[data-row]:checked')).to_have_count(102)
            pager.locator('.btn-prev').click()
            pager.locator('.el-select').click()
            push.get_by_role('option',name='100 条/页',exact=True).click()
            expect(push.locator('[data-row]:checked')).to_have_count(100)
            pager.locator('.el-select').click()
            push.get_by_role('option',name='全部显示').click()
            expect(push.locator('[data-row]:checked')).to_have_count(2102)
            expect(pager.locator('.btn-next')).to_be_disabled()
            mode('deliver').click()
            page.get_by_role('button',name='确认更新金蝶',exact=True).click()
            expect(push.locator('[role=status]')).to_contain_text('更新金蝶已核实 2102 / 2102')
            assert page.evaluate("bulkCalls.length===88 && ['01','02'].every(org=>new Set(bulkCalls.filter(p=>p.org_code===org&&p.mode==='deliver').flatMap(p=>p.selected)).size===1051)")
            push.locator('[data-center][value="02"]').uncheck()
            page.evaluate("""async()=>{
              const {api}=await import('/src/api.js');
              window.failedCalls=[];
              api.integration.initialPush=async(id,body)=>{
                failedCalls.push(body);
                const offset=Number(body.after||0),end=Math.min(585,offset+body.limit);
                const failed=failedCalls.some(p=>p.mode==='deliver');
                const rows=Array.from({length:end-offset},(_,i)=>{
                  const n=offset+i;
                  if(n===583)return {record_id:'5736',number:'test-2004',state:body.mode==='deliver'?'writeback_failed':failed?'repair':'deliver',writeback_error:'NX 回填失败，SQL Server 15517：无法以过程所有者执行，请管理员核对 NX 库所有者与 dbo 映射。'};
                  if(n===584)return {record_id:'5737',number:'test-2005',state:'repair'};
                  return {record_id:String(n+1),number:`V${n}`,state:n<13?'target_duplicate':'bind',target_fid:String(1000+n)};
                });
                return {rows,confirm:failed?'updated':'original',attempted:body.selected?.length||0,
                  next:end<585?String(end):null,status:body.mode==='preview'?'ready':'writeback_failed'};
              };
            }""")
            mode('preview').click()
            push.locator('[data-row="583"]').check()
            mode('deliver').click()
            page.get_by_role('button',name='确认更新金蝶',exact=True).click()
            expect(push.locator('[role=status]')).to_contain_text('15517')
            expect(push.locator('[data-all]')).to_be_enabled()
            expect(push.locator('[data-row]')).to_have_count(572)
            expect(push.locator('[data-row]:checked')).to_have_count(0)
            push.locator('[data-row="583"]').check()
            expect(mode('bind')).to_have_text('补回填 NX')
            expect(mode('deliver')).to_be_disabled()
            expect(push.locator('[data-row="584"]')).to_be_enabled()
            expect(push.locator('[data-row="582"]')).to_be_enabled()
            assert page.evaluate("failedCalls.length===14 && failedCalls[12].mode==='deliver' && failedCalls[12].selected.join()==='5736' && failedCalls[13].mode==='preview' && failedCalls[13].after==='550'")
            push.locator('.table-wrap').evaluate('(node)=>node.scrollTop=node.scrollHeight')
            capture(page,evidence/'writeback-failure.png')
        push.locator('footer [data-close]').click()
        expect(push).not_to_be_visible()
        assert not errors, errors
        assert not network, network
        print(f'{size}: five steps, source and target connection dialogs passed')
        page.close()


def main():
    evidence = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix='jev-wizard-visual-'))
    evidence.mkdir(parents=True, exist_ok=True)
    print(f'Evidence: {evidence}', flush=True)
    server = subprocess.Popen(['node', '--input-type=module', '-e', SERVER], cwd=FRONTEND, stdout=subprocess.PIPE, text=True)
    try:
        port = int(server.stdout.readline())
        with sync_playwright() as playwright:
            binary = os.environ.get('JEV_VISUAL_BROWSER')
            options = {'executable_path': binary} if binary else {'channel': 'msedge'}
            browser = playwright.chromium.launch(**options)
            try:
                run(browser, f'http://127.0.0.1:{port}', evidence)
            finally:
                browser.close()
    finally:
        server.terminate()
        server.wait(timeout=15)


if __name__ == '__main__':
    main()

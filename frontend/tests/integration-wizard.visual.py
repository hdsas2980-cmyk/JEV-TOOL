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
        for key in ('name', 'source_id', 'target_profile_id', 'target_type'):
            fits(field(key), content)
        assert task.locator('.editor-head').bounding_box()['height'] <= 50
        assert task.locator('.editor-steps').bounding_box()['height'] <= 50
        expect(field('source_database')).to_have_attribute('readonly', '')
        expect(field('target_account')).to_have_attribute('readonly', '')
        expect(field('schedule')).to_have_count(0)
        verify = field('target_options/action_options/verify_base_data')
        expect(verify).to_be_checked()
        verify.uncheck()
        expect(verify).not_to_be_checked()
        if size == 'desktop':
            fits(verify, content)
            assert verify.bounding_box()['x'] > field('target_actions').bounding_box()['x']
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
        expect(field('name')).to_be_focused()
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
        field('name').fill('')
        action('check-step').click()
        expect(task.locator('#editor-feedback')).to_have_class('editor-feedback error-text')
        for control, previous in zip(controls, positions):
            current = control.bounding_box()
            assert abs(current['x'] - previous['x']) <= 1, (previous, current)
            assert abs(current['y'] - previous['y']) <= 1, (previous, current)
            fits(control, footer)
        capture(page, evidence / f'{size}-02-basic-check-error.png')
        field('name').fill('示例集成任务')
        expect(task.locator('[aria-label="来源绑定"]')).to_contain_text('未配置密码')
        task.locator('[data-test="target"]').click()
        expect(task.locator('[aria-label="目标绑定"] [role="alert"]')).to_contain_text('目标连接无法访问')
        capture(page, evidence / f'{size}-02-basic-binding-error.png')
        field('execution_mode').select_option('schedule')
        expect(field('schedule')).to_be_visible()
        field('execution_mode').select_option('manual')
        expect(field('schedule')).to_have_count(0)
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
        capture(page, evidence / f'{size}-05-mapping.png')
        step('preview').click()
        action('check-step').click()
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
        assert page.evaluate('fixtureCalls.save === 2 && fixtureCalls.validate === 1 && fixtureCalls.publish === 0')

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
                modal.locator('[data-discover-value="demo-account"]').click()
                expect(modal.locator('[data-connection-field="account_id"]')).to_have_value('demo-account')
                expect(modal.locator('#connection-error-account_id')).to_have_count(0)
                connection_action('test').click()
                expect(modal.locator('#connection-foot-feedback')).to_contain_text('目标连接无法访问')
                expect(modal.locator('[data-discover-value="demo-account"]')).to_have_attribute('aria-pressed', 'true')
                capture(page, evidence / f'{size}-08-target-modal-test-error.png')
                connection_action('close').first.click()
                page.get_by_role('button', name='放弃修改', exact=True).click()
            else:
                connection_action('close').first.click()
            expect(modal).not_to_be_visible()
        assert page.evaluate('fixtureCalls.connectionSave === 0')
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

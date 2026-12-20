"""Isolated browser regression. After npm run build, run with Python Playwright + Chromium."""
import os
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


DIST = Path(__file__).resolve().parents[1] / 'dist'
MENU = ['接口管理', '应用授权', '访问策略', '调用日志', '接口总览']
GATEWAY = dict(endpoints=[], groups=[], apps=[], module_actions=[], module_action_conflicts=[], sources=[
    dict(id='fixture', name='测试数据源', driver='sqlite', database='fixture.db'),
])


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *_args):
        pass


def run(browser, base):
    page = browser.new_page(viewport={'width': 1280, 'height': 720})
    errors = []
    writes = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    role = 'admin'

    def fixture(route):
        url = urlsplit(route.request.url)
        if url.netloc != urlsplit(base).netloc:
            return route.abort()
        if route.request.method != 'GET':
            writes.append((route.request.method, url.path))
            return route.abort()
        if not url.path.startswith('/v1/'):
            return route.continue_()
        data = {
            '/v1/workspace/session': dict(authenticated=True, role=role, username='fixture'),
            '/v1/workspace/status': dict(ready=True),
            '/v1/gateway/status': dict(enabled=True),
            '/v1/gateway/workspace': GATEWAY,
            '/v1/collection/permissions': dict(role='collection', owner=False, domains=['sync'], grants=[]),
        }.get(url.path, dict(items=[]))
        return route.fulfill(json=data)

    page.route('**/*', fixture)
    page.goto(base + '/#gateway')
    expect(page.locator('h1').filter(has_text='接口管理')).to_be_visible()
    group = page.locator('[data-shell-group=gateway]')
    expect(group.locator(':scope > .shell-nav-children a')).to_have_text(MENU)
    page.get_by_role('button', name='收起导航').click()
    for label in page.locator('.shell-nav-row span').all():
        expect(label).to_be_hidden()
    expect(page.locator('#sidebar-nav a:visible')).to_have_count(1)  # Only the home icon.
    trigger = page.get_by_role('button', name='网关服务', exact=True)
    flyout = page.locator('#shell-flyout-gateway')
    trigger.focus()
    page.keyboard.press('Enter')
    expect(flyout).to_be_visible()
    expect(trigger).to_have_attribute('aria-expanded', 'true')
    expect(flyout.get_by_role('link')).to_have_text(MENU)
    expect(flyout.get_by_role('link', name='接口管理')).to_be_focused()
    assert page.url.endswith('#gateway/apis')
    assert flyout.bounding_box()['x'] > page.locator('#sidebar-nav').bounding_box()['width']
    page.keyboard.press('Escape')
    expect(flyout).to_be_hidden()
    expect(trigger).to_be_focused()
    page.keyboard.press('Space')
    expect(flyout).to_be_visible()
    page.locator('h1').filter(has_text='接口管理').click(position={'x': 10, 'y': 8}, force=True)
    expect(flyout).to_be_hidden()
    trigger.click()
    flyout.get_by_role('link', name='接口总览').click()
    expect(flyout).to_be_hidden()
    expect(page.locator('h1').filter(has_text='接口总览')).to_be_visible()
    assert page.url.endswith('#gateway/modules')
    trigger.click()
    page.get_by_role('button', name='集成服务', exact=True).click()
    expect(flyout).to_be_hidden()
    expect(page.locator('#shell-flyout-integration')).to_be_visible()
    page.keyboard.press('Escape')
    trigger.click()
    flyout.get_by_role('link', name='接口管理').click()
    page.get_by_role('link', name='数据源', exact=True).click()
    expect(page.get_by_text('测试数据源', exact=True)).to_be_visible()
    expect(page.get_by_role('button', name='连接测试')).to_be_visible()
    assert page.url.endswith('#gateway/sources')
    expect(page.locator('#shell-flyout-gateway a[data-context=apis]')).to_have_attribute('aria-current', 'location')
    page.get_by_role('link', name='返回接口管理').click()
    expect(page.locator('h1').filter(has_text='接口管理')).to_be_visible()
    page.go_back()
    expect(page.locator('h1').filter(has_text='数据源')).to_be_visible()
    page.set_viewport_size({'width': 640, 'height': 700})
    page.get_by_role('button', name='打开导航').click()
    drawer = page.get_by_role('dialog', name='工作台导航')
    expect(drawer).to_be_visible()
    expect(drawer.get_by_role('link', name='网关服务')).to_be_visible()
    expect(drawer.locator('[data-shell-group=gateway] .shell-nav-children a')).to_have_text(MENU)
    drawer.get_by_role('link', name='接口管理').click()
    expect(drawer).to_be_hidden()
    expect(page.locator('h1').filter(has_text='接口管理')).to_be_visible()
    role = 'collection'
    page.goto(base + '/?role=collection#gateway/sources')
    expect(page).to_have_url(base + '/?role=collection#sync/tasks')
    page.get_by_role('button', name='打开导航').click()
    expect(drawer.get_by_role('link', name='数据同步', exact=True)).to_be_visible()
    expect(drawer.locator('[data-shell-group=gateway]')).to_have_count(0)
    assert not errors, errors
    assert not writes, writes
    page.close()


def run_integration_history(browser, base):
    page = browser.new_page(viewport={'width': 1280, 'height': 720})
    source = '/v1/integration/tasks/task-1'
    records = source + '/records'
    command = source + '/commands/cmd-old'
    seen = []
    blocked = []
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    role = 'admin'

    def fixture(route):
        url = urlsplit(route.request.url)
        if url.netloc != urlsplit(base).netloc:
            blocked.append(url.path)
            return route.abort()
        method = route.request.method
        if method != 'GET':
            blocked.append((method, url.path))
            return route.abort()
        if not url.path.startswith('/v1/'):
            return route.continue_()
        seen.append((method, url.path, url.query))
        data = {
            '/v1/workspace/session': dict(authenticated=True, role=role, username='fixture'),
            '/v1/workspace/status': dict(ready=True),
            '/v1/workspace/dashboard': dict(modules=[dict(key='integration', name='集成服务', state='ready', resources=[dict(label='投递总数', value=2)])]),
            '/v1/integration/tasks': dict(items=[dict(id='task-1', name='采购订单测试', enabled=True,
                                                     revision=5, version=4, published_version=4)]),
            '/v1/integration/organizations': dict(items=[]),
            '/v1/collection/runs': dict(items=[]),
            '/v1/integration/sources': dict(items=[]),
            '/v1/integration/targets': dict(items=[]),
            '/v1/integration/logs': dict(items=[
                dict(kind='outbox', source_system='nx-task:task-1', run_id='cmd-old', action='集成投递'),
                dict(kind='readonly_run', config_id='task-2', run_id='run-other', action='其他预检'),
            ]),
            records: dict(items=[
                dict(command_id='cmd-new', source_record_id='42', kingdee_bill_no='PO-2', kingdee_fid='102'),
                dict(command_id='cmd-old', source_record_id='42', kingdee_bill_no='PO-1', kingdee_fid='101',
                     error_code='OLD_LOCK', error_message='目标已人工清理'),
            ]),
            command + '/review': dict(command_id='cmd-old', source_record_id='42', mapping_version=4,
                                      kingdee_document_exists=False, query_label='原目标已不存在'),
            '/v1/collection/adapters': dict(items=[]),
            '/v1/collection/tasks': dict(items=[]),
            '/v1/collection/resources': dict(items=[]),
            '/v1/collection/permissions': dict(role='collection', owner=False, domains=['sync'], grants=[]),
        }.get(url.path)
        if data is None:
            blocked.append((method, url.path))
            return route.fulfill(status=404, json={})
        return route.fulfill(json=data)

    page.route('**/*', fixture)
    page.goto(base + '/#integration/tasks')
    expect(page.locator('#sidebar-nav [data-shell-group=execution]')).to_have_count(0)
    page.get_by_role('row',name='采购订单测试',exact=False).get_by_role('link',name='执行记录').click()
    expect(page).to_have_url(base + '/#integration/records?task=task-1')
    expect(page.get_by_role('heading', name='执行记录', exact=True)).to_be_visible()
    old = page.get_by_role('row', name='cmd-old', exact=False)
    expect(old).to_contain_text('内码：101')
    old.get_by_role('button', name='核查目标状态').click()
    dialog = page.get_by_role('dialog', name='核查目标状态')
    expect(dialog.get_by_text('原目标已不存在')).to_be_visible()
    expect(dialog.get_by_role('button', name='解除本条限制')).to_have_count(0)
    page.keyboard.press('Escape')
    expect(dialog).to_be_hidden()
    expect(page).to_have_url(base + '/#integration/records?task=task-1')
    expect(page.get_by_role('link', name='历史联调留痕')).to_have_count(0)
    page.get_by_role('link', name='任务活动').click()
    expect(page.get_by_text('集成投递', exact=True)).to_be_visible()
    expect(page.get_by_text('其他预检')).to_have_count(0)
    page.get_by_role('link', name='查看全部日志').click()
    expect(page.get_by_text('其他预检')).to_be_visible()
    page.get_by_role('row',name='cmd-old',exact=False).get_by_role('link',name='执行记录').click()
    page.get_by_role('button',name='返回任务日志').click()
    expect(page.get_by_role('heading',name='任务日志',exact=True)).to_be_visible()
    page.goto(base + '/?obsolete#execution/records?task=task-1')
    expect(page).to_have_url(base + '/?obsolete#home/overview')
    page.goto(base + '/?bookmark#integration/records?task=task-1')
    expect(page).to_have_url(base + '/?bookmark#integration/records?task=task-1')
    expect(old).to_be_visible()
    page.get_by_role('button',name='返回任务列表').click()
    expect(page.get_by_role('heading',name='任务列表',exact=True)).to_be_visible()
    page.goto(base + '/?dashboard#home')
    page.get_by_role('button',name='进入集成服务').click()
    expect(page).to_have_url(base + '/?dashboard#integration/tasks')
    before = len([row for row in seen if row[1] == records])
    role = 'collection'
    page.goto(base + '/?role=collection#integration/records?task=task-1')
    expect(page).to_have_url(base + '/?role=collection#sync/tasks')
    assert len([row for row in seen if row[1] == records]) == before
    assert len([row for row in seen if row[1] == command + '/review']) == 1
    posts = [row for row in seen if row[0] == 'POST']
    assert not posts, posts
    assert not blocked, blocked
    assert not errors, errors
    page.close()


def main():
    assert (DIST / 'index.html').is_file(), 'Run npm run build in frontend first'
    with ThreadingHTTPServer(('127.0.0.1', 0), partial(QuietHandler, directory=DIST)) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(channel=os.environ.get('JEV_BROWSER_CHANNEL') or None)
                base = 'http://127.0.0.1:' + str(server.server_port)
                run(browser, base)
                run_integration_history(browser, base)
                browser.close()
        finally:
            server.shutdown()
            thread.join()
    print('PASS: shell and gateway navigation, integration history, read-only command review (mocked), obsolete route removal and roles')


if __name__ == '__main__':
    main()

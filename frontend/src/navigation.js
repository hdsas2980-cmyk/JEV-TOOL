import {createUuid} from './identifiers.js';
export const shellModuleOrder = ['home', 'integration', 'collection', 'gateway', 'ocr'];
export const modules = {
  home: {title: '首页', kicker: '运行概览', nav: [['overview', '运行概览']], requiresAuth: true},
  system: {
    title: '账户安全', kicker: '登录与认证', nav: [['security', '管理安全']], requiresAuth: true, hidden: true
  },
  ocr: {
    title: 'OCR识别', landing: 'templates', kicker: '影像识别', nav: [['templates', '模板列表'], ['logs', '日志'], ['overview', '接口说明']], requiresAuth: true
  },
  collection: {title: '采集服务', landing: 'tasks', kicker: '来源接入与持久化', nav: [['sources', '来源数据'], ['targets', '目标数据'], ['tasks', '采集列表'], ['runs', '采集日志'], ['apis', '接口说明']], requiresAuth: true},
  integration: {
    title: '集成服务', landing: 'tasks', kicker: '来源到目标', nav: [['sources', '来源链接'], ['targets', '目标链接'], ['tasks', '任务列表'], ['logs', '任务日志'], ['overview', '接口说明']], secondaryNav: [['records','执行记录']], requiresAuth: true
  },
  gateway: {
    title: '网关服务', landing: 'apis', kicker: '统一对外调用', nav: [['apis', '接口管理'], ['apps', '应用授权'], ['settings', '访问策略'], ['logs', '调用日志'], ['modules', '接口总览']], secondaryNav: [['sources','数据源']], requiresAuth: true
  }
};

const aliases = {print: 'system', interfaces: 'system', attendance: 'collection'};
const leafPages = items => items.flatMap(item => item[2]?.length ? leafPages(item[2]) : [item]);
const routePages = ({nav, secondaryNav = []}) => [...leafPages(nav), ...secondaryNav];
export function normalizeRoute(value = {}) {
  if(value.module==='attendance') value={...value,module:'collection',context:value.context==='logs'?'runs':'tasks'};
  const module = aliases[value.module] || value.module;
  const id = Object.hasOwn(modules, module) ? module : 'home';
  let requestedContext=value.context;
  if(id==='collection'&&['applications','databases'].includes(requestedContext))requestedContext='sources';
  if(id==='collection'&&requestedContext==='logs')requestedContext='runs';
  const hiddenCollectionContext=id==='collection'&&requestedContext==='principals';
  const pages = routePages(modules[id]);
  const fallback = id === 'gateway' ? modules[id].landing : pages[0][0];
  const context = hiddenCollectionContext||pages.some(([key]) => key === requestedContext) ? requestedContext : fallback;
  if (id === 'integration' && context === 'records' && !value.task) return {module:id, context:'tasks'};
  const route = {module: id, context};
  if (id === 'integration' && ['records','logs'].includes(context)) {
    if (value.task) route.task = String(value.task).slice(0, 200);
  }
  if (id === 'gateway' && context === 'apis' && value.editor) route.editor = String(value.editor).slice(0, 200);
  return route;
}
export function parseRoute(hash = '') {
  const [path, query = ''] = String(hash).replace(/^#/, '').split('?');
  const [module, context] = path.split('/');
  const params = new URLSearchParams(query);
  return normalizeRoute({module, context, task: params.get('task'), editor: params.get('edit')});
}
export function routeHash(value) {
  const route = normalizeRoute(value), params = new URLSearchParams();
  if (route.task) params.set('task', route.task);
  if (route.editor) params.set('edit', route.editor);
  const query = params.toString();
  return `#${route.module}/${route.context}${query ? '?' + query : ''}`;
}
export function routeLabel(value) {
  const route = normalizeRoute(value);
  if (route.editor) return route.editor === 'new' ? '创建 API' : '编辑 API';
  if (route.module === 'collection' && route.context === 'principals') return '采集账户';
  if (route.module === 'integration' && route.context === 'logs' && route.task) return '任务活动';
  return routePages(modules[route.module]).find(([key]) => key === route.context)[1];
}
export function moduleLanding(module) {
  return normalizeRoute({module, context: Object.hasOwn(modules, module) ? modules[module].landing : undefined});
}
export function parentRoute(value) {
  const route = normalizeRoute(value);
  if (route.editor) return {module: 'gateway', context: 'apis'};
  if (route.module === 'integration') {
    if (route.context === 'records' || (route.context === 'logs' && route.task)) return {module:'integration', context:'tasks'};
  }
  if(route.module==='collection'&&route.context==='principals')return {module:'collection',context:'sources'};
  if(route.module==='collection'&&route.context==='runs')return {module:'collection',context:'tasks'};
  const first = route.module === 'gateway' ? modules.gateway.landing : routePages(modules[route.module])[0][0];
  return route.context === first ? {module: 'home', context: 'overview'} : {module: route.module, context: first};
}

// History stores only routes and non-secret list positions, never form values or credentials.
export function createNavigation({window: win, capture = () => ({}), canLeave = () => true, consumeOverlay = () => false, onChange = () => {}}) {
  const valid = value => value?.jevNavigation === 1 && typeof value.session === 'string' && Number.isInteger(value.index) && value.index >= 0;
  const initial = parseRoute(win.location.hash), saved = win.history.state;
  let current = valid(saved) && routeHash(saved.route) === routeHash(initial) ? {...saved, route: initial} : {
    jevNavigation: 1, session: createUuid(win.crypto), index: 0, route: initial, parent: null, view: {},
  };
  const views = new Map(), entryViews = new Map();
  const entryKey = entry => `${entry.index}:${routeHash(entry.route)}`;
  let restoring = false, traversing = false, queued = null;
  const drain = () => { traversing=false; const next=queued; queued=null; if(next)queueMicrotask(()=>navigate(next.value,next.options)); };
  win.history.replaceState(current, '', routeHash(current.route));
  if ('scrollRestoration' in win.history) win.history.scrollRestoration = 'manual';
  const remember = () => {
    const view = capture();
    if (view === undefined) return; // A pending route may not replace the last rendered view.
    current = {...current, view};
    views.set(routeHash(current.route), view);
    entryViews.set(entryKey(current), view);
  };
  const apply = next => {
    current = next;
    onChange(current.route, current.view || {});
  };
  function navigate(value, {replace = false, force = false} = {}) {
    const route = normalizeRoute(value);
    if(traversing||restoring){queued={value:route,options:{replace,force}};return false;}
    if (routeHash(route) === routeHash(current.route)) return false;
    if (!force && !canLeave()) return false;
    remember();
    win.history.replaceState(current, '', routeHash(current.route));
    const view = views.get(routeHash(route)) || (route.module === 'gateway' && current.route.module === 'gateway' ? current.view : {});
    const next = {jevNavigation: 1, session: current.session, index: current.index + (replace ? 0 : 1), route,
      parent: replace ? current.parent : current.route, view};
    // Pushing after Back discards the old forward branch (its indexes may be reused).
    for (const key of entryViews.keys()) if (Number(key.split(':', 1)[0]) >= next.index) entryViews.delete(key);
    win.history[replace ? 'replaceState' : 'pushState'](next, '', routeHash(route));
    apply(next);
    return true;
  }
  function traverse() {
    const saved = win.history.state;
    const route = parseRoute(win.location.hash);
    if (restoring) {
      if (valid(saved) && saved.session === current.session && saved.index === current.index) {restoring=false;drain();}
      return;
    }
    if (valid(saved) && saved.session === current.session && saved.index === current.index && routeHash(route) === routeHash(current.route)) return;
    const known = valid(saved) && saved.session === current.session;
    const next = known ? {...saved, route} : {jevNavigation: 1, session: current.session, index: current.index + 1, route, parent: current.route, view: {}};
    // Browser Back closes the top layer first, using the same cancel/dirty/busy guard as Esc.
    if (consumeOverlay() || !canLeave()) {
      const delta = current.index - next.index;
      if (delta) { restoring = true; win.history.go(delta); }
      else {win.history.replaceState(current, '', routeHash(current.route));drain();}
      return;
    }
    remember();
    next.view = known ? entryViews.get(entryKey(next)) || next.view : views.get(routeHash(route)) || next.view;
    win.history.replaceState(next, '', routeHash(route));
    apply(next);drain();
  }
  win.addEventListener('popstate', traverse);
  win.addEventListener('hashchange', traverse);
  return {
    get route() { return current.route; },
    get view() { return current.view || {}; },
    get parent() { return current.parent ? normalizeRoute(current.parent) : parentRoute(current.route); },
    navigate,
    checkpoint(){if(traversing||restoring)return;remember();win.history.replaceState(current,'',routeHash(current.route));},
    back() {
      if(traversing||restoring)return;
      if (current.index > 0 && current.parent) {traversing=true;win.history.back();}
      else navigate(parentRoute(current.route), {replace: true});
    },
    dispose() { win.removeEventListener('popstate', traverse); win.removeEventListener('hashchange', traverse); },
  };
}

// Share only pending page reads; navigation decides separately whether to accept a result.
export function createReadCoalescer() {
  const pending = new Map();
  return {
    run(key, read) {
      if (pending.has(key)) return pending.get(key);
      const result = Promise.resolve().then(read).finally(() => {
        if (pending.get(key) === result) pending.delete(key);
      });
      pending.set(key, result);
      return result;
    },
    clear() { pending.clear(); },
  };
}

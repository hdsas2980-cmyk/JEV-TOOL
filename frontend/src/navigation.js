import {createUuid} from './identifiers.js';
export const modules = {
  home: {title: '首页', kicker: '运行概览', nav: [['overview', '运行概览']], requiresAuth: true},
  system: {
    title: '账户安全', kicker: '登录与认证', nav: [['security', '管理安全']], requiresAuth: true, hidden: true
  },
  ocr: {
    title: 'OCR识别', kicker: '影像识别', nav: [['overview', 'API接口'], ['templates', '模板列表'], ['logs', '日志']], requiresAuth: true
  },
  collection: {title: '采集服务', kicker: '来源接入与持久化', nav: [['apis', 'API接口'], ['sources', '来源数据'], ['targets', '目标数据'], ['tasks', '采集列表'], ['runs', '采集日志']], requiresAuth: true},
  integration: {
    title: '集成服务', kicker: '来源到目标', nav: [['overview', 'API接口'], ['sources', '来源链接'], ['targets', '目标链接'], ['tasks', '任务列表'], ['logs', '任务日志']], requiresAuth: true
  },
  gateway: {
    title: '网关服务', kicker: '统一对外调用', nav: [['apis', 'SQL API'], ['modules', '模块接口'], ['sources', '数据源'], ['apps', '应用授权'], ['settings', '访问策略'], ['logs', '调用日志']], requiresAuth: true
  },
  execution: {
    title: '集成执行', kicker: '任务运行与联调', nav: [['tasks', '任务状态'], ['records', '执行记录'], ['evidence', '联调留痕']], requiresAuth: true
  }
};

const aliases = {print: 'system', interfaces: 'system', attendance: 'collection'};
export function normalizeRoute(value = {}) {
  if(value.module==='attendance') value={...value,module:'collection',context:value.context==='logs'?'runs':'tasks'};
  const module = aliases[value.module] || value.module;
  const id = Object.hasOwn(modules, module) ? module : 'home';
  let requestedContext=value.context;
  if(id==='collection'&&['applications','databases'].includes(requestedContext))requestedContext='sources';
  if(id==='collection'&&requestedContext==='logs')requestedContext='runs';
  const hiddenCollectionContext=id==='collection'&&requestedContext==='principals';
  const context = hiddenCollectionContext||modules[id].nav.some(([key]) => key === requestedContext) ? requestedContext : modules[id].nav[0][0];
  const route = {module: id, context};
  if ((id === 'execution' && context !== 'tasks') || (id === 'integration' && context === 'logs')) {
    if (value.task) route.task = String(value.task).slice(0, 200);
    const version = Number(value.version);
    if (route.task && Number.isSafeInteger(version) && version > 0) route.version = version;
  }
  if (id === 'gateway' && context === 'apis' && value.editor) route.editor = String(value.editor).slice(0, 200);
  return route;
}
export function parseRoute(hash = '') {
  const [path, query = ''] = String(hash).replace(/^#/, '').split('?');
  const [module, context] = path.split('/');
  const params = new URLSearchParams(query);
  return normalizeRoute({module, context, task: params.get('task'), version: params.get('version'), editor: params.get('edit')});
}
export function routeHash(value) {
  const route = normalizeRoute(value), params = new URLSearchParams();
  if (route.task) params.set('task', route.task);
  if (route.version) params.set('version', route.version);
  if (route.editor) params.set('edit', route.editor);
  const query = params.toString();
  return `#${route.module}/${route.context}${query ? '?' + query : ''}`;
}
export function routeLabel(value) {
  const route = normalizeRoute(value);
  if (route.editor) return route.editor === 'new' ? '创建 API' : '编辑 API';
  if (route.module === 'collection' && route.context === 'principals') return '采集账户';
  return modules[route.module].nav.find(([key]) => key === route.context)[1];
}
export function parentRoute(value) {
  const route = normalizeRoute(value);
  if (route.editor) return {module: 'gateway', context: 'apis'};
  if (route.module === 'execution' && route.context !== 'tasks') return {module: 'execution', context: 'tasks'};
  if (route.module === 'integration' && route.context === 'logs' && route.task) return {module: 'integration', context: 'tasks'};
  if(route.module==='collection'&&route.context==='principals')return {module:'collection',context:'sources'};
  if(route.module==='collection'&&route.context==='runs')return {module:'collection',context:'tasks'};
  const first = modules[route.module].nav[0][0];
  return route.context === first ? {module: 'home', context: 'overview'} : {module: route.module, context: first};
}

// History stores only routes and non-secret list positions, never form values or credentials.
export function createNavigation({window: win, capture = () => ({}), canLeave = () => true, consumeOverlay = () => false, onChange = () => {}}) {
  const valid = value => value?.jevNavigation === 1 && typeof value.session === 'string' && Number.isInteger(value.index) && value.index >= 0;
  const initial = parseRoute(win.location.hash), saved = win.history.state;
  let current = valid(saved) && routeHash(saved.route) === routeHash(initial) ? {...saved, route: initial} : {
    jevNavigation: 1, session: createUuid(win.crypto), index: 0, route: initial, parent: null, view: {},
  };
  const views = new Map();
  let restoring = false, traversing = false, queued = null;
  const drain = () => { traversing=false; const next=queued; queued=null; if(next)queueMicrotask(()=>navigate(next.value,next.options)); };
  win.history.replaceState(current, '', routeHash(current.route));
  if ('scrollRestoration' in win.history) win.history.scrollRestoration = 'manual';
  const remember = () => {
    current = {...current, view: capture()};
    views.set(routeHash(current.route), current.view);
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
    next.view = views.get(routeHash(route)) || next.view;
    win.history.replaceState(next, '', routeHash(route));
    apply(next);drain();
  }
  win.addEventListener('popstate', traverse);
  win.addEventListener('hashchange', traverse);
  return {
    get route() { return current.route; },
    get view() { return current.view || {}; },
    get parent() { return current.parent || parentRoute(current.route); },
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

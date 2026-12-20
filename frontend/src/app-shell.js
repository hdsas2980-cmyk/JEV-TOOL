import { House, PanelLeft, Menu, ChevronDown, ChevronRight, X, ArrowLeftRight, Database, Users, Network, ScanLine, UserRound } from 'lucide';
import {moduleLanding, routeHash, shellModuleOrder} from './navigation.js';

const moduleIcons = {home:House, integration:ArrowLeftRight, sync:Database, dingtalk:Users, gateway:Network, ocr:ScanLine};
const svg = (nodes, size = 18) => `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${nodes.map(([tag, attrs]) => `<${tag} ${Object.entries(attrs).map(([name, val]) => `${name}="${val}"`).join(' ')}/>`).join('')}</svg>`;
const escapeText = value => String(value).replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));

export function shellMenu(allowedModules) {
  const allowed = new Map(allowedModules);
  return shellModuleOrder.filter(key => allowed.has(key)).map(key => {
    const {title, nav} = allowed.get(key), landing = moduleLanding(key);
    const children = key === 'home' ? [] : nav;
    return {key, title, landing, children};
  });
}

export function activeShellPage(route) {
  if (route.module === 'integration' && route.context === 'records') return {context:'tasks', current:'location'};
  if (route.module === 'gateway' && route.context === 'sources') return {context:'apis', current:'location'};
  if (['sync','dingtalk'].includes(route.module) && route.context === 'principals') return {context:'sources', current:'location'};
  return {context:route.context, current:route.task || route.editor ? 'location' : 'page'};
}

// Branches use disclosure controls; only leaves navigate. The same tree serves both layouts.
export function renderShellItems(key, items) {
  return items.map(([context,label,children]) => children?.length
    ? `<li><details class="shell-nav-subgroup"><summary>${escapeText(label)}${svg(ChevronRight,14)}</summary><ul class="shell-nav-level">${renderShellItems(key,children)}</ul></details></li>`
    : `<li><a href="${routeHash({module:key,context})}" data-module="${key}" data-context="${escapeText(context)}">${escapeText(label)}</a></li>`).join('');
}

export function createAppShell(app) {
  const doc = app.ownerDocument;
  const header = app.querySelector('.app-header');
  const nav = app.querySelector('#sidebar-nav');
  const workspace = app.querySelector('.app-workspace');
  const sessionControls = app.querySelector('#session-controls');
  const brand = header.querySelector('.brand');
  const narrow = doc.defaultView.matchMedia('(max-width: 760px)');
  let collapsed = false, activeModule, extraModule = null, role = null, account;

  const toggle = doc.createElement('button');
  toggle.type = 'button';
  toggle.className = 'shell-nav-toggle';
  brand.before(toggle);
  const drawer = doc.createElement('dialog');
  drawer.id = 'shell-nav-drawer';
  drawer.className = 'shell-nav-drawer';
  drawer.setAttribute('aria-labelledby', 'shell-drawer-title');
  drawer.innerHTML = `<div class="shell-drawer-heading"><strong id="shell-drawer-title">工作台导航</strong><button type="button" class="shell-nav-toggle" aria-label="关闭导航" autofocus>${svg(X)}</button></div>`;
  const drawerClose = drawer.querySelector('button');
  app.append(drawer);
  // The same navigation element and links serve both layouts, including local fixtures.
  nav.className = 'shell-navigation';
  header.querySelector('.header-context')?.remove();

  function updateToggle() {
    const label = narrow.matches ? '打开导航' : collapsed ? '展开导航' : '收起导航';
    toggle.setAttribute('aria-label', label);
    toggle.title = label;
    toggle.setAttribute('aria-expanded', String(narrow.matches ? drawer.open : !collapsed));
    toggle.innerHTML = svg(narrow.matches ? Menu : PanelLeft, 19);
  }
  function updateLayout() {
    const wasRailFocused = !!doc.activeElement?.closest('.shell-rail-trigger, .shell-flyout');
    closeFlyout({focus:false});
    if (wasRailFocused) toggle.focus();
    if (!narrow.matches && drawer.open) closeDrawer();
    const wasFocused = nav.contains(doc.activeElement);
    if (narrow.matches) {
      if (nav.parentElement !== drawer) drawer.append(nav);
      if (wasFocused && !drawer.open) toggle.focus();
      toggle.setAttribute('aria-controls', drawer.id);
      toggle.setAttribute('aria-haspopup','dialog');
    } else {
      if (nav.parentElement !== app) workspace.before(nav);
      toggle.setAttribute('aria-controls', nav.id);
      toggle.removeAttribute('aria-haspopup');
    }
    app.toggleAttribute('data-nav-collapsed', collapsed && !narrow.matches);
    updateGroups();
    updateToggle();
  }
  function closeDrawer({focus = true} = {}) {
    if (!drawer.open) return false;
    drawer.close();
    updateToggle();
    if (focus) toggle.focus();
    return true;
  }
  toggle.addEventListener('click', () => {
    if (narrow.matches) { closeAccount(); if (!drawer.open) drawer.showModal(); updateToggle(); return; }
    closeAccount();
    collapsed = !collapsed;
    updateLayout();
  });
  drawerClose.addEventListener('click', () => closeDrawer());
  drawer.addEventListener('cancel', event => {event.preventDefault(); closeDrawer();});
  drawer.addEventListener('click', event => {if(event.target === drawer) closeDrawer();});
  narrow.addEventListener('change', updateLayout);

  function closeFlyout({focus = true} = {}) {
    const flyout = nav.querySelector('.shell-flyout:popover-open');
    if (!flyout) return false;
    const trigger = flyout.parentElement.querySelector('.shell-rail-trigger');
    flyout.hidePopover();
    if (focus) trigger.focus({preventScroll:true});
    return true;
  }
  function positionFlyout(flyout) {
    const trigger = flyout.parentElement.querySelector('.shell-rail-trigger');
    const anchor = trigger.getBoundingClientRect();
    const headerBottom = header.getBoundingClientRect().bottom;
    flyout.style.left = `${Math.ceil(nav.getBoundingClientRect().right) + 6}px`;
    flyout.style.top = `${Math.max(headerBottom + 6, Math.min(anchor.top, doc.documentElement.clientHeight - flyout.offsetHeight - 8))}px`;
  }
  nav.addEventListener('beforetoggle', event => {
    const flyout = event.target;
    if (!flyout.matches('.shell-flyout') || event.newState !== 'open') return;
    closeAccount();
    // Place before paint; use the visible height to keep a low branch inside the viewport.
    requestAnimationFrame(() => {
      if (flyout.matches(':popover-open')) positionFlyout(flyout);
    });
  }, true);
  nav.addEventListener('toggle', event => {
    const flyout = event.target;
    if (!flyout.matches('.shell-flyout')) {
      const parent = flyout.closest('.shell-flyout:popover-open');
      if (parent) positionFlyout(parent);
      return;
    }
    const trigger = flyout.parentElement.querySelector('.shell-rail-trigger');
    const open = flyout.matches(':popover-open');
    trigger.setAttribute('aria-expanded', String(open));
    if (!open) return;
    positionFlyout(flyout);
    const first = flyout.querySelector('[aria-current]') || flyout.querySelector('a,summary');
    first?.focus({preventScroll:true});
  }, true);
  nav.addEventListener('scroll', () => closeFlyout(), {passive:true});
  doc.defaultView.addEventListener('resize', () => {
    const flyout = nav.querySelector('.shell-flyout:popover-open');
    if (flyout) positionFlyout(flyout);
  });

  function updateGroups() {
    nav.querySelectorAll('[data-shell-group]').forEach(group => {
      const key = group.dataset.shellGroup;
      const active = key === activeModule;
      group.classList.toggle('is-active-module', active);
      const disclosure = group.querySelector('[data-shell-disclosure]');
      if (!disclosure) return;
      const open = (narrow.matches || !collapsed) && (active || key === extraModule);
      disclosure.setAttribute('aria-expanded', String(open));
      // The current branch stays visible. Other branches can be previewed without navigating.
      disclosure.setAttribute('aria-disabled', String(active));
      const children = group.querySelector('.shell-nav-children');
      if (!open && children.contains(doc.activeElement)) group.querySelector(collapsed && !narrow.matches ? '.shell-rail-trigger' : '.shell-module-link')?.focus({preventScroll:true});
      children.hidden = !open;
    });
  }
  nav.addEventListener('click', event => {
    const disclosure = event.target.closest('[data-shell-disclosure]');
    if (!disclosure || disclosure.getAttribute('aria-disabled') === 'true') return;
    const key = disclosure.dataset.shellDisclosure;
    extraModule = extraModule === key ? null : key;
    updateGroups();
  });

  let menuKey;
  function render(session, route, allowedModules) {
    const nextMenu=allowedModules.map(([key])=>key).join(':');
    if (role !== session.role || menuKey !== nextMenu) {
      menuKey=nextMenu;
      role = session.role;
      extraModule = null;
      const landing = moduleLanding(role === 'collection' ? allowedModules[0]?.[0] || 'sync' : 'home');
      brand.dataset.module = landing.module;
      brand.href = routeHash(landing);
      brand.setAttribute('aria-label', role === 'collection' ? 'JEV 业务工作台' : 'JEV工作台首页');
      closeFlyout({focus:false});
      nav.innerHTML = `<ul class="shell-nav-groups">${shellMenu(allowedModules).map(({key,title,landing,children}) => {
        const label = escapeText(title), glyph = svg(moduleIcons[key]), items = renderShellItems(key,children);
        return `<li data-shell-group="${key}">
          <div class="shell-nav-row">
            <a class="shell-module-link${children.length ? ' shell-group-link' : ''}" href="${routeHash(landing)}" data-module="${key}" aria-label="${label}" title="${label}">${glyph}<span>${label}</span></a>
            ${children.length ? `<button type="button" class="shell-disclosure" data-shell-disclosure="${key}" aria-label="${label}子页面" aria-controls="shell-nav-${key}">${svg(ChevronRight,14)}</button><button type="button" class="shell-rail-trigger" popovertarget="shell-flyout-${key}" aria-controls="shell-flyout-${key}" aria-expanded="false" aria-label="${label}" title="${label}">${glyph}</button>` : ''}
          </div>
          ${children.length ? `<ul id="shell-nav-${key}" class="shell-nav-children" hidden>${items}</ul><div id="shell-flyout-${key}" class="shell-flyout" popover="auto" role="group" aria-label="${label}"><div class="shell-flyout-title" aria-hidden="true">${label}</div><ul>${items}</ul></div>` : ''}
        </li>`;
      }).join('')}</ul>`;
    }
    if (activeModule !== route.module) extraModule = null;
    activeModule = route.module;
    const page = activeShellPage(route);
    for (const link of nav.querySelectorAll('a')) {
      const current = link.dataset.module === route.module && (link.dataset.context === page.context || route.module === 'home');
      if (current) {
        link.setAttribute('aria-current', page.current);
        for (let branch = link.closest('details'); branch; branch = branch.parentElement.closest('details')) branch.open = true;
      }
      else link.removeAttribute('aria-current');
    }
    updateGroups();

    const signature = JSON.stringify([session.authenticated, session.role, session.username]);
    if (account === signature) return;
    account = signature;
    const username = escapeText(session.username || (role === 'collection' ? '业务账户' : '管理员'));
    sessionControls.innerHTML = session.authenticated
      ? `<details class="account-menu"><summary class="header-button" title="${username}">${svg(UserRound,16)}<span>${username}</span>${svg(ChevronDown,13)}</summary><div class="account-menu-items">${role === 'collection' ? '' : '<a href="#system/security" data-module="system" data-context="security">管理安全与认证说明</a>'}<button type="button" data-action="logout">退出登录</button></div></details>`
      : '<button type="button" class="header-button header-button-primary" data-action="login">登录管理面</button>';
  }
  function closeAccount({focus = false} = {}) {
    const menu = sessionControls.querySelector('.account-menu[open]');
    if (!menu) return false;
    menu.open = false;
    if (focus) menu.querySelector('summary').focus();
    return true;
  }
  doc.addEventListener('click', event => {if (!event.target.closest('.account-menu')) closeAccount();});
  doc.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !event.defaultPrevented && event.target.closest('.account-menu') && closeAccount({focus:true})) event.preventDefault();
  });
  updateLayout();
  return {render, closeDrawer, closeFlyout, closeAccount, get drawerOpen() {return drawer.open;}};
}

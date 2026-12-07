# 登录刷新掉线与密码眼睛修复（2026-12-04）

## 根因与修复
- 093214候选jev.env启用了JEV_COOKIE_SECURE=true，但用户采用LAN HTTP访问。首次登录时JS内存Bearer仍可工作；刷新后需要Cookie恢复，浏览器未保存/发送Secure Cookie，因此回到登录。
- 新安装直连HTTP模板改为false，与Settings及GUI默认值一致。HTTPS请求仍自动签发Secure Cookie；显式true始终严格保留，不按请求降级。未更改用户正在使用的配置，也不改JWT结构/有效期/密码策略。
- Web登录后额外进行不带Authorization的Cookie会话验证，并比对刚签发的令牌；被浏览器拒收时不进入假成功状态，显示可操作指引。刷新恢复同样仅凭Cookie验证。
- HttpOnly、SameSite=Strict、同源校验、CSRF、退出撤销和重置密码撤销保持。
- 密码显示/隐藏使用共享Lucide眼睛图标；后续UI整改将整个登录表单迁入真实Element Plus组件，详情见JEV-UI-COMPONENT-AUDIT-20261204.md。

## 已有安装的处置
如果继续使用HTTP局域网地址，在本机控制台“系统设置”取消“仅HTTPS传输管理会话”，保存后重启服务，重新登录即可；如果部署要求HTTPS，请保持选项开启，改用正确的HTTPS入口。程序更新保留既有配置，不会暗中关闭这一安全策略。HTTP兼容不等于加密传输。

## 验证边界
自动化覆盖HTTP/HTTPS × 显式Secure开关、重复Cookie-only会话读取、退出、密码重置、CSRF、伪造代理头不改变应用层Cookie策略。隔离浏览器覆盖3次刷新、退出、拒收Cookie提示。完整成品回归在构建完成后补记；没有远程发布授权，不覆盖v0.3.8正式资产。

## 最终交付

修复已整合入release-20261204-101038候选；2122后端/481Web/70桌面Node测试通过（另87后端跳过）。冻结Runtime独立安装验收完成，LAN HTTP真实登录后3次刷新均保持原任务页，退出后刷新正确失效。详细路径、快照数量、截图、哈希、退出证据和未验收边界见同目录JEV-UI-COMPONENT-AUDIT-20261204.md“最终候选与回归结果”。旧配置不会自动覆盖；继续运行旧安装时按上面的GUI步骤处理HTTPS-only与HTTP不匹配问题。

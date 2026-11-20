# jev-idcard 迁移闭环记录

日期：2026-11-18

## 迁移边界

- Web 主项目：`E:\jev狗头军师\Jev-workspace`
- 迁移前回滚点：`E:\jev狗头军师\Jev-workspace\artifacts\legacy-detach-20261118-144640\rollback-before-migration`
- 旧仓库：`E:\jev狗头军师\jev-idcard`
- 旧仓库不再参与 Jev-workspace 的启动、测试或打包；其现有未提交内容未删除、未重置，仅作为历史源码和人工回退参考保留。

## 已迁移内容

- 考勤、OCR、NX、金蝶、集成配置等非 GUI 业务代码已迁入 `backend/src/jev_workspace/core`。
- 活动源码统一使用 `jev_workspace.core.*`，不再导入 `jev_idcard.*`。
- `backend/pyproject.toml` 不再声明 `jev-idcard` 包依赖。
- `build-windows.ps1`、`start-local.ps1`、PyInstaller 配置和测试路径仅使用 Jev-workspace 自身目录。
- 发布审计禁止带入 `jev_idcard`、Tk、CustomTkinter、Pystray、Qt 和内置打印程序。
- 主库 `sqlite.db` 与考勤库 `attendance.sqlite3` 均纳入构建迁移和失败回滚逻辑。

## 数据核对

- `sqlite.db`：`PRAGMA quick_check=ok`
- `attendance.sqlite3`：`PRAGMA quick_check=ok`
- 旧正式包与最终候选包逐表记录数一致。
- 主库：46 条集成运行、6 条触发声明、3 条触发键、3 条金蝶 outbox、23 条设置。
- 考勤库三张业务表当前均为 0，数据库文件已完整迁移。

## 构建与静态回归

最终候选包：

`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261118-150916\jev-workspace`

- 后端：216 passed
- 前端：57 passed
- Ruff：通过
- ESLint：通过
- Vite 生产构建：通过
- PyInstaller：通过
- 发布目录大小：245.64 MiB
- 发布审计：`gui_modules=[]`、`gui_files=[]`、`printing_payload_present=false`

## 正式端口 Web 回归

- 旧包 PID 39720 与候选测试 PID 36828 已正常停止，8766/8876 确认释放后只启动一次最终候选包。
- 当前正式实例：PID 20264，`http://127.0.0.1:8766/`，`ready=true`。
- 启动日志：核心服务 0.218 秒，OCR 预热 1.770 秒，总就绪 1.988 秒。
- 本机回环地址自动管理会话有效，不需要输入口令。
- 首页、JS、CSS、工作台状态、系统参数、集成任务、考勤概览、OCR 状态均返回 200。
- 非法考勤日期和反向日期范围均返回 422。
- 已剥离打印路径 `/printing/admin.html` 返回 404。
- 真实浏览器验证系统参数、OCR、考勤、集成四个页面；控制台无 warning/error。
- 运行参数卡片按手风琴逻辑折叠与展开，交互正常。

## 验收边界

本记录证明源码迁移、旧目录依赖剥离、数据迁移、打包和本机 Web 回归闭环。现场 OCR 样本、真实钉钉采集及 NX 到金蝶业务写入仍属于业务联调验收，不以本次本机回归替代。

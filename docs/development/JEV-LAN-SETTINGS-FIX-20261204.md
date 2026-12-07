# 远程安装后局域网设置保存修复（2026-12-04）

## 问题与证据

用户在 release-20261204-075046-remote 在线安装后，服务运行中将 JEV_HOST 从 127.0.0.1 改为 0.0.0.0，保存报笼统 IPC 错误。

链路已在旧受管目录与 installation-v2 目录隔离复现：managed_edit 在监听地址/端口变化时 require_stopped 拒绝，env 及 profile 回滚。desktop_host 和 Electron 丢失已知错误原因。因此该次保存未改变监听地址；不是通过关闭保护或手动改 env 来处理。

## 修复

- 网络设置变化前刷新状态；运行中弹出明确的“停止、保存并启动”确认。
- 取消不停止、不保存，不丢输入；已停服的实例只保存、不自动启动。
- 未确认停服、身份异常或未知进程保持拒绝；不强杀、不接管、不重复启动。
- 保存失败保留输入；保存成功后立即更新界面修订号，启动失败明确告知已保存、应核对服务状态。
- Python 仍负责配置验证、CAS、env/profile 同步与进程归属；Electron 只编排已存在的窄接口。
- Python IPC 返回允许列表中的错误代码；Electron 映射固定中文说明，不显示驱动异常、凭据或原始 stderr。
- 不改防火墙，不降低生产鉴权，不改 sqlite.db 业务配置。

## 验证（候选构建前）

- Python：138 passed，覆盖 desktop host/settings/session、受管配置、installation-v2、release store。
- Node：70 passed，含取消、停服失败、保存失败、启动未就绪、非网络参数不重启等路径。
- Electron fixture：42 checks，含运行中开启 LAN、取消保留输入、确认后保存并恢复运行。
- 测试隔离，不接管用户实例；fixture 不证明真实跨机连通。
- 构建与真实进程验证结果在完成后补记；未授权覆盖旧 GitHub 资产，本修复不改变已发布标签。

## 当前旧版临时操作

先在“服务状态”正常停止服务，再到“系统设置”选择生产模式并勾选局域网、保存，然后启动服务。远端浏览器使用部署主机的实际局域网 IP 和保存端口，不用 0.0.0.0 作为访问地址。若仍无法连接，需独立核对网络与防火墙；本次不自动修改系统防火墙。


## 候选成品与最终验证

- 本地候选：`E:\jev狗头军师\Jev-workspace\backend\dist\candidates\release-20261204-083343\jev-workspace`。
- 产品基线仍为 v0.3.8，属于未发布的修复候选，不覆盖原 release-20261204-075046 或 GitHub v0.3.8。
- 构建代码指纹：`5e0c4d2de4fa13ae69db4e4cd5189d284658a1ba82156f5b3c6739d9428a7365`，623 项输入。
- 程序仓内容指纹：`134bb4d0c1549a13a73ff584381d084f5eb8eb0fa4735d522f0995266052b95e`。
- 构建全量 Python：2116 passed / 87 skipped。外部数据库专项未在本轮重跑，不能计作通过。
- Web 464 passed；Electron Node 70 passed；界面 fixture 42 checks。
- sqlite.db 从 release-20261204-075046 私有候选以 PreserveTaskConfiguration 快照保留：2 来源、2 目标、12 集成任务、2 暂存任务、1 OCR 模板、2 网关分组/1 来源/1 接口等逐项数量一致。
- 实际冻结 Runtime 在独立 installation-v2 根目录验证 7 checks：运行中直接修改遭明确拒绝且 env/profile 无变化；取消不换 PID；确认后新 PID 正常启动；profile/env/CAS hash 一致；本机回环及本机 LAN 适配器 IP 均可访问；关闭 LAN 后仅回环响应；正常停服退出无遗留。
- 真实进程测试通过显式导入上一轮已审核公开配置库，不执行私有任务、真实钉钉或金蝶写入。不等价于重新下载公开组件链路或另一主机跨机验收。
- 证据：`backend/dist/evidence/lan-save-20261204/`；构建：`backend/dist/evidence/builds/release-20261204-083343/build.log`。

### 单独发现的发布前风险（未在本轮混入修改）

第一次用私有候选种子创建全新 installation-v2 测试目录时，读取 WAL 模式 initial-data/sqlite.db 生成 sqlite.db-shm / sqlite.db-wal，后续严格文件集合验证拒绝启动。属于种子打包/只读访问的独立缺陷，非用户已运行服务的 LAN 保存故障；没有删除附属文件或绕过完整性校验来假装通过。失败目录保留于 evidence/lan-save-20261204/installation。随后使用已有公开数据库显式导入的独立目录 installation-public 验证 LAN 修复通过。下一次公开远程发布前必须处理并验证私有种子 WAL 固化/不可变读取路径，重新验证首次部署；当前修复候选不宣称远程分发验收完成。

### 回滚与边界

原 release-20261204-075046 及远程资产未改变。本次不自动切换用户实例、不改当前安装配置/数据库、不设置自启、不打开防火墙。候选含私有配置，仅限本地，不能整体上传。回滚须正常退出当前主程序与服务，使用原程序及其配套数据，不将测试目录覆盖实际安装。

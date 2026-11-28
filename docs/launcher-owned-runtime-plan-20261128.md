# JEV 主程序与内部运行时整改方案
日期：2026-11-28

## 目标

Windows 发布包只暴露一个用户主程序 `Jev.Launcher.exe`。Python 核心继续作为独立进程运行，既由 Windows 主程序管理生命周期，也保留未来 Linux、systemd 和容器部署能力。

```text
JEV\
├─ Jev.Launcher.exe          唯一用户主程序
├─ Runtime\
│  ├─ jev-runtime.exe        内部 Python 服务组件
│  └─ _internal\
├─ GUI\                      .NET 运行时和托管程序集
├─ frontend\
├─ jev.env
├─ sqlite.db
└─ cache.db
```

## 生命周期约束

1. 普通打开主程序不自动启动服务；登录自启动使用 `Jev.Launcher.exe --startup`，启动主程序并启动当前安装服务。
2. 关闭窗口或最小化只收起托盘，必须明确提示服务仍在运行。
3. 托盘或界面“退出 JEV”只提供确认或取消；确认后先正常停止服务，未确认停止时主程序拒绝退出。
4. Launcher 通过 Windows Job Object 对当前 Runtime 建立 `KILL_ON_JOB_CLOSE` 保护；Launcher 异常结束时清理内部运行时，防止孤儿服务。
5. GUI 只管理当前安装目录，不提供候选切换，不搜索或控制其他目录的实例。
6. `Runtime\jev-runtime.exe` 仍可用于无桌面维护和未来 Linux 服务入口，但不是 Windows 用户入口。

## 发布与兼容

- 新包身份：`root-apphost-runtime-v2`。
- 新运行时入口：`Runtime/jev-runtime.exe`。
- 新包拒绝根目录 `jev-workspace.exe`、`JEV.vbs` 和 `GUI/Jev.Launcher.exe`。
- Release Store 继续验证历史包的旧入口，但新构建只生成新布局。
- `Runtime` 与 `GUI` 作为不可变文件参与硬链接去重；`jev.env`、数据库和运行状态不参与共享。

## 验收门槛

1. 前端、Launcher、后端全量回归通过。
2. 构建后的全文件清单、Release Store 清单、源码指纹通过。
3. `sqlite.db`、`cache.db` 全表结构和数据与来源快照一致，12 个集成任务保持不变。
4. 隔离端口验证登录自启动、窗口关闭、正常退出、异常退出、运行时无窗口、首页与网关健康。
5. 不启动或切换正式 8766，不执行真实 NX 或金蝶写入。

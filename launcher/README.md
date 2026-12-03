# JEV Windows 主程序

`Jev.Launcher.exe` 是唯一面向用户的入口。Electron负责桌面交互和Windows集成，Python是唯一业务核心；两者独立进程，Linux可独立部署Python服务。

## 使用和生命周期

- 普通打开显示控制台，不自动启动服务，也不等待网络或检查稳定渠道。
- 启用Windows登录自启后，登录自动启动主程序和服务。
- 关闭窗口收至托盘；托盘可以打开主窗口。选择“退出JEV”须先停止所属Runtime；未能确认停止则不伪装退出。
- 同一主机只允许一个JEV版本。冲突时明确提示，不按进程名结束未知程序，不换端口绕过互斥。
- 首次下载与安装由独立下载器负责；主程序不兼任更新下载器。

## 三个管理页面

1. **服务状态**：启动、停止、重启、打开工作台、日志、当前用户登录自启。
2. **系统设置**：主机/端口、外部访问、部署、JWT有效期、账户与密码重置。密码最低8位并包含大小写字母、数字和符号。
3. **数据管理**：核心数据库配置、连接测试、备份、迁移及恢复验证。采集来源/目标和任务全部由Web管理，不在GUI重复配置。

配置由Python唯一读写入口管理：主机参数`jev.env`、身份`.auth`、模块配置核心数据库。菜单读取不锁住切换，丢弃过时结果；编辑离开仍有未保存保护。服务停止时本地配置仍可操作。

## 完整包布局

- 根`Jev.Launcher.exe`及`resources`、相邻DLL：Electron桌面。
- `Runtime/jev-runtime.exe`及`Runtime/_internal`：内部Python服务；不能作为第二个用户入口。
- `frontend`：业务Web界面。
- 持久配置与数据库遵循portable/受管安装的数据根绑定，不混入不可变程序回退。
- 新包没有WPF `GUI`目录，无需另外安装.NET桌面运行时。

不要单独移动完整包中的主程序或依赖。下载器是另一种首次安装入口，不是从完整包拆出一个exe使用。

## 开发与构建

完整构建使用`backend/build-windows.ps1`，显式提供来源测试/备份数据库并保留任务配置；默认唯一桌面是Electron。`launcher/build.ps1`和`launcher/package.ps1`均接受`-Bundle`、`-ProductVersion`并委托`package-electron.ps1`；要求新包已含Python Runtime，拒绝覆盖旧成品。

`Jev.Desktop`中的`npm test`测试协议、导航、权限和生命周期；隔离UI测试见其README。构建完整包还必须跑后端/Web回归、源码hash一致性、完整包/组件一致性和不同程序版本配对回退。

`build-wpf-legacy.ps1`及`package-wpf-legacy.ps1`保留历史维护，必须显式`-HistoricalRollback`；不进入当前发布管线。旧`JEV.cmd`已拒绝启动历史产物。WPF源码不再作为第二套当前GUI迭代。

## 验收边界

2026-12-03用户确认Windows登录自启主程序及服务、托盘打开、退出同时停服。代理不虚构Windows重新登录证据。当前产品版本按源码读取；本轮只构建本地候选，不自动发布远程。

六阶段范围和完整证据见`docs/development/JEV-SIX-STAGE-FINAL-AUDIT-20261203.md`。本机工程回归不代表真实钉钉、NX→金蝶、OCR质量、生产TLS或Linux真机验收。

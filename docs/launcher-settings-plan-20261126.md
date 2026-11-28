# GUI设置同源与包内交付（2026-11-26）

1. 删除宣传/演示/实现说明文案，左侧恢复系统设置分组，保留服务、日志、托盘。
2. GUI本机IPC与Web HTTP均调用settings_api的同一SPECS、configuration_view、save_configuration；唯一可写配置是安装目录jev.env。密码不回显、空值保留、revision冲突拒绝、跨进程文件锁与原子替换。
3. 明确保存值与运行值区别：保存修改不立即应用。GUI不缓存第二份业务参数，不用release-store profile覆盖端口；服务停止后从jev.env重新读取，下次启动生效。状态/停止只操作当前安装目录，不扫描同端口实例。
4. 构建默认交付GUI/Jev.Launcher.exe及JEV.vbs，WPF WinExe及子进程CreateNoWindow，不以cmd启动。GUI包含.NET桌面运行时并进入去重文件仓；原开发GUI绑定保留不改。
5. 只在新的8890隔离root验证配置双向一致、启停/重启、托盘和无控制台窗口；不访问业务数据库，不启动/覆盖8766。
6. 交付配置对应表、前后端/GUI测试、桌面截图及实际EXE证据。不宣称全部env键均可编辑，管理员密码及部署模式等仍受专门流程保护。

## 完成情况
六项均已完成。隔离端口8890→8891双向配置/重启/托盘及包内GUI验收通过；回归Python667、前端213、GUI62。详细证据见 E:\jev狗头军师\Jev-workspace\docs\launcher-settings-verification-20261126.md。未切换正式8766。

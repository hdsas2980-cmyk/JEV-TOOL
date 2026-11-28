# GUI设置同源与包内交付验收（2026-11-26）

## 结论

用户本轮两项要求已实现并完成隔离包实际验收：清理GUI说明性文案、恢复左侧设置，GUI/Web同源读写jev.env，新包交付GUI二进制及无命令窗口启动入口。未恢复候选版本选择器。

GUI只为本机界面，业务和配置处理仍由Python执行，不增加C#业务服务。

## 交付

- 版本：`release-20261126-112623`，未签名联调包。
- 包：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261126-112623\jev-workspace`
- GUI：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261126-112623\jev-workspace\GUI\Jev.Launcher.exe`
- 双击入口：`E:\jev狗头军师\Jev-workspace\backend\dist\release-20261126-112623\jev-workspace\JEV.vbs`
- 源码hash：`61f32608393708b1da8831f2148783c1d9505023d398bf37b64aea9c8b66c7b3`
- 内容hash：`d5eba20842a751733d08d1ac1b570b2c2ad82b880e576691c63472009bb45d9f`

## 配置对应表

| GUI / Web分组 | 参数键 | 数量 |
| --- | --- | ---: |
| 系统参数 | JEV_HOST、JEV_PORT、JEV_COOKIE_SECURE、JEV_ADMIN_SESSION_SECONDS、JEV_TOKEN_TTL_SECONDS | 5 |
| OCR参数 | JEV_OCR_WARMUP | 1 |
| 考勤参数 | JEV_DINGTALK_APP_KEY、JEV_DINGTALK_APP_SECRET、JEV_ATTENDANCE_SCHEDULER_ENABLED、JEV_ATTENDANCE_SCHEDULER_RUN_ON_STARTUP、JEV_ATTENDANCE_PEOPLE_INTERVAL_SECONDS、JEV_ATTENDANCE_RECORD_INTERVAL_SECONDS、JEV_ATTENDANCE_RECORD_LOOKBACK_DAYS | 7 |
| 接口参数 | JEV_API_KEY | 1 |
| 网关参数 | JEV_GATEWAY_ENABLED、JEV_GATEWAY_ALLOW_WRITES | 2 |

**同源范围为这16项，不等于env所有键都允许编辑。** 本次检查的原env还包含JEV_ADMIN_PASSWORD、JEV_CONFIG_VERSION、JEV_DEPLOYMENT_PROFILE、JEV_DEV_AUTO_LOGIN，仍走专用管理/部署流程。业务数据源、API、集成任务仍属于对应业务库。

GUI本机调用与Web GET/PUT /v1/workspace/settings使用同一SPECS、GROUPS、configuration_view和save_configuration。统一密钥留空保留/不回显、参数校验、revision冲突、跨进程文件锁和原子替换。修正管理页JEV_COOKIE_SECURE缺省值与后端不一致的问题；实际env中已有值不被覆盖。

保存值来源是当前安装根目录jev.env；运行值重启前可能不同。GUI不再用旧profile锁定端口，也不产生第二份业务配置。新包只绑定自身安装目录，不扫描其他版本。

## 自动回归

- Python全量：667 passed（构建日志记录1条warning，非失败）。
- 前端：213 passed，lint/build通过。
- GUI：62 cases passed，编译0警告0错误。
- 新Python同源/锁/冲突/校验/入口测试：12项，已包含于667项中，不重复累加。
- 源码指纹与包BUILD-IDENTITY一致；包内702个不可变文件逐文件SHA256核验通过。

## 实际包验收

只使用新的空数据安装目录：`E:\jev狗头军师\Jev-workspace\artifacts\launcher-settings-20261126\installed-test`。不使用真实SQLServer/NX/金蝶连接。

1. 由包根JEV.vbs打开GUI，再通过GUI启动服务8890。
2. HTTP与桌面控制入口的16项schema、分组、revision、保存值一致；密钥按配置状态核对，不导出明文。
3. Web写入考勤记录间隔3660后，桌面读回一致；旧revision写入被409拒绝。
4. GUI实际输入3720并保存，Web读回saved=3720、effective=3600。
5. GUI实际将端口8890改为8891，Web旧端口仍可访问；saved=8891、effective=8890。
6. GUI重启：旧PID27668停止，新PID13248监听8891，8890释放；重启后端口与采集间隔effective分别为8891和3720，与保存值相等。
7. Web运行参数页面显示5组、16项，系统参数显示新端口8891；保存DOM及截图。
8. 收起托盘后GUI窗口句柄为0；重新运行JEV.vbs恢复同一GUI PID21272和原窗口，GUI进程仍为1个，服务PID不变。
9. GUI正常停止当前隔离服务并退出，最终端口/进程检查另附cleanup.json。

## 无黑色命令窗口

- GUI EXE的PE subsystem=2（Windows GUI），不是控制台程序。
- VBS直接执行GUI EXE，不通过cmd。
- GUI调用Python控制器：UseShellExecute=false、CreateNoWindow=true；后端启动子进程使用CREATE_NO_WINDOW。
- 实际打开、启动、重启及托盘恢复未见伴随命令窗口。进程检查存在服务的后台conhost.exe，但MainWindowHandle=0且无标题，属于无可见窗口的宿主，不能表述为“没有conhost进程”。
- 没有全程高帧率录屏；结论基于实际桌面操作观察、窗口/进程检查和创建参数，不宣称所有系统环境均绝不闪窗。

## 空间及保护

- 包内不可变文件逻辑大小438,108,340字节，全部702文件接入硬链接去重。
- GUI及自包含.NET运行时逻辑大小179,960,593字节；相对现有其他版本的新增唯一内容合计191,116,904字节，不是以后每版固定新增这些空间。以上为内容字节统计，不是NTFS实际分配大小。
- 原29份配置/数据库/旧GUI绑定文件前后SHA256全部相同。
- 未启动或切换正式8766；未运行真实考勤任务和金蝶/NX业务。未进行正式签名、生产安装升级或回退验收。

## 证据目录

`E:\jev狗头军师\Jev-workspace\artifacts\launcher-settings-20261126`

包括release-build.txt、gui-tests.txt、frontend-tests.txt、config-audit.json、http-equality-8890.json、http-equality-8891.json、gui-save-web-read.json、before-restart.json、final-audit.json、tray-single-instance.json、processes-final-running.json、cleanup.json及GUI/Web截图。配置证据仅保留键名、状态及测试非密钥值。

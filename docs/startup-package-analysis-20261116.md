# JEV 启动超时与发布包体积分析（2026-11-16）

> 历史分析：下文描述撤回前的含打印包。随后已按用户要求撤回打印并切换现场无打印版本；最新部署、包体、数据保护与回归见 `print-removal-20261116.md`。不要将下文“未重启/未精简”的当时结论解释为当前状态。

结论：已完成启动逻辑定向优化、233 项后端回归及一次更新后冻结 EXE 的隔离验收。未重启、替换或停止现有 8766 服务；未删减当前发布包。包体精简目前是有依据的建议，不是已交付的精简版。

## 1. 先说明目录结构

权威源码根目录为 `E:/jev狗头军师/Jev-workspace`，不是当前任务 cwd 所在的旧打包应用目录。

```text
E:/jev狗头军师/Jev-workspace/
  backend/
    src/jev_workspace/      FastAPI、服务生命周期、进程控制、打印网关
    tests/                  后端隔离测试
    packaging/              PyInstaller、Python 依赖审计、Windows 管理菜单
    build/                  构建中间物，不应整体发给用户
    dist/release-*/          按时间戳隔离的候选发布物，不是全部都要分发
  frontend/                 Web 源码；发布只使用 dist 静态产物
  printing/
    src/print-server/       Node/pdfme 服务、网页设计器及测试
    src/print-agent/        Windows .NET/GDI 打印服务及测试
    build_runtime.py       生成可携带的打印运行时
  scripts/                  审计和回归入口
  docs/                     交付与分析文档
  artifacts/                测试日志、截图、验证构建物；不属于日常运行依赖
  design/, prototype/       设计规范和历史原型，不是正式服务入口
```

正在运行的包为：
`E:/jev狗头军师/Jev-workspace/backend/dist/release-20261116-000019/jev-workspace`。

```text
jev-workspace/
  jev-workspace.exe          后端入口，包含冻结 Python 模块
  _internal/                Python、OCR、图像处理、数据库原生依赖
  frontend/                 JEV 网页静态产物
  printing-runtime/
    node.exe                内置 Node，不要求用户安装 Node
    server/dist/            编译后的服务和网页资源
    server/public/          服务端读取的字体等资源
    server/node_modules/    npm 生产依赖及其随包内容
    agent/                  自包含 .NET 9 Windows Agent 和运行库
    seed/                   首次安装用的模板/配置种子，不是现场数据备份
    licenses/               再分发许可证
    RUNTIME.json            逐文件 SHA-256 清单
  print-data/               模板、作业、设备绑定、打印日志；必须保留
  sqlite.db                 业务配置库；必须保留
  attendance.sqlite3        考勤库；必须保留
  jev.env                   现场配置与秘密；必须保留，不公开
  .logs/service.log         后端运行日志
  .jev-service.json         已核验的 PID/创建身份/停止信号元数据
  *.cmd, JEV-Service.ps1    本机管理入口，不是额外 GUI 主程序
  RUNTIME-CONTENTS.json     仅 Python 层依赖审计，不覆盖整个打印运行时
```

`E:/jev狗头军师/Jev助手-狗头军师` 是既有应用目录；`E:/jev狗头军师/jev-idcard` 提供被复用的旧业务源码。二者都不应为了包体分析而清理或覆盖。

## 2. 包体实测：900M+ 来自哪里

初次只读盘点为 **972,316,491 字节，927.27 MiB，39,536 个文件**。这是文件逻辑长度之和，包含少量现有运行数据，不是 ZIP 大小，也不是 NTFS“占用空间”；日志、WAL 等可能继续变化。1 MiB = 1,048,576 字节。

| 部分 | MiB | 占整包 | 说明 |
| --- | ---: | ---: | --- |
| printing-runtime | 677.35 | 73.05% | 首要体积来源，39,251 文件 |
| _internal | 237.30 | 25.59% | OCR/图像计算/Python/数据库依赖 |
| jev-workspace.exe | 11.64 | 1.26% | 冻结入口与模块 |
| frontend | 0.29 | 0.03% | JEV 网页不是主要体积来源 |
| print-data | 0.33 | 0.04% | 此时少量运行数据，不能当缓存删除 |

打印运行时进一步分解：

| 部分 | MiB | 原因 |
| --- | ---: | --- |
| server/node_modules | 251.28 | 38,721 文件，生产依赖仍包含浏览器包、映射与声明 |
| agent | 139.81 | 自包含 .NET/AspNetCore/Windows 桌面运行时与资源 |
| server/dist | 111.61 | 设计器打包资源、worker、复制后的字体 |
| server/public | 85.79 | 字体与许可证等资源，又在 dist/client 出现一份 |
| node.exe | 82.96 | 为免安装 Node 而携带的运行时 |
| RUNTIME.json | 5.16 | 39,250 个被校验文件的路径及指纹；清单本身不自校验 |

`_internal` 的主要项为 OpenCV 100.72 MiB、ONNX Runtime 37.49 MiB、NumPy BLAS 20.18 MiB、RapidOCR 13.12 MiB、Pillow 12.43 MiB、JEV 模型/数据 10.49 MiB。不能把这些全部归类为旧 GUI。

有依据的冗余/随包元数据：

- `server/public` 与 `server/dist/client` 有 18 个清单指纹一致、且完整校验已通过的重复资源，合计 **85.79 MiB**，主要是字体。
- 全包 `.map`：4,796 文件，**90.47 MiB**。
- 全包 `.d.ts`：10,548 文件，**23.37 MiB**。
- 三类按当前盘点互不重叠，合计 **199.63 MiB**，只是待精简验证范围，不是可以立刻安全删除的承诺。
- npm 大项包含 `antd` 47.16 MiB、`@pdfme` 41.38 MiB、`lucide-react` 37.11 MiB、`lucide` 22.82 MiB、`@ant-design` 15.10 MiB。它们多为网页设计器依赖，不能误叫 Electron/Tk 一类桌面运行时。

## 3. GUI 依赖结论：仍然存在，需要分层表述

1. **旧 Tk/Qt 桌面入口：未检出。** 原构建与本次构建的 PYZ 重新检查均无被禁止的旧桌面模块；Python `_internal` 文件审计也通过。
2. **打印 Agent：明确带 WinForms 桌面运行时。** `printing/src/print-agent/src/WebPrint.Agent.Api/WebPrint.Agent.Api.csproj` 设置 `UseWindowsForms=true`，自包含发布会带 `System.Windows.Forms.dll`、`System.Windows.Forms.Design.dll`、资源程序集等。名称直接匹配 Forms/WindowsBase 的 44 文件共 **30.75 MiB**；这是识别出的相关载荷，不是“全部可以删除”的数量。
3. `RasterGdiPrinter.cs` 使用 `System.Drawing.Printing.PrintDocument`；`WindowsSpooler.cs` 也引用 `System.Drawing.Printing`。没有启动桌面窗口不等于不依赖桌面运行库，不能直接删除 Forms/Drawing DLL。
4. **OpenCV 也不是严格 headless 发行版。** 当前依赖为 `opencv-python 4.14.0.94`；对应构建信息为 `GUI: WIN32UI`、`Win32 UI: YES`、`FFMPEG: YES`。RapidOCR 1.2.3 的声明依赖包含 `opencv-python`。该 GUI 能力编译在 OpenCV 发行版中，不代表导入了旧 Tk 程序。FFmpeg DLL 单项约 29.10 MiB，但不能据此直接删文件。
5. 当前文件名盘点没有发现 Electron/libcef/WebView2 载荷；这只是本包的文件盘点，不代表外部 NX 宿主不需要自己的浏览器组件。

原 `RUNTIME-CONTENTS.json` 只审计 `_internal`/PYZ，不能据其 GUI 列表为空就宣称整包无 GUI。本次审计生成器已显式输出 `scope` 和 `not_audited`，README 也已纠正范围。没有改写正在运行包里的旧报告。

## 4. 启动超时的根因及已做优化

现场进程于 07:44:58.951 创建，两个打印子进程分别在 07:45:46.940、07:45:46.967 创建。只读健康检查确认 PID 22464 在 8766 正常提供服务，打印可用，不是服务一直没有启动。原日志没有时间戳，无法仅靠日志精确拆分每一阶段。

原启动顺序为：核心服务 → 同步等待完整打印校验 → 启动/等待打印引擎 → OCR 预热 → 写入受管状态 → HTTP 就绪。控制端默认仅等待 30 秒；打印校验本身已超过这个窗口。超时时不应再次启动实例。

只运行校验函数、不启动任何服务的 cProfile 结果：

| 项目 | 原实现耗时 |
| --- | ---: |
| 39,250 文件完整校验总计 | 47.838s |
| 78,500 次 Path.resolve | 29.707s |
| 文件打开 | 9.682s |
| SHA-256 file_digest | 2.245s |

每个文件都重复解析相同根路径，外加大量小文件打开；主要不是模型计算，也不是打印进程持续崩溃。

已实现的最小修改：

- 根目录只规范化一次；**每个载荷路径仍单独 resolve 并验证不能越界**。
- 4 个固定工作线程，按 128 文件分批提交，限制并发与任务数；**每次启动仍对每个文件计算完整 SHA-256**，不用时间戳缓存跳过校验。
- 完整校验成功前不允许启动任何引擎；数据初始化保持首次安装原子复制、绝不覆盖已有 `print-data`。
- 核心服务准备完后提前登记核验过的受管 PID，初始化期间能显示 `starting`，再次启动会复用状态并拒绝重复拉起；HTTP `ready` 仍等实际初始化完成。
- 增加按时间戳记录的核心、校验、引擎、OCR、总就绪阶段日志。
- 未增大原有 30 秒启动等待值，未修改现场配置、端口或进程所有权策略。

本机实测：只读优化后校验 20.149s；冻结 EXE 验收日志中的校验为 19.490s，核心 0.296s，打印全初始化 22.438s，OCR 预热 1.797s，lifespan 就绪 24.538s，**整个控制命令 27.008s 成功返回**。原 cProfile 与后续无剖析采样存在测试开销/文件缓存差异，不能把改善幅度当作跨机器承诺；本次未做系统冷缓存清理，也不承诺慢盘/杀毒扫描下必在 30 秒内完成。

## 5. 回归、产物和边界

- 后端：**233 passed**，62.67s；有 1 条 Starlette/httpx 兼容弃用警告，不是失败。
- 修改范围 Ruff：通过。全目录扫描发现未修改的 `test_ocr_images.py` 原有导入排序问题，未为了本任务顺带重排。
- 冻结 EXE：重新构建及 Python GUI 审计通过。
- 冻结启动：临时目录、独立 loopback 端口、首次种子安装、OCR 预热开启；30 秒控制等待、真实 HTTP 健康、匿名会话、管理员登录、打印状态全部通过。没有真实打印、远程考勤或金蝶写入。
- 冻结验证仅启动 1 个服务实例，正常停止后确认后端和所有已记录的子进程退出；现有 PID 22464 的创建身份及状态文件保持一致。
- 更早的源码隔离启动也在 26.584s 内就绪，但附加探针误用 `/v1/print/status`，该次报告保留失败记录；探针已改为正式 `/v1/print/service`，新增 3 个无服务启动的探针单元测试验证成功/失败清理，最终冻结验收通过。没有反复重启现有服务。

证据根目录：`E:/jev狗头军师/Jev-workspace/artifacts/startup-package-20261116`。

| 文件 | 作用 |
| --- | --- |
| package-inventory.json | 初次包体盘点、分组、重复资源与 GUI 名称文件 |
| backend-tests.log / backend-tests.xml | 233 项最终后端回归 |
| ruff-changed.log | 修改文件检查 |
| frozen-build.log | 独立 PyInstaller 构建日志 |
| startup-frozen/startup-regression.json | 最终冻结 EXE 启动/接口/退出/现有服务保全结果 |
| startup-frozen/service.log | 带时间戳的实际阶段耗时 |
| startup-source/ | 首次源码探针记录，保留其附加检查失败，不冒充通过 |
| frozen-comparison.json | 新旧 EXE 指纹、225 个依赖文件和 PYZ 比较 |
| base-library-comparison.json | ZIP 容器不同但 154 个条目内容完全相同 |

更新后后端验证产物：`E:/jev狗头军师/Jev-workspace/artifacts/startup-package-20261116/frozen-backend/jev-workspace`。**这是后端冻结验证产物，不是已完成精简的整包**；没有再复制一份 677 MiB 打印运行时，验收以只读方式引用现有包的引擎，全部可变数据位于临时目录。它不能被当作完整发布目录直接分发。

新 EXE SHA-256：`fb6e5aba10c0779935f9aa616c5c229637814fe36b21611d8c1c97e422fd69a9`。

本次没有将新 EXE 应用到现有服务。新旧 `_internal` 只有 `base_library.zip` 容器哈希不同，其 154 个条目内容一致；其余 224 文件哈希一致。后续切换应安排维护窗口，先备份并正常停止实际唯一实例，再成套核对新 EXE/依赖，保留现场数据库、env、模板、设备绑定和作业；不能让测试临时数据覆盖现场。物理打印、真实 NX 宿主以及生产切换仍需现场验收。

## 6. 包体精简建议：本轮仅分析，未删除

| 优先级 | 方向 | 必须验证的边界 |
| --- | --- | --- |
| P1 | 生产运行时排除 source map、类型声明、非运行元数据 | 在构建阶段精简，保留运行所需 exports/JS/许可证，重新生成清单并完整回归，不对现场包手工删文件 |
| P1 | 将重复字体收敛为一份资源 | 服务端 `server-fonts.ts`、`config.ts` 当前读 public；网页由 `app.ts` 的 dist/client 静态路由提供。必须同步调整 Vite 复制策略/字体路由并验证中文设计器、PDF、Node/PDFium 与字体许可 |
| P2 | 梳理 pdfme 服务端与浏览器依赖闭包 | `@pdfme/ui` 等在 dependencies，npm omit=dev 仍会整树复制。需区分真实服务端/shared imports，再评估服务端打包/tree shaking；不可直接整目录删 antd/react |
| P2 | 去除不必要的 WinForms 桌面框架引用 | 先验证以显式 Drawing 依赖保留 PrintDocument/GDI，受控重建 Agent、锁文件、作业与真实打印机测试。不能直接移除 Forms DLL 或盲用 .NET trimming |
| P3 | 在隔离构建环境评估 OpenCV headless 发行版及视频能力裁剪 | 不在现有 venv 同时安装相互覆盖的 cv2 发行版；验证 OCR、透视矫正、旋转、图像格式/模型及 RapidOCR 依赖解析，不手删 FFmpeg |

框架依赖式 .NET 发布、改用现场 Node 虽可能减小分发包，却是把运行依赖转移到现场，不是消除依赖；不能不告知地牺牲当前免安装部署方式。

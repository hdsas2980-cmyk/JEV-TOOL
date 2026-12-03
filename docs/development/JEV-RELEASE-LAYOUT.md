# JEV 构建与发布目录规范

日期：2026-12-03更新（保留2026-11-30历史整理示例）。适用于开发工作区的 `backend/dist`，不改变最终用户的在线安装布局。

## 版本与目录职责

- 产品版本：`v0.3.7`，用于 Git tag、发布记录和升级渠道。
- 构建身份：`release-20261203-173947`，用于冻结源码/程序、来源指纹和组件哈希。
- 二者通过 `backend/dist/RELEASES.json` 与版本化验收记录关联。目录改名不等于重新构建或重新发布。

```text
backend/dist/
  README.md
  RELEASES.json
  release-20261203-173947/             当前公开程序冻结副本（含脱敏配置库）
    jev-workspace/
  release-20261203-173947-remote/      v0.3.7 的 11 项已审计远端资产
  candidates/                        阶段候选/历史本地构建，并非全部未发布
    release-YYYYMMDD-HHMMSS/
  evidence/
    builds/release-YYYYMMDD-HHMMSS/build.log
    v0.3.5/logs/
    v0.3.5/reports/
    v0.3.5/fixtures/
    v0.3.2/fixtures/                  其他历史版本按原版本留档
  archive/legacy-packaging/           历史、重复或未发布的打包输出
  staging/                           临时打包，不代表正式版本
```

**本地候选含原始配置库/缓存/环境，不能直接上传或分享。v0.3.7公开冻结副本只保留脱敏配置库，既有历史冻结目录仍可能含私有数据。** 对外只能使用 `-remote` 中经过过滤和审计的资产。`-remote` 不是另一个候选程序，也不是另一个用户安装目录。用户入口仍为 `Jev.Launcher.exe`。

## 后续构建与发布

1. 使用 `backend/build-windows.ps1 -PreserveTaskConfiguration`，按其必填参数指定数据来源。新构建只进入 `dist/candidates/release-时间戳`；构建主阶段 transcript 自动进入 `dist/evidence/builds/<构建ID>/build.log`。临时构建仍位于 `backend/build`。
2. 回归、包审计、数据保持与健康验证通过后才可提升为正式版本。程序内容保持冻结身份；自v0.3.7起，本地私有候选与公开脱敏冻结副本必须区分，不能直接将私有候选目录提升为公共资产。旧正式程序保留明确回滚指针。不得因目录存在就自动发布。
3. 用 `scripts/New-JevPortableRelease.ps1 -Version <语义版本>` 生成已脱敏完整包，建议输出 `dist/staging/<构建ID>/<构建ID>-portable.zip`。不得把输出指向现有发布资产。
4. 用 `scripts/New-JevOnlineRelease.ps1 -PortableZip <已审计zip> -BootstrapExe <已验收在线入口> -ReleaseId <构建ID> -Version <语义版本，不含v>`。默认输出 `dist/<构建ID>-remote`；Tag 默认 `v<Version>`。输入 BUILD-IDENTITY 必须匹配，目录已存在时拒绝覆盖。
5. 新完整包固定为 `<构建ID>-portable.zip`；组件固定为 `<构建ID>-component-<组件>.zip`；清单、资产与 frozen identity 必须一致。`-OutputDirectory` 自定义也须保持 `<构建ID>-remote` 目录名，`-PackageBaseName` 不得冒用旧构建ID。
6. 更新本地 `dist/README.md`、`dist/RELEASES.json` 以及版本化验收记录，记录版本/tag、源码 commit/hash、目录、11项资产大小与 SHA-256、回滚和未验收边界。索引和本地日志不上传；脱敏验收摘要进入 Git。
7. GitHub 发布显示标题只用 `JEV X.Y.Z`，tag 保持 `vX.Y.Z`，功能/修复摘要写在正文；公共资产上传后按发布流程核对远端；历史目录整理不重新上传、不改既有 GitHub Release。已发布 v0.3.5 的历史完整包名 `release-20261128-143214-portable.zip` 保持不变，后续新发布统一随构建ID命名。

## 现有目录整理与恢复

`Organize-JevDist.ps1` 仅处理旧的混排布局，未知顶层项会拒绝。示例（已执行过的清单不得再次执行）：

```powershell
./scripts/Organize-JevDist.ps1 `
  -ReleaseId release-20261130-092521 -Version v0.3.5 `
  -RemoteDirectory ownership-final-online-v035 `
  -PlanFile <dist外部的绝对路径>/plan.json
# 人工审阅清单与占用，再使用完全相同参数增加 -Apply。
```

计划、逐项进度、完成摘要在 `backend/artifacts/dist-layout-20261130/`。每个原始文件以 SHA-256/大小核对；数据/配置不删除，release-store 对象和 payload 不移动。目录迁移后用 `scripts/repair_dist_release_references.py --plan <同一清单>` 预览版本仓来源引用修正，审阅后加 `--apply`；先备份所有原始 manifest，仅改 `source_bundle` 并重算元数据哈希，保留内容哈希，记录操作日志。异常后先读清单与进度，禁止盲重试。回滚整理时应先关闭占用进程、验证目标哈希/空闲原路径，再依清单反向移动；不得用原数据库覆盖后续新增业务数据。

历史候选或旧测试安装的 state/config 可能包含绝对路径，归档后仅作证据，不再直接运行。未改写历史配置和文件哈希；重验收须创建新的隔离安装。当前正式冻结目录保持原路径不变。

旧 `cleanup-release-workspace.ps1` 在分类布局下主动报错，避免拿过时 KeepRelease 列表误删；在旧布局也会拒绝删除含 DB/env 的树。本轮只归档，不删除，不以逻辑文件大小声称释放物理磁盘空间。

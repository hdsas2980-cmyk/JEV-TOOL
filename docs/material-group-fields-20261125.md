# 物料组可选映射缺口核查（2026-11-25）

## 当前结论

- 任务：`yp-review-20261031-material_group`。本轮读取时为 v13、已启用，来源 `dbo.WMMG`。
- 已保存映射只有 `FNumber <- WMMG.mgCode`、`FName <- WMMG.mgDesc`、`GroupFieldKey = FMaterialGroup`。
- 适配目录原本存在 `FParentId`（integer）和 `FDescription`（text），不是目标适配器不支持；当前任务未添加两条可选映射。前端仅自动补入必填字段。
- 查询目标账套现存分组：`01.01 / 板材` 的 `FID=110122`、`FPARENTID=110118`；`01 / 原材料` 的 `FID=110118`、`FPARENTID=0`。上级关联使用分组内码，不是编码或名称。该数字仅为本账套查询证据，不是任务固定值。
- 截图上级框显示的编码属于界面展示，不能代替接口要求的整数内码。

## 定向修复方案与边界

1. 添加 `FDescription <- WMMG.rem`；已只读确认来源字段存在且为 nvarchar。沿用当前引擎：可选空字符串/NULL 转为 JSON null，非空文本原样保留。
2. 添加 `FParentId` 可配置项，初始勾选“目标默认值”，表达式保留空值；执行时不发送此字段，保持原任务未指定父级的行为。用户指定父级时需取消目标默认值，提供同账套有效分组内码。
3. 不把来源 `pmgID`、`pmgDesc` 或历史 `kgCode` 直接当作目标内码。本轮未实现“来源父级 -> 父级编码 -> 查询目标 FID”的动态层级解析，不能宣称自动层级同步已完成。
4. 不变更 Save 动作链、已有三条映射、其他任务、来源数据、金蝶数据、API Key、自动登录配置或 dist 发布逻辑。不重打包，不复制本说明到发布目录。

## 修复工具

在权威工作区 `E:\jev狗头军师\Jev-workspace`：

```powershell
.\backend\.venv\Scripts\python.exe scripts/repair_material_group_mappings.py
.\backend\.venv\Scripts\python.exe scripts/repair_material_group_mappings.py --apply
```

默认只读校验；`--apply` 才保存配置。脚本先备份当前任务和全部12条任务，后按 API 版本校验保存并恢复启用状态；回读确认且比对另外11条任务未变。备份生成于 `backend/artifacts/material-group-fields-<时间>/`，不含登录 Cookie 或 API Key。写入失败不自动重试。

完成应用后，可用 `--restore <本次备份目录>` 恢复原任务；若任务已经被用户修改，则拒绝覆盖。回滚也是一次新的配置版本，不倒退版本号，不修改其他任务。恢复同样先备份当前状态。

## 验证及阻塞

- 定向回归：`test_material_group_mapping_repair.py`、`test_target_query.py`、`test_dual_token_and_audit.py`，65 passed，1项既有 Starlette/httpx 弃用提醒。
- 覆盖：只增加缺失行、幂等、不覆盖已有父级设置、父级整数提交、默认父级不发送、中文/空描述、来源字段缺失或类型错误、禁止修改其他任务。
- 运行配置**尚未应用**。准备执行前，8766已停止监听；旧包日志记录 15:55:49 正常关闭。15:58再次检查仍无法连接。本轮没有停止、重启或切换服务。
- 不启动可能与其他发布操作冲突的旧实例，不向不明确的新候选包离线写库。服务恢复后需重新读取任务版本和来源结构，再运行上述脚本。
- 浏览器映射显示、实际配置回读与真实金蝶 Save 尚未验证；不能用上述纯测试替代业务验收。

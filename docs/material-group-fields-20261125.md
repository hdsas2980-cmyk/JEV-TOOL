# 物料组可选映射缺口核查（2026-11-25）

## 当前结论

- 任务：`yp-review-20261031-material_group`。本轮读取时为 v13、已启用，来源 `dbo.WMMG`。
- 已保存映射只有 `FNumber <- WMMG.mgCode`、`FName <- WMMG.mgDesc`、`GroupFieldKey = FMaterialGroup`。
- 适配目录原本存在 `FParentId`（integer）和 `FDescription`（text），不是目标适配器不支持；当前任务未添加两条可选映射。前端仅自动补入必填字段。
- 查询目标账套现存分组：`01.01 / 板材` 的 `FID=110122`、`FPARENTID=110118`；`01 / 原材料` 的 `FID=110118`、`FPARENTID=0`。上级关联使用分组内码，不是编码或名称。该数字仅为本账套查询证据，不是任务固定值。
- 截图上级框显示的编码属于界面展示，不能代替接口要求的整数内码。

## 定向修复方案与边界

1. 添加 `FDescription <- WMMG.rem`；已只读确认来源字段存在且为 nvarchar。沿用当前引擎：可选空字符串/NULL 转为 JSON null，非空文本原样保留。
2. 用户已确认 `WMMG.kgCode` 存储当前分组的金蝶内码。修订为同表 LEFT JOIN：`WMMG.pmgID = parent_group.mgID`，其中 `parent_group` 是 `dbo.WMMG` 的父级别名；`FParentId` 使用父级行的 `parent_group.kgCode`，不能用当前行的 `WMMG.kgCode`。无父级（pmgID 为 NULL、空字符串或纯空白）时传整数 0。
3. 保留已有筛选条件，并增加可见的父级有效性条件：无父级，或者父级 kgCode 为正数且不指向自身。指定了父级但父级尚未回填 FID 时不投递，不能把未解析父级默认为顶级。该条件是普通任务配置，不是额外去重门禁；用户可在筛选步骤查看。既有明确的自定义父级映射不覆盖。
4. 不变更 Save 动作链、已有三条映射、其他任务、来源数据、金蝶数据、API Key、自动登录配置或 dist 发布逻辑。不重打包，不复制本说明到发布目录。

## 修复工具

在权威工作区 `E:\jev狗头军师\Jev-workspace`：

```powershell
.\backend\.venv\Scripts\python.exe scripts/repair_material_group_mappings.py
.\backend\.venv\Scripts\python.exe scripts/repair_material_group_mappings.py --apply
```

默认只读校验；`--apply` 才保存配置。脚本先备份当前任务和全部任务，后按 API 版本校验保存并恢复启用状态；回读确认且比对其他任务未变。备份生成于 `backend/artifacts/material-group-fields-<时间>/`，不含登录 Cookie 或 API Key。写入失败不自动重试。新增父级别名冲突、层级字段缺失/类型不兼容时要求人工核对，不覆盖已有配置。

完成应用后，可用 `--restore <本次备份目录>` 恢复原任务；若任务已经被用户修改，则拒绝覆盖。回滚也是一次新的配置版本，不倒退版本号，不修改其他任务。恢复同样先备份当前状态。

## 验证及阻塞

- 初版定向回归65项通过；按用户确认的 kgCode 语义修订后，`test_material_group_mapping_repair.py`、`test_target_query.py`、`test_dual_token_and_audit.py` 合计77 passed，1项既有 Starlette/httpx 弃用提醒。
- 覆盖：只增加缺失映射、幂等、不覆盖已有父级设置、父级而非当前行kgCode、根级0、缺少父级FID/自指不投递、LEFT JOIN路径、中文/空描述、来源字段缺失或类型错误、别名冲突、禁止修改其他任务、FID和当前行标识的外部返回契约。
- 已用旧包 v13 配置只读快照和实时来源字段结构完成离线校验与序列化回读：5条映射，2个同表实体，原有1条筛选保留并增加1条父级条件。未写快照数据库，未执行预览SQL所选的历史业务记录。
- 运行配置**尚未应用**。准备执行前，8766已停止监听；旧包日志记录 15:55:49 正常关闭。15:58再次检查仍无法连接。本轮没有停止、重启或切换服务。
- 不启动可能与其他发布操作冲突的旧实例，不向不明确的新候选包离线写库。服务恢复后需重新读取任务版本和来源结构，再运行上述脚本。
- 浏览器映射显示、实际配置回读与真实金蝶 Save 尚未验证；不能用上述纯测试替代业务验收。

## kgCode回填分工（用户确认后修订）

- 为核对字段关系，只读抽样来源8行：当前 `mgID=0101` 的 `pmgID=01`，当前 kgCode=110122，关联父级 mgID=01 的 kgCode=110118；未评判历史导入数据的业务正确性。
- 当前记录新增成功后，金蝶返回的本记录 FID 已由 JEV 对外字段 `kingdee_fid` 返回；同时返回定位字段 `record_id` 和 `kingdee_save_status`。
- NX回填动作应校验任务/当前行标识一致、`kingdee_save_status=success`、FID为有效正整数，再写入当前记录的 `WMMG.kgCode`。失败、结果不明或FID为空时不得覆盖原值。
- JEV现有接口仍返回 `nx_writeback_persisted=false`：它返回了内码，不等于NX已落库。本轮没有新增JEV直写YP库，也没有实施NX动作绑定。
- 新建层级的顺序为父级Save成功 -> NX回填父级kgCode -> 子级提交。这样子级只读父级kgCode，无须再次按父级编码向金蝶查询FID。
- `GroupPkId` 是当前分组的保存/修改身份，与 `FParentId` 不同。本轮不把当前kgCode加到GroupPkId，不改变现有新增/修改策略。

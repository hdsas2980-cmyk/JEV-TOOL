# 接口说明规范化与仓库开关补齐（2026-11-25）

## 变更范围

- 规范现有4个模块、35个唯一接口；不改后端接口路由、鉴权和业务执行行为。
- 目录仅显示名称/用途、方法/路径、鉴权、查看。外部与内部管理接口继续分组。
- 详情分请求、响应、示例、调试。请求按鉴权及Path/Query/JSON/Form分组；响应字段与HTTP状态单列。
- commands分4种互斥场景：task_id+record_id、command_id、task_id+target_number、task_id+target_id。切换替换整组示例。
- 提供HTTP与可导入Apifox的cURL；示例无真实凭据。请求体文件、multipart、Base64表单、binary图片分别说明；部分响应标明仅展示部分字段。
- 修正登录/退出响应、OCR日志1–500、复制expected_version、预览run_id、只读核查实际结构、考勤采集202等契约错误。
- 调试仅允许明确GET只读及既有OCR图片POST；严格按方法+路径允许列表，不带管理员Cookie/CSRF/API Key，禁止重定向。Query/Bearer切换清除另一种凭据。
- 保留OCR模板读取、选图片测试、图片预览和下载；管理操作和投递不在说明窗执行。

## 仓库账套元数据证据

2026-11-25对当前任务绑定的BD_STOCK执行QueryBusinessInfo，只读，无Save/Submit/Audit/Delete。

| 目标路径 | 含义 | 当前DefValue | 类型 |
|---|---|---|---|
| Model.FAllowMinusQty | 允许即时库存负库存 | False | boolean |
| Model.FIsOpenLocation | 启用仓位管理 | False | boolean |
| Model.FNotExpQty | 不参与可发量统计 | False | boolean |
| Model.FAvailableAlert | 参与预警 | True | boolean |

四项FieldType=175、ElementType=8，IsNewVisible=true、IsNewLock=false。截图历史行的不同负库存设置不作为统一默认。
两个仓库目录均补入。仅对指定仓库任务增加缺少映射，已有映射/筛选/动作/启停/业务参数原样保留。默认勾选“使用目标默认值”，报文不发送该字段，与补齐前行为一致；可取消默认并用布尔常量或任务变量配置。
仓位管理开关不等于已配置具体仓位；打开后涉及仓位资料及业务单据要求，仍需用户联调确认。

## 迁移与回滚

脚本scripts/backfill_warehouse_flags.py默认为dry-run，必须指定expected-version；apply需独立备份，并拒绝运行中候选。重新读取当前账套元数据，只补缺、不覆盖；无有效布尔默认/绑定不匹配则中止。保存使用原JSON比较防并发改写。重复执行不新增版本。
本轮开始实际仓库v12，用户配置比上一轮v11更新，不能回填旧快照。

构建沿用backend/build-windows.ps1 -SourceDatabase 当前运行包/sqlite.db -PreserveTaskConfiguration。
不激活/迁移其他任务。先8767验证，切换前正常停止并重新核对最新数据库。仓库升级前后仅允许对应kingdee_settings一行变化，其他表逐行一致，考勤库一致，quick_check=ok。如用户期间有新改动，以最新快照重做补缺，不能覆盖。
保留旧候选与升级前备份。新候选产生数据后回滚需保留最新数据，不可直接丢弃新库。
API Key不轮换，自动登录保留；发布包不含docs目录。

## 验证记录

待本轮候选及浏览器验收完成后补录。本轮不执行真实业务投递，不修改来源和金蝶数据。


# 历史：打印服务与 pdfme 集成评估（2026-11-06）

> 本文是历史评估，不是当前 JEV 架构或接口承诺。自 2026-11-17 起，打印程序独立运行和维护；JEV 不内置 pdfme、不提供 `/v1/print/*`，也不启动或代理打印进程。当前边界见 `external-print-program-boundary-20261117.md`。

## 结论

pdfme 适合作为“模板设计 + PDF 生成 + 浏览器/Node 预览”的基础库，但它不等于完整的企业打印服务。当前建议先做最小预览闭环，不连接本机打印机、不承诺打印队列和设备状态。

pdfme 官方文档将能力拆为：`@pdfme/common` 的 `Template`，`@pdfme/generator` 的 `generate`，以及 `@pdfme/ui` 的 `Designer`、`Form`、`Viewer`。模板由固定的 `basePdf` 和可变的 `schemas` 组成；非文本元素通过插件显式注册。

## 建议架构

```text
模板管理（template_id/version）
  -> 读取并校验 Template
  -> 绑定业务 data
  -> pdfme generate
  -> 生成 PDF bytes
  -> Viewer/浏览器预览
  -> （第二阶段）打印队列/监听/重试/审计
```

### 第一阶段：最小集成测试

- 建立一个 A4 空白模板和一个带文本、图片、二维码/条码的样例模板。
- 设计页：验证模板保存、加载、版本号和字段名称稳定。
- 预览：服务端或前端调用 `generate` 后以 `application/pdf` 展示。
- 数据校验：拒绝未知字段、缺少必填字段、超长文本和不支持的插件。
- 字体：重点验证中文字体嵌入、分页、动态表格和条码。
- 只读限制：最小测试不写本地打印机、不启动监听、不产生真实打印副作用。

### 第二阶段：打印服务化

只有第一阶段稳定后再引入：

- 打印机目录和健康状态；
- 作业队列、幂等键、重试和取消；
- 本地监听器/Windows 打印桥接；
- 打印结果回执、失败原因和审计日志；
- 权限、模板发布、数据脱敏和保留策略。

## 建议接口契约

### 预览

`POST /v1/print/previews`

请求：

```json
{
  "template_id": "purchase-order-v1",
  "template_version": "1.0.0",
  "data": {"order_no": "PO20261106001"},
  "options": {"locale": "zh-CN", "return": "pdf"}
}
```

响应：

```json
{
  "preview_id": "pv_...",
  "template_id": "purchase-order-v1",
  "template_version": "1.0.0",
  "content_type": "application/pdf",
  "data": "base64...",
  "expires_at": "2026-11-06T...Z"
}
```

### 打印作业（第二阶段）

`POST /v1/print/jobs`

请求至少包含 `template_id`、`data`、`printer_id`、`idempotency_key`；响应只确认 `job_id` 和排队状态，实际结果通过查询接口和日志观察。

## 合规与服务标准检查

| 项目 | 结论 |
|---|---|
| 模板版本 | 必须有版本、发布状态和回滚能力 |
| 输入校验 | 必须拒绝未知字段和缺失必填字段 |
| 预览 | 可先用 PDF bytes + Viewer，不能伪造成功 |
| 打印 | 必须异步排队，不能把 HTTP 返回当作已打印 |
| 重试 | 需要幂等键，避免重复出纸 |
| 设备状态 | 监听器报告 ready/offline/error，不由模板服务猜测 |
| 审计 | 记录模板版本、数据摘要、操作者、机器和结果 |
| 安全 | 不在日志保存完整身份证、卡号等敏感数据 |

## 当前项目状态

- 已落地：打印模块保留为规划入口；API接口说明页明确未实现的预览/模板/作业契约。
- 未落地：`@pdfme/*` 依赖、模板仓库、真实预览接口、打印监听器。
- 阻断原因：当前没有确认采用浏览器端还是服务端生成、中文字体来源、模板存储位置和真实打印机范围。
- 不应声称：没有实际依赖、模板和运行验证前，不能声称“已集成 pdfme”或“打印成功”。

## 参考资料

- pdfme GitHub README：项目定位为 TypeScript PDF 生成、React UI、模板设计和预览。
- pdfme Getting Started：Template、generate、Designer、Form、Viewer 以及插件注册方式。
- pdfme Supported Features：动态布局/分页、表格、列表、图片、条码、中文字体等能力边界。
# 历史评估状态说明（2026-11-15）

以下保留 2026-11-06 的评估语境，不再代表当前实施状态。完整打印源码已迁入 JEV；当前架构、迁移边界和逐项回归结果请以 `print-service-migration-20261115.md` 为准。

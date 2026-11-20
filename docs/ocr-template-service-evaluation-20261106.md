# OCR 模板化服务评估（2026-11-06）

## 结论

本轮先落地“接口说明、菜单命名和边界”，不在没有卡片样本、模板仓库和模型评测数据时伪造卡号识别结果。后续推荐采用“预训练/通用 OCR + 模板或自定义模型 + 规则校验 + 置信度/人工复核”的分层方式。

模板不是“训练模型”的同义词：

- **规则模板**：适合版式稳定、字段位置稳定的票据/表单；维护 ROI、锚点、字段名、正则、清洗和校验规则。
- **自定义模型**：适合同一业务对象存在多个版式、字段位置变化或半结构化文本；需要样本、标注、训练、评测和版本发布。
- **预置模板**：身份证、银行卡等可以作为预置模板，但不应把系统能力写死为固定对象。

## 推荐统一流程

```text
上传图片/PDF
  -> 文件与页数/大小校验
  -> 模板或分类器匹配
  -> OCR文字检测与识别
  -> 字段区域/实体提取
  -> 类型转换、正则清洗、跨字段校验
  -> 字段/文档置信度计算
  -> 自动通过或进入人工复核
  -> 返回结构化字段、证据位置、模型/模板版本和日志
```

## 模板边界建议

模板实体至少包含：

| 属性 | 用途 | 约束 |
|---|---|---|
| `template_id` / `version` | 稳定调用和可回滚 | 发布后不可原地改写 |
| `document_type` | 证件、卡号、发票、合同等业务类别 | 用枚举或受控目录 |
| `match_rules` | 关键字、版面、尺寸、语言、分类条件 | 限制复杂度，避免任意脚本 |
| `fields[]` | 字段名、类型、必填、敏感级别 | 字段名稳定，类型可校验 |
| `roi` / `anchor` | 固定区域或相对锚点 | 需支持页面/坐标系版本 |
| `normalize` / `validators` | 去空格、大小写、日期、校验码等 | 使用受控规则集，不执行任意代码 |
| `confidence_policy` | 自动通过、复核、拒绝阈值 | 关键字段可单独设阈值 |
| `sample_set` / `metrics` | 训练/验证样本和评测依据 | 区分训练集、测试集、真实回流 |

模板调用建议：

```json
{
  "template_id": "card-number-v1",
  "template_version": "1.0.0",
  "image": "multipart",
  "options": {"reveal_sensitive": false}
}
```

返回建议：

```json
{
  "request_id": "...",
  "template_id": "card-number-v1",
  "template_version": "1.0.0",
  "document_type": "card_number",
  "status": "completed|review_required|rejected",
  "fields": {
    "card_number": {
      "value": "...",
      "confidence": 0.98,
      "valid": true,
      "evidence": [{"page": 1, "bbox": [0, 0, 0, 0]}],
      "warnings": []
    }
  },
  "review_required": false
}
```

## 厂商能力对照与落地启示

- Azure Document Intelligence 将分类、模板模型、神经自定义模型和组合模型区分开；模板模型依赖稳定视觉版式，神经模型覆盖结构化、半结构化和非结构化文档，并提供字段/表格置信度。因此 JEV 不应只做固定坐标模板，也不能把模板替代模型。
- Google Document AI Custom Extractor 同时提供模板、传统自定义模型和基于基础模型的方式，并以文档版式变化和样本量选择训练方式；置信度可用于设置人工复核阈值。
- Amazon Textract 的 Adapter 是挂在预训练模型上的业务适配层，通过标注样本训练，并以 `AdapterId`/版本随分析请求调用。这与“统一接口 + template_id/version”方向一致。

## 本项目阶段安排

### 已落地

1. 证件识别继续保留真实接口 `POST /v1/ocr/recognitions`。
2. 菜单由“银行卡识别”改为“卡号识别”。
3. 卡号识别页面明确等待样本和后端契约，不返回虚构结果。
4. OCR API 接口说明页明确上传、响应、日志和未来模板入口。

### 被阻断/待输入

1. **卡片样本缺失**：无法确定卡号区域、凸字/平印、遮挡、有效期和校验规则。需要用户提供脱敏样本及目标字段清单。
2. **模板仓库未实现**：当前没有模板 CRUD、发布、回滚、权限和版本接口。
3. **模型评测数据未建立**：没有训练/验证/回归集，不能承诺准确率或漂移控制。
4. **敏感字段策略待确认**：卡号是否默认掩码、是否允许揭示完整值，需要业务安全确认。

## 下一步最小可行实现

1. 先建立模板元数据 CRUD，不引入训练平台。
2. 用 `template_id + version` 选择规则模板，规则仅允许受控 JSON。
3. 接入通用 OCR 原始文本/坐标输出，再做字段提取和校验。
4. 用 5-10 份脱敏样本做卡号模板 PoC；样本不足时只完成模板编辑和离线评测，不开放生产识别。
5. 以字段置信度、校验失败、版式不匹配和人工复核四类指标建立日志。

## 参考资料

- pdfme 与 OCR 不是同一层能力；打印模板和 OCR 字段模板需分开建模。
- Microsoft Learn：Document Intelligence custom models / confidence。
- Google Cloud：Document AI Custom Extractor。
- AWS：Amazon Textract Custom Queries / Adapters。

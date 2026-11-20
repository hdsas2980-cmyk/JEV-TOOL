# 共用图像增强与证件/卡片裁剪接口（2026-11-10）

## 范围和边界

- 考勤与打印服务未改动。本功能只生成规范图片，不向打印机发任务。
- 已读取 `ImgTool-delphi/recovered-delphi/ImageCore.pas` 及 README。可核验借鉴的是灰度权重、levels LUT、漂白/局部背景处理、旋转和裁剪流程；`EstimateDeskewAngle` 仍标记为推断替代实现，未宣称恢复原闭源算法。当前 JEV 以共享 OpenCV/Pillow 底座提供灰度/色阶/局部对比度能力，身份证、卡片等图片识别共用，不专属于银行卡。
- `image_preprocess.py` 是所有现有 OCR 模板共用的增强底座。清晰图片保留原图快速路径；缺失/无效字段才按需增强。识别增强与打印图像处理分开，原始样本不覆盖。
- 识别接口不上传样本、不修改模板；明确调用 `POST /v1/ocr/template-samples/test` 才会把实际样本转成不含原图的校准画像。当前实现是参数/位置画像校准，不是真实模型权重训练；`PUT /v1/ocr/templates` 人工规则修改已移除。
- 自动四角不可靠时明确失败，允许前端人工传入四角；不能把原始大背景图缩放后假称裁剪成功。

## 认证与顺序

1. `POST /v1/auth/tokens`，Header `JEV-API-KEY` 获取短期 token。
2. 后续 Query `access_token=<access_token>`（原始Token，不加 Bearer）。
3. `GET /v1/ocr/status` 读取能力。
4. `GET /v1/ocr/templates` 获取身份证/银行卡模板 ID。
5. 按需调用下面的识别或仅裁剪接口。模板维护仍需管理会话；识别token无权修改模板。

## A. 仅裁剪，不运行OCR

`POST /v1/ocr/images/normalize`

| 参数 | 必填 | 含义与范围 |
|---|---|---|
| template_id | 是 | 模板列表中的 identity/card 模板 ID；不是URL路径参数 |
| image | 是 | multipart 文件，或普通表单纯 Base64；JPEG/PNG/WebP；最大12MB、2400万像素 |
| corners | 否 | 四个 `[x,y]` 的JSON数组；每个坐标0–1，基于 EXIF 转正后的原图。省略时自动检测。不能传像素坐标、重复点、退化多边形或越界值 |
| print_mode | 否 | true/false，默认 false；true 输出轻度提亮灰度副本，false 保持彩色，不二值化人像/章印 |
| output_type | 否 | base64（默认）或 binary |

NX 保持当前纯 Base64 图片逻辑：不含 `data:image/...;base64,` 前缀；普通表单进行一次URL编码，不双重编码。图片URL、本机路径、JSON图片请求不接受。

响应 `output_type=base64`：
0
```json
{
  "template_id": "从模板列表获取的ID",
  "image": {
    "status": "normalized",
    "encoding": "base64",
    "media_type": "image/jpeg",
    "data_base64": "纯Base64图片内容",
    "width": 1011,
    "height": 638,
    "dpi": 300,
    "method": "detected_four_corners",
    "corners": [[0.1,0.1],[0.9,0.1],[0.9,0.9],[0.1,0.9]],
    "expanded_corners": [[0.08,0.08],[0.92,0.08],[0.92,0.92],[0.08,0.92]],
    "border_expansion": 0.02,
    "print_mode": false
  }
}
```

- NX 图片字段取值路径：`image.data_base64`。仍须在NX事件链实际验证该返回值绑定图片字段，不能用HTTP成功代替NX回填验收。
- `output_type=binary` 返回 `Content-Type: image/jpeg`，可作前端 Blob/文件下载。
- JPEG统一1011×638像素、300DPI，按100%尺寸打印约85.6×54mm；前端仍需关闭“适应整页”等再次缩放。统一的是输出画布，不会恢复低分辨率图片已丢失的细节。
- EXIF方向在定位前纠正；输出不携带原EXIF个人/设备信息。四角定位不负责文本朝向的180度识别，前端仍应核对展示方向。
- 四角缺失返回422，信息包含 `card_boundary_not_found`；不返回伪成功原图。
- 图像仅在请求中处理，不在业务库或日志中保存图片/卡号。返回设为 `Cache-Control: no-store`。
- 透视裁剪不再把检测四角直接映射到输出四角，而是以四角中心向外扩 2% 作为变换边界；因此证件四个真实圆角和少量拍摄背景会保留，不人工绘制圆角、不拉伸伪造边缘。

## B. 模板样本自动校准（不等同模型训练）

`POST /v1/ocr/template-samples/test` 使用管理会话和 multipart `template_id + samples[]`。每次上传实际样本后：

1. 按固定身份证/卡片模板调用原有 OCR 逻辑；
2. 统计成功/失败、文字框位置覆盖率、置信度均值/分位数和识别字段；
3. 合并为模板版本的校准画像，保留累计统计和最近批次摘要；
4. 初始 0.90 阈值保持锁定，不把 OCR 自报置信度当人工真值，不把样本文件名当标签，不保存原图；
5. `POST /v1/ocr/template-parameters/reset` 可恢复初始规则和参数。

因此“使用中不断进化”当前落地为**显式样本驱动的可回滚参数画像**，不是后台偷偷重训模型。真正改变模型权重仍需要带人工真值的训练/验证集、版本发布和回滚流程，不能由一次识别结果自动决定。

## C. 识别时顺带返回规范图片

`POST /v1/ocr/recognitions`

保留 `template_id`、`image`、`requested_side=auto/front/back`、`reveal_sensitive`，同时支持文件和NX纯Base64表单。

新增可选参数：

- `return_image=true`：把规范图片放入 `processing.normalized_image`，不改变原有 `fields.<字段>.value` 对象。
- `print_mode=true`：只影响返回图片，不影响OCR识别图/原始样本。
- `corners`：与仅裁剪接口相同。

未传 `return_image` 不返回大体积图片，不增加裁剪输出的编码/传输成本。

如调用方明确要求先裁剪再识别，先调用仅裁剪接口，再把其 `image.data_base64` 作为识别接口的 `image` 普通表单参数。识别附图模式则保留既有识别路径，规范图片是可选输出，不代表强制用该打印副本进行OCR。

若识别成功但自动裁剪未定位，保留识别结果，返回 `processing.normalized_image.status=needs_corners`，`data_base64=null` 和说明。不要将该状态当作已裁剪成功。

## 前端验证入口

OCR → API接口 → 识别或裁剪接口右侧“示例” → 选择模板和图片 → 执行图片测试。

响应中的Base64在界面中缩略显示，图片单独预览并支持下载，避免大段Base64撑坏弹窗；接口实际返回完整内容。

## 卡号验收规则

- 样本文件名中的卡号仅用于离线对比，绝不传给模型或用于回填识别结果。
- 完全匹配率 = 识别输出与人工给定真值完全相等的张数 / 有真值的张数。
- 模型置信度、格式/校验位通过与完全匹配率分别报告；三者不等价。
- 候选缺位、校验位错误或低于模板阈值保留复核提示，不用补位或枚举替换凑成校验通过。
- 候选一致时减少重试，不提高原始置信分，不把一致性当作银行卡真实性验证。
- C-12s 文件名真值可被读出，但其数值不通过Luhn校验；保留原数值并标记复核，不修改人工真值。


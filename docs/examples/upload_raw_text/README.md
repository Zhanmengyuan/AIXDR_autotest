# 上传 JSON：`raw_text` 与 `sample` 格式（待导师确认）

> 版本：草案 v0.1
> 日期：2026-11-23
> 目的：确定失败样本溯源字段，供上传、入库和详情页展示使用
> 状态：字段命名与必填规则待导师确认

---

## 一、顶层结构保持不变

上传文件仍然是一个 v3 汇总报告：

```json
{
  "category": "detect",
  "total_samples": 601,
  "valid_samples": 600,
  "dimensions": { "...": "..." },
  "failed_samples": [],
  "invalid_samples": []
}
```

本次只扩展 `failed_samples` / `invalid_samples` 里每一条样本的结构。

---

## 二、失败样本条目（推荐结构）

```json
{
  "sample_id": "01267f7a26ae9b6ef958c27b8082f2ac77419f0e2577c8f6fb52e4c2d6bd63eb",
  "sample_type": "file",
  "failure_type": "misjudged",
  "reason": "模型判定与真值不一致",
  "raw_text": "# AI 分析\n该文件被判定为正常，但真值为恶意。",
  "sample": {
    "file": "01267f7a26ae9b6ef958c27b8082f2ac77419f0e2577c8f6fb52e4c2d6bd63eb.zip",
    "path": "E:\\XDR\\恶意文件检测\\样本库\\01267f7a26ae9b6ef958c27b8082f2ac77419f0e2577c8f6fb52e4c2d6bd63eb.zip",
    "sha256": "01267f7a26ae9b6ef958c27b8082f2ac77419f0e2577c8f6fb52e4c2d6bd63eb",
    "truth": "白",
    "model_type": 1
  },
  "trace": {
    "verdict": "黑",
    "verdict_raw": "**恶意（黑）**",
    "correct": false,
    "elapsed": 40.41,
    "first_byte_ms": 857,
    "total_ms": 40022,
    "full_thinking": "推理过程……"
  }
}
```

### 字段说明

| 字段 | 必填 | 类型 | 说明 |
|---|---:|---|---|
| `sample_id` | ✅ | string | 全局唯一样本标识。文件样本建议用 SHA256；业务样本建议 `agent_id:业务ID`，避免不同团队撞 ID |
| `sample_type` |  | string | `file` / `json` / `id` / `text`，默认 `file` |
| `failure_type` |  | string | `call_failed` / `misjudged` / `format_error` / `execution_error` / `data_invalid`；建议填写 |
| `reason` |  | string | 失败原因；可选，允许与 `raw_text` 同时为空 |
| `raw_text` |  | string | AI 原始输出；可选，允许与 `reason` 同时为空；展示格式见 `trace.raw_text_format` |
| `sample` |  | object | 样本元数据，不存文件二进制；字段随样本类型变化 |
| `trace` |  | object | 本次测试的判定、耗时、思考过程、`raw_text_format` 等；不进入 `raw_text` 表 |

### 兼容别名（当前后端已支持）

| 外部字段 | 映射到 |
|---|---|
| `file` / `id` / `case_id` | `sample_id` |
| `full_text` / `raw_output` | `raw_text` |
| `error` / `message` | `reason` |
| `correct=false` | 自动推导 `reason = 模型判定与真值不一致` |
| `ok=false` | 自动推导 `reason = AI调用失败` |

### 不同类型智能体的 `sample` / `trace` 建议

`raw_text` 对所有类型都保持同一种结构：**一个 AI 原始输出字符串**。类型差异放在 `sample` 和 `trace` 里；`trace.raw_text_format` 告诉前端怎么渲染。

| 类型 | `raw_text_format` | `sample` 重点字段 | `trace` 重点字段 |
|---|---|---|---|
| 检测研判 detect | `markdown` / `json` | `file/path/sha256/truth/model_type` | `verdict/verdict_raw/correct/confidence` |
| 内容生成 generate | `markdown` | `alarm_id/event_id/asset_id/vuln_id/title/truth` | `verdict/correct/content_compliance/format_compliance/full_thinking` |
| 查询 query（text2sql） | `sql` | `question/schema/expected_sql` | `actual_sql/execution_success/result_match/error` |
| 查询 query（数字人） | `text` | `question/expected_answer` | `answer/correct` |
| 知识问答 qa（RAG） | `markdown` | `question/expected_answer/top_k` | `answer/citations/context_precision/context_recall` |

---

## 三、数据库落点（规划）

```text
failed_samples[] 条目
  ├── sample_id          → samples.sample_id
  ├── sample             → samples.content_json
  ├── raw_text           → sample_raw_texts.raw_text
  ├── reason             → result_failed_samples.reason
  └── trace              → result_failed_samples.payload_json
```

- `sample_raw_texts` 使用复合主键 `(result_id, sample_id)`，区分同一样本在不同批次/模型下的原始输出；
- 样本文件本体不存 MySQL，只存 `file/path/sha256/truth` 等元数据；
- `raw_text` 只存 AI 原始输出，允许空字符串；
- 同一条上传里，`sample` 和 `trace` 不重复存到 `raw_text`。

---

## 四、示例文件

| 文件 | 用途 |
|---|---|
| `交付样例_detect_waf_dedup.json` | 检测类完整报告；文件样本 + `raw_text` + verdict/confidence |
| `交付样例_ai_interpret_alarm.json` | 生成类完整报告；判定错误 + 调用失败 + 业务失效 |
| `交付样例_query_text2sql.json` | 查询类完整报告；问题/schema/期望 SQL + 执行错误 |
| `交付样例_qa_rag_search.json` | 知识问答类完整报告；答案 + 引用 + 检索指标 |
| `waf_dedup_with_raw_text.json` | 检测类另一份完整报告 |
| `ai_interpret_alarm_with_raw_text.json` | 生成类另一份完整报告 |
| `failed_sample_minimal.json` | 最小条目片段；其中 `sample-min-003` 演示 reason 与 raw_text 都为空 |
| `results_json_line_mapped.json` | `results.json` 单行到失败样本条目的映射示例 |
| `upload_schema.json` | JSON Schema 草案，供导师/团队评审字段与必填规则 |

> `failed_sample_minimal.json` 和 `results_json_line_mapped.json` 是片段，不能直接上传；完整报告见四个 `交付样例_*.json`。

---

## 五、待导师确认

1. `raw_text` 字段名是否固定为 `raw_text`？是否保留 `full_text` 作为兼容别名？
2. `raw_text` 是否允许空字符串？是否允许 `reason` 与 `raw_text` 同时为空（当前格式已允许）？
3. `sample` 的必填字段：
   - 文件样本：`file/path/sha256/truth` 是否足够？
   - 业务样本：`alarm_id/asset_id/vuln_id/event_id` 等字段如何统一？
4. `trace` 使用嵌套对象，还是把 `verdict/correct/elapsed` 平铺在条目顶层？
5. 是否采用 `failure_type` 区分 `call_failed / misjudged / data_invalid`？
6. `sample_id` 的全局唯一规则：文件 SHA256、`agent_id:业务ID`，还是其他？
7. 样本文件本体不存，只存元数据与 SHA256，是否满足溯源要求？
8. 同一样本多次测试的 `raw_text` 是否需要全部保留（当前设计用 `(result_id, sample_id)` 保留每次输出）。

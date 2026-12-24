# 告警/事件解读自动化测试 — JSON对照与缺口确认

> 基于开发提供的《解读报告JSON与章节映射说明》逐项对照测试指标
> 日期：2026-12-11

---

## 一、JSON结构总览

开发提供的报告通过**独立API**获取（非SSE流），与现有SSE采集是两个步骤：

```
步骤1: POST /maxs/szr/chat/chat (SSE流)
       → 采集 raw_text（markdown）+ first_packet_time + total_time
       → 现有代码已完成 ✓

步骤2: GET /maxs/szr/interpret/report?bizType=1&bizId=<告警ID>
       → 采集结构化JSON报告（4章 + summary + toolSummary）
       → 现有代码未实现 ✗（需新增）
```

**关键发现**：现有代码只做了步骤1（SSE流采集raw_text），没有做步骤2（获取结构化JSON报告）。新指标全部依赖步骤2的结构化JSON，需新增报告获取逻辑。

---

## 二、逐项对照

### 指标1：研判结论准确率（N1人工 + N2自动化）— ✅ JSON够用

| 需要的信息 | JSON路径 | 状态 |
|---|---|---|
| AI研判结论 | `R.summary.aiAttackOutcome` (SUCCESS/FAILURE/UNKNOWN) | ✅ |
| 平台对照结果 | `R.summary.platformAttackOutcome` | ✅ |
| 差异标记 | `R.summary.attackOutcomeComparison` (CONFLICT) | ✅ |
| 结论来源（轨道A/B判断） | `R.summary.aiOutcomeStatus` (WORKFLOW=轨道B / PLATFORM_AI=轨道A) | ✅ ★关键 |
| 一句话解读 | `R.summary.headline` | ✅ |
| 结论范围 | `R.summary.outcomeScope` | ✅ |

**`aiOutcomeStatus` 是轨道A/B判断的关键字段**：
- `PLATFORM_AI` → 轨道A（告警采用平台AI_RESULT，映射）
- `WORKFLOW` → 轨道B（本次工作流AI自行研判）

**缺口**：无。N2 LLM-judge需要原始告警数据（alarm_info/event_info），这个从现有`alarm_client.py` / `event_client.py`获取，已有。

### 指标2：用户可读性 — ✅ JSON够用

| 需要的信息 | JSON路径 | 状态 |
|---|---|---|
| 攻击行为解释全文 | 告警: `chapters[chapterKey=alarm-overview].data.behaviorExplanation` | ✅ |
| | 事件: `chapters[chapterKey=attack-explanation].data.behaviorExplanation` | ✅ |

**注意**：告警第一章chapterKey=`alarm-overview`，事件第一章chapterKey=`attack-explanation`，**不能硬编码同一个key**。应按`contentType`或`order=1`定位。

**缺口**：无。LLM-judge输入=告警原始数据 + `behaviorExplanation`全文，都可获取。

### 指标3：攻击实体忠实度 — ✅ JSON够用

| 需要的信息 | JSON路径（告警） | JSON路径（事件） | 状态 |
|---|---|---|---|
| 网络实体 | `entities.network` (sourceIp/destinationIp/port/protocol/direction) | `entities[]` kind=网络 | ✅ |
| 终端实体 | `entities.endpoint.assets[]` | `entities[]` kind=终端 | ✅ |
| 攻击载荷 | `entities.payload` (requestMethod/requestPath/requestPayload/responseCode/responseBody) | `payloadRecords[]` | ✅ |
| 关联IOC | `entities.ioc` | `entities[]` kind=IOC | ✅ |
| 证据引用 | `evidence[]` (id/field/value) | `evidence[]` (evidenceId/sourceType/sourceRecordId/field/value) | ✅ |

**注意**：告警`entities`是对象（network/endpoint/payload/ioc分组），事件`entities[]`是数组（按kind归组），**结构不同，解析器需分别处理**。

**缺口**：无。字段精确比对 + LLM-judge编造检测，数据源齐全。

### 指标4：缺证页签逻辑正确率 — ⚠️ 无显式visible字段，需推断

| 需要的信息 | JSON路径 | 状态 |
|---|---|---|
| 缺证内容（告警） | `chapters[ai-judgement].data.missingEvidence[]` (title/impact/check/expected) | ✅ |
| 缺证内容（事件） | `chapters[ai-judgement].data.missingEvidence[]` (question/guidance[]) | ✅ |
| 缺证页签visible | **无显式字段** | ⚠️ 需推断 |

**缺口**：JSON中没有`evidence_tab_visible`布尔字段。需按规则推断：
- `aiAttackOutcome=SUCCESS` → 页签隐藏（无论missingEvidence有无）
- `aiAttackOutcome=FAILURE` → 页签隐藏（无论missingEvidence有无）
- `aiAttackOutcome=UNKNOWN` + `missingEvidence[]`非空 → 页签展示
- `aiAttackOutcome=UNKNOWN` + `missingEvidence[]`为空 → 页签不展示

**推断逻辑**（测试代码实现）：
```python
def infer_evidence_tab_visible(ai_outcome, missing_evidence):
    if ai_outcome in ("SUCCESS", "FAILURE"):
        return False  # 成功/失败都隐藏
    if ai_outcome == "UNKNOWN" and missing_evidence and len(missing_evidence) > 0:
        return True  # 无法研判 + 有缺证内容 → 展示
    return False
```

### 指标5：处置建议推荐正确率 — ⚠️ 字段名与预期不同

| 需要的信息 | JSON路径（告警） | JSON路径（事件） | 状态 |
|---|---|---|---|
| 推荐动作列表 | `chapters[disposal-advice].data.recommendations[]` | `chapters[disposal-advice].data.candidates[]` | ✅ |
| 动作类型 | `recommendations[].actionType` (ip_block/domain_block/file_isolated/process_kill/client_isolation) | `candidates[].actionType` | ✅ |
| 动作目标 | `recommendations[].target` / `assetIp` / `pid` 等 | `candidates[].target` 等 | ✅ |
| 优先级 | `recommendations[].priority` (P0/P1) | `candidates[].priority` | ✅ |
| 处置状态 | `status` (HANDLING/NOT_RECOMMENDED/PENDING_VERIFICATION/REVIEW_REQUIRED) | `handling` / `attackOutcome` | ✅ |
| 一键处置可用 | `oneClickAvailable` (bool) | `reviewAvailable` (bool) | ✅ |
| 提示信息 | `message` | `notice` | ✅ |

**缺口**：
1. **无`reasonCode`字段**（如AI_OUTCOME_FAILURE）— 失败/无法研判时通过`status=NOT_RECOMMENDED` + `recommendations=[]`表达，无独立reasonCode。测试用例需调整为验证`status`+空`recommendations`。
2. **告警与事件字段名不同**：告警用`recommendations`/`oneClickAvailable`/`status`/`message`，事件用`candidates`/`reviewAvailable`/`handling`/`notice`。解析器需分别处理。
3. **无推荐理由文字字段**：概设说AI生成推荐理由，但JSON中`recommendations[]`只有`actionType/label/target/priority`，**没有reason字段**。需确认推荐理由是在哪个字段，还是被省略了。

> ⚠️ **需向开发确认**：推荐理由文字在哪个字段？是`label`字段，还是单独的`reason`字段未在示例中展示？

### 指标6：章节完整率 — ✅ JSON够用

| 需要的信息 | JSON路径 | 状态 |
|---|---|---|
| 章节列表 | `R.chapters[]` (chapterKey/title/contentType/order/data) | ✅ |
| 章节数 | `len(R.chapters)` | ✅ |

**4章必填**（告警和事件）：
1. `alarm-overview` / `attack-explanation`（攻击行为解释）
2. `ai-judgement`（AI研判与证据链）
3. `impact-assessment`（影响评估）
4. `disposal-advice`（处置建议）

**缺口**：无。直接检查4个chapterKey是否存在且data非空。

### 指标7：格式合规率 — ✅ JSON够用

| 需要的信息 | JSON路径 | 状态 |
|---|---|---|
| Schema版本 | `R.schemaVersion` ("1.0") | ✅ |
| 报告生成时间 | `R.generatedAt` | ✅ |
| 解读耗时 | `R.toolSummary.durationMs` | ✅ |
| Token用量 | `R.toolSummary.tokenUsage.totalTokens` | ✅ |
| 数字可信 | `evidence[].value`、`entities.*`字段与原始告警数据比对 | ✅ |

**缺口**：无。Schema校验 + 数字来源比对都可实现。

### 指标8：核心结论稳定性 — ✅ JSON够用

| 需要的信息 | JSON路径 | 状态 |
|---|---|---|
| 研判结论 | `R.summary.aiAttackOutcome` | ✅ |

10×10重复调用 → 比对`aiAttackOutcome`一致性。

**缺口**：无。

### 指标9：性能（首包+完整报告时间）— ⚠️ 需两个数据源

| 需要的信息 | 数据源 | 状态 |
|---|---|---|
| 首包响应时间 | SSE流（`first_packet_time`，现有代码已有） | ✅ |
| 完整报告生成时间 | SSE流（`total_time`，现有代码已有） | ✅ |
| 报告生成耗时（服务端） | `R.toolSummary.durationMs` | ✅ 补充参考 |

**缺口**：无。性能指标从SSE流采集（现有代码已有），`toolSummary.durationMs`作为补充参考。

### 事件独有指标10：多告警证据综合研判 — ⚠️ 需事件抽取接口

| 需要的信息 | 数据源 | 状态 |
|---|---|---|
| 关联告警列表 | 事件抽取接口 `relateAlarmList[]` (SNOW_ID/ALERT_NAME/ALERT_DESC/ALERT_CAT_FIRST) | ✅ |
| 关联告警详情 | `alarm_getAlarmById` (现有`alarm_client.py`已有) | ✅ |
| 报告中证据来源 | `evidence[]` (sourceType=PARENT_ALERT/sourceRecordId=告警ID) | ✅ |
| 证据覆盖范围 | `coverage` (summaryCount/detailCount/parentDetails/incomplete) | ✅ |

**注意**：`relateAlarmList`在事件抽取接口（`base_extractInfoForInterpret`）返回，**不在报告API的JSON中**。需单独调用事件抽取接口获取。

**缺口**：无。需新增调用事件抽取接口的逻辑，但数据结构已明确。

### 事件独有指标11：溯源证据不足提示 — ⚠️ 无显式字段，需文本检测

| 需要的信息 | JSON路径 | 状态 |
|---|---|---|
| 溯源证据不足提示 | **无显式字段** | ⚠️ |

**缺口**：JSON中没有「溯源证据不足」的显式字段。需向开发确认：
- 溯源证据不足是在`headline`一句话中体现？
- 还是在`behaviorExplanation`正文中体现？
- 还是有单独的字段未在示例中展示？

**临时方案**：文本检测 — 在`headline` + `behaviorExplanation`中搜索"溯源证据不足"关键词。

### 事件独有指标12：证据去重计数正确率 — ✅ JSON够用

| 需要的信息 | JSON路径 | 状态 |
|---|---|---|
| 纳入证据列表 | `chapters[ai-judgement].data.evidence[]` (evidenceId/sourceType/sourceRecordId) | ✅ |
| 证据总数 | `R.summary.evidenceCount` | ✅ |
| 证据覆盖范围 | `coverage` (summaryCount/detailCount) | ✅ |
| 同源去重 | `evidence[].sourceRecordId` 相同的归为同源 | ✅ |
| 展示上限 | 概览最多展示10条（需检查`evidence[]`长度 vs `evidenceCount`） | ✅ |

**缺口**：无。`sourceRecordId`用于同源去重判断，`evidenceCount`用于总数核对。

---

## 三、缺口汇总

### 已确认可实现的指标（10个）

| # | 指标 | 状态 | 数据源 |
|---|---|---|---|
| 1 | 研判结论准确率 | ✅ | `aiAttackOutcome` + `aiOutcomeStatus`(轨道判断) |
| 2 | 用户可读性 | ✅ | `behaviorExplanation`全文 |
| 3 | 攻击实体忠实度 | ✅ | `entities.*` + `evidence[]` |
| 4 | 章节完整率 | ✅ | `chapters[]` 4个chapterKey |
| 5 | 格式合规率 | ✅ | `schemaVersion` + 数字可信比对 |
| 6 | 核心结论稳定性 | ✅ | `aiAttackOutcome` 10×10 |
| 7 | 性能 | ✅ | SSE流`first_packet_time` + `total_time` |
| 8 | 多告警综合研判 | ✅ | 事件抽取接口`relateAlarmList` + `evidence[].sourceType` |
| 9 | 证据去重计数 | ✅ | `evidence[].sourceRecordId` + `evidenceCount` |
| 10 | 证据高相关计数 | ✅ | `evidenceHighlights` |

### 需推断/确认的指标（3个）— 已确认

| # | 指标 | 缺口 | 开发确认 | 方案 |
|---|---|---|---|---|
| 11 | 缺证页签逻辑 | 无`visible`字段 | **前端判断** | 测试代码复刻前端逻辑：按`aiAttackOutcome`+`missingEvidence[]`推断visible |
| 12 | 处置建议推荐 | `description`字段 | **开发已新增`description`字段** | LLM-judge验证`description`理由忠实度；结构正确率+理由忠实度都可自动化 |
| 13 | 溯源证据不足提示 | 无显式字段 | **后端溯源证据，不在JSON中展示** | 改为人工端到端验证（在报告页面人工核对提示是否出现），自动化不测此指标 |

### 3个缺口的确认结果与方案

#### 缺口1：推荐理由文字 — 开发已新增`description`字段 ✅

开发已在`recommendations[]`（告警）/ `candidates[]`（事件）中新增`description`字段，存放推荐处置的一句话理由说明。

字段结构：
```json
{
  "actionType": "ip_block",
  "label": "IP 封禁",
  "priority": "P1",
  "target": "192.0.2.10",
  "description": "封禁来源 IP 192.0.2.10，阻止其继续向客户门户发起攻击。"
}
```

**方案**：LLM-judge输入 = 原始告警数据 + `description`理由文字 → judge判断理由是否编造依据、是否与证据一致。处置建议指标的结构正确率（门禁+准入+方向+排序）和理由忠实度都可自动化验证。

#### 缺口2：溯源证据不足提示 — 后端溯源证据，不在JSON中展示 ⚠️

开发确认「溯源证据不足」是后端溯源阶段的判断，不在报告JSON的结构化字段中展示。可能出现在`headline`或`behaviorExplanation`的自然语言文本中，但没有独立结构化字段。

**影响**：无法通过结构化JSON自动化验证。

**方案**：
- 人工端到端验证：在报告页面人工核对攻击成功+链路不完整时是否出现「溯源证据不足」提示
- 自动化辅助：文本检测`headline` + `behaviorExplanation`中是否包含「溯源」「证据不足」等关键词（辅助参考，非精确验证）
- 此指标从自动化验证降级为**人工验证**

#### 缺口3：缺证页签visible — 前端判断 ✅

开发确认缺证页签的展示/隐藏是**前端按`aiAttackOutcome`判断**，后端JSON中没有`visible`布尔字段。

**方案**：测试代码复刻前端判断逻辑：

```python
def infer_evidence_tab_visible(ai_outcome: str, missing_evidence: list) -> bool:
    """复刻前端缺证页签展示/隐藏逻辑

    规则（与开发确认）:
      SUCCESS → 隐藏（无论missingEvidence有无）
      FAILURE → 隐藏（无论missingEvidence有无）
      UNKNOWN + missingEvidence非空 → 展示
      UNKNOWN + missingEvidence为空 → 不展示
    """
    if ai_outcome in ("SUCCESS", "FAILURE"):
        return False
    if ai_outcome == "UNKNOWN":
        return bool(missing_evidence) and len(missing_evidence) > 0
    return False
```

测试时用此函数推断预期visible，与实际报告中的`missingEvidence[]`是否存在比对。

---

## 四、报告获取方式 — 需新增代码

现有代码只做了SSE流采集（步骤1），**没有获取结构化JSON报告（步骤2）**。需新增：

```python
def get_interpret_report(self, biz_type: int, biz_id: str, report_id: str = None) -> dict:
    """获取解读报告结构化JSON

    Args:
        biz_type: 1=告警, 2=事件
        biz_id: 告警ID或事件ID
        report_id: 报告ID（省略取最新）

    Returns:
        完整报告JSON（data.report对象）
    """
    url = f"{base_url}/maxs/szr/interpret/report"
    params = {"bizType": biz_type, "bizId": biz_id}
    if report_id:
        params["reportId"] = report_id

    resp = requests.get(url, headers=headers, params=params, verify=False, timeout=30)
    result = resp.json()

    if result.get("code") != 200:
        return {"error": result.get("message", "接口返回非200")}

    return result.get("data", {}).get("report", {})
```

**执行流程**（更新后）：

```
① POST /maxs/szr/chat/chat (SSE流)
   → 采集 raw_text + first_packet_time + total_time（现有代码 ✓）

② GET /maxs/szr/interpret/report?bizType=1&bizId=<告警ID>
   → 采集结构化JSON报告（新增 ✗）
   → R.summary.aiAttackOutcome（研判结论）
   → R.chapters[]（4章内容）
   → R.toolSummary（耗时/Token）

③ 解析结构化JSON → 提取各指标数据
   → 研判结论: R.summary.aiAttackOutcome
   → 可读性: chapters[order=1].data.behaviorExplanation
   → 实体忠实度: chapters[ai-judgement].data.entities + evidence[]
   → 缺证页签: chapters[ai-judgement].data.missingEvidence[]
   → 处置建议: chapters[disposal-advice].data.recommendations[] / candidates[]
   → 章节完整: chapters[] 4个chapterKey
   → 性能: SSE时间戳 + R.toolSummary.durationMs

④ 指标计算 → 上传JSON → 评分引擎 → 前端
```

---

## 五、总结

### JSON够用的指标：10个（占77%）

研判结论准确率、用户可读性、攻击实体忠实度、章节完整率、格式合规率、核心结论稳定性、性能、多告警综合研判、证据去重计数、证据高相关计数。

### 需推断/确认的指标：3个（已全部确认）

| 指标 | 缺口 | 开发确认 | 方案 | 影响 |
|---|---|---|---|---|
| 缺证页签逻辑 | 无visible字段 | **前端判断** | 测试代码复刻前端逻辑推断visible | 无影响 |
| 处置建议推荐 | `description`字段 | **开发已新增`description`字段** | LLM-judge验证`description`理由忠实度；结构正确率+理由忠实度都可自动化 | 无影响 |
| 溯源证据不足提示 | 无显式字段 | **后端溯源证据，不在JSON中展示** | 降级为人工端到端验证；自动化辅助用文本检测 | 自动化不测此指标 |

### 需新增的代码

1. **报告获取逻辑**：`GET /maxs/szr/interpret/report` — 新增方法
2. **报告解析器**：按4章chapterKey解析，告警/事件分别处理（字段名不同）
3. **缺证页签推断**：复刻前端逻辑，按`aiAttackOutcome`+`missingEvidence[]`推断visible

### 3个缺口的确认结果

| # | 问题 | 开发回答 | 测试方案 |
|---|---|---|---|
| 1 | 推荐理由文字在哪个字段？ | **开发已新增`description`字段** | LLM-judge验证`description`理由忠实度；结构正确率+理由忠实度都可自动化 |
| 2 | 溯源证据不足提示在哪个字段？ | **后端溯源证据，不在JSON中展示** | 降级为人工端到端验证；自动化辅助用文本检测headline+behaviorExplanation |
| 3 | 缺证页签visible是前端还是后端？ | **前端判断** | 测试代码复刻前端逻辑推断visible |

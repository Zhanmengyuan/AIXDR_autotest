# 解读报告 JSON 与章节映射说明

更新日期：2026-12-19。用于告警、事件解读接口的自动化测试，对照当前后端返回结构与前端渲染实现。

## 1. 日志在哪里，如何提取

获取解读报告的接口：

```text
GET /maxs/szr/interpret/report?bizType=1&bizId=<告警ID>&reportId=<报告ID>
GET /maxs/szr/interpret/report?bizType=2&bizId=<事件ID>&reportId=<报告ID>
```

`reportId` 可省略，省略时读取当前对象的最新报告。`bizType=1` 是告警，`bizType=2` 是事件。以上路径为服务内部路径，实际请求前缀沿用测试环境的网关配置。

固定 INFO 日志标识与格式：

```text
INTERPRET_REPORT_RESPONSE bizType=1, bizId=..., taskId=..., reportId=..., json={日志中的响应副本}
```

取该日志行 `json=` 后的全部文本，用 JSON 解析器解析一次，即为日志中的响应副本。JSON 字符串中的换行按转义格式记录。告警请求体除空 JSON 对象或数组外，在日志副本中可能显示为「[正文省略]」，接口返回值保持原文。

打印时机在实时处置候选核验、Token 用量补齐及对外字段处理完成之后，记录的是本次接口返回对象的日志副本，包含外层响应包装。不是数据库原始报告，也不是模型最初的输出。

- 必须实际调用报告接口才产生日志。仅在后台完成任务、未读取报告，不会触发这一条日志。
- 每次读取报告均记录。自动化测试按 `bizType + bizId + reportId` 关联，必要时再用日志时间、`taskId` 区分同一报告的多次请求。
- 实时处置状态、设备能力及用量可能更新，同一报告的不同读取时刻不保证响应逐字相同。
- 报告接口返回业务错误时也记录响应，但 `data` 可能为空，没有完整报告。应先判断 `code`。
- 序列化失败会记录 `INTERPRET_REPORT_RESPONSE_SERIALIZE_FAILED`，该辅助日志不改变原接口的业务返回。

## 2. 外层与报告公共字段

| JSON 路径 | 含义 / 页面位置 | 测试说明 |
| --- | --- | --- |
| `code` | 接口业务返回码 | 成功为 `200`；业务错误先按返回码和 `message` 判断 |
| `message` | 接口提示信息 | 成功时通常为空字符串 |
| `state` | 统一响应的兼容成功标识 | 由返回码计算，不是攻击结果 |
| `data.reportId` | 当前报告 ID | 字符串，位于报告正文外层 |
| `data.report` | 完整报告对象 | 后文简写为 `R` |
| `R.bizType` | 解读类型 | `1` 告警，`2` 事件 |
| `R.bizId` | 告警或事件 ID | 字符串，不要转成 JavaScript Number |
| `R.taskId` | 生成报告的任务 ID | 字符串，不是报告 ID |
| `R.schemaVersion` | 报告契约版本 | 当前为 `1.0` |
| `R.generatedAt` | 报告生成时间 | 带时区的 ISO 时间；前端按浏览器本地时区显示 |
| `R.summary` | 顶部总览卡片 | 一句话解读、AI 结论、结论范围等 |
| `R.chapters` | 正文四章 | 按 `order` 排序，按 `contentType` 选择渲染组件 |
| `R.recommendedQuestions[]` | 已保存的推荐追问，可选字符串数组 | 未生成时可缺失，生成后可随报告返回 |
| `R.toolSummary.durationMs` | 顶部“解读耗时” | 毫秒；前端除以 1000 后按秒显示 |
| `R.toolSummary.tokenUsage.totalTokens` | 顶部“Token” | 有统计值才返回；缺失时显示占位符，不等同于 0 |

`interpretConsistency` 为内部稳定性元数据，报告接口会移除。事件内部的 `eventDisposalTargets` 也会在接口核验处置候选时取走；自动化测试不应要求它们出现在公开响应中。

## 3. 顶部总览不是第一章正文

| 路径 | 对应内容 |
| --- | --- |
| `R.summary.aiAttackOutcome` | 左侧 AI 研判结论及研判图标 |
| `R.summary.headline` | 右侧“AI 一句话解读”正文 |
| `R.summary.outcomeScope` | 本次结论适用的对象、尝试或阶段范围 |
| `R.summary.aiOutcomeStatus` | 结论来源；`WORKFLOW` 为本次工作流，`PLATFORM_AI` 为告警采用平台 AI 结果 |
| `R.summary.alertName` / `eventName` | 告警名称 / 事件名称 |
| `R.summary.detectionEngine` | 检测引擎，有值时用于顶部信息 |
| `R.summary.judgementCategory` | 事件选用的专项类型或“通用研判” |

`SUCCESS`、`FAILURE`、`UNKNOWN` 分别显示为攻击成功、攻击失败、无法研判。这些是结构化字段的合法值，不应据此判定正文出现了内部枚举；针对自然语言正文的断言应检查 `headline`、`behaviorExplanation` 等具体文本字段。

报告大标题下不单独展示资产名称。公开报告仅展示最终 AI 研判结论，顶部和正文不展示平台结论差异。告警存在有效 AI_RESULT 时采用该结果，LLM_JUDGE_DESC 作为解释参考，实际证据用于支撑结论。事件由事件工作流独立研判，事件 RESULT 及关联告警结论仅作为参考。关联告警结论优先级为 AI 解读结论、AI_RESULT、RESULT。事件自身或已核验的关联告警行为记录明确记载实际操作结果时，可纳入结果证据。需核对行为目标、对象、时间、原文引用及反证。结论限于已确认的操作阶段。

## 4. 四章对应关系

每章公共结构：`chapterKey` 为标识，`title` 为标题，`contentType` 为渲染类型，`order` 为章节顺序，`data` 为章节内容。下面的 `C.data` 指找到对应章节后的内容对象。

| 页面章节 | 告警 chapterKey / contentType | 事件 chapterKey / contentType | 核心字段 |
| --- | --- | --- | --- |
| 第 1 章 攻击行为解释 | `alarm-overview` / `alarm.overview` | `attack-explanation` / `event.attack-explanation` | `C.data.behaviorExplanation`、`behaviorStructure` |
| 第 2 章 AI 研判与证据链 | `ai-judgement` / `alarm.ai-judgement` | `ai-judgement` / `event.ai-judgement` | 按最终结论展示攻击实体或缺乏证据，无法研判且有实际行为数据时增加原始数据页签 |
| 第 3 章 影响评估 | `impact-assessment` / `alarm.impact-assessment` | `impact-assessment` / `event.impact-assessment` | 告警 `risks`；事件 `potentialConsequences` |
| 第 4 章 处置建议 | `disposal-advice` / `alarm.disposal-advice` | `disposal-advice` / `event.disposal-advice` | 告警 `recommendations`；事件 `candidates` |

第一章的告警标识目前仍为 `alarm-overview`，不是 `attack-explanation`。测试不要用一个硬编码标识同时寻找两种报告的第一章，也不要只按数组下标定位章节。

### 第 1 章：攻击行为解释

- `behaviorExplanation` 是“详细解释”正文，由三个小标题和相应正文组合，可含空行。
- `sections.explanation`、`sections.method`、`sections.basis` 分别对应攻击解释、攻击影响、研判依据，前端优先读取结构化分段。攻击解释说明观察到的行为、对象、术语及触发原因。攻击影响只说明当前攻击目标达成后的具体风险，写清取得的权限、能力或数据可能如何被使用，以及会影响哪些资产、文件、数据或服务。尚未证实的后续行为使用条件语气，无论最终研判结论为何均适用。研判依据用一至两句话总结同次日志、响应或审计中的具体成功或失败结果，说明为什么目标达成或未达成。无法研判时说明已确认阶段及缺少的关键结果证据。
- `behaviorStructure.nodes[]` 对应来源、目的、进程、文件等结构化节点，常见字段为 `id/title/detail`。
- `behaviorStructure.links[]` 对应节点关系和通信说明，字段为 `from/to/label`。
- 告警与事件使用 source（来源 IP）和 destination（目的 IP）及同一记录的关系连线。协议已知时显示相应通信类型；事件缺少协议时可显示记录方向。结构化关系缺失时不代表正文缺失。前端根据已有节点和关系决定具体展示形式，没有需要用户选择的“展示方式”字段。

### 第 2 章：AI 研判与证据链

告警的 `C.data.entities` 是对象：

| 路径 | 页面分组 | 常见内容 |
| --- | --- | --- |
| `entities.network` | 网络实体 | 来源/目的 IP 与端口、协议、方向、请求域名 |
| `entities.endpoint` | 终端实体 | 资产、进程、文件及可用的关联信息 |
| `entities.payload` | 攻击载荷实体 | 请求方法/路径、响应、实际载荷、终端行为等 |
| `entities.ioc`、`entities.indicators[]`（如有） | 关联 IOC | 指标、类型及已取得的情报信息 |
| `maliciousProcesses[]`（如有） | 有明确依据的恶意进程 | 与进程实体及结果证据关联 |
| `evidence[]` | 研判引用证据 | 常见字段为 `id/field/value` |
| `outcomeEvidenceRef`（如有） | 支撑结果的主证据引用 | 不能当作一个额外实体计数 |

事件当前存在一层前端适配，原始 JSON 与告警不完全同形：

| 路径 | 含义 |
| --- | --- |
| `C.data.entities[]` | 事件实体数组，字段 `kind/value/recordId`；`recordId` 用于按同一原始记录归组 |
| `C.data.payloadRecords[]`（如有） | 事件及已核验父告警的载荷记录，展示为攻击载荷实体表格 |
| `C.data.payloadRecords[].rawBehavior.network` / `rawBehavior.endpoint`（如有） | 同一记录的网络或终端行为字段，供无法研判时原始数据页签使用 |
| `C.data.finding` | 事件研判依据摘要，接口保留字段，第二章页面隐藏该摘要 |
| `C.data.coverage` | 已纳入证据的范围说明，不是模型置信度分数 |

事件实体中的“源地址”“目的地址”“关联资产”“关联 IOC”等按 `kind` 归组。事件顶部已取消关联资产、证据总数和攻击实体数量卡片；第二章按最终结论展示攻击实体或缺乏证据，无法研判且有实际行为数据时增加原始数据页签，标题下方省略重复的研判摘要，事件证据清单入口已删除。事件内部证据用于研判，公开接口移除 evidenceCount、evidenceHighlights、第二章 evidence 和 outcomeEvidenceRef。

第 2 章按 summary.aiAttackOutcome 展示。UNKNOWN（无法研判）默认展示缺乏证据四列表格，隐藏攻击实体；存在有效的网络或终端行为数据时增加「原始数据」页签，可切换查看。没有有效行为数据时隐藏原始数据页签。SUCCESS（攻击成功）或 FAILURE（攻击失败）仅展示攻击实体，隐藏缺乏证据及原始数据页签。告警与事件使用同一规则。导出报告包含实际存在的相应内容。

原始数据直接使用报告已有的实际采集数据。告警使用 entities.network、entities.endpoint、entities.payload，事件使用 payloadRecords 中的载荷及 rawBehavior。网侧展示网络行为及已采集的请求、响应、载荷，端侧展示进程、文件、命令等终端行为。仅有资产标识或占位信息时不显示该页签。

| 字段 | 页面列 / 含义 |
| --- | --- |
| `missingEvidence[].title` | 缺失证据 |
| `missingEvidence[].impact` | 影响哪个判断 |
| `missingEvidence[].check` | 去哪里查、怎么查，包含查询位置、时间范围及筛选条件 |
| `missingEvidence[].logExpression` | 可选，推荐平台日志检索时提供的中文字段高级搜索表达式 |
| `missingEvidence[].focus` | 怎么看、重点关注什么，包括实际日志详情字段、达成与未达成的判断条件及仍无法确认的情况 |

无法研判时按独立证据缺口生成一条或多条指引。后端根据实际场景选择日志来源；平台日志检索使用已确认的表达式和字段，时间条件按 XDR 日志生成时间筛选，再用原始设备日志生成时间匹配真实操作。已有请求或响应作为关联线索。缺少执行结果时可以直接推荐目标应用或主机日志。字段为空、缺省值 -999、未命中记录或仅有情报检测不能直接证明攻击失败。仅 UNKNOWN 生成缺乏证据项。SUCCESS 和 FAILURE 的缺乏证据数组可能为空或缺省，前端依据最终结论选择展示内容。

内部模型输出 evidenceReview 为数组，每个对象按 gapId 对应 evidenceLookupPlan 的一行；后端校验后组装公开报告，gapId、evidenceLookupPlan、evidenceReview 不属于公开报告字段。

### 第 3 章：影响评估

| 报告 | 原始 JSON 字段 |
| --- | --- |
| 告警 | `C.data.risks[].dimension/level/risk` |
| 事件 | `C.data.potentialConsequences[].dimension/level/description` |

告警与事件的第三章均只展示数据、业务、系统和扩散风险四张卡片。已观察到的实际后果归入对应维度，以 OBSERVED 标记。新版事件报告已移除独立后果字段 observedConsequences。告警 `dimension` 使用 `data/business/system/spread`；事件当前使用“数据层面/业务层面/系统层面/扩散风险”，前端转换后复用告警组件。

`level` 的含义：`OBSERVED` 已由证据确认发生；`CONDITIONAL` 取决于明确条件的风险；`NONE` 有核验支持未发现该项影响；`UNKNOWN` 证据不足。四维各自按证据判断。已有明确条件下的具体潜在风险使用 CONDITIONAL，即使缺少实际损害记录也适用。内部模型按 impact.data 等对象生成 level、description 和可选证据引用，后端可复用已核验引文、恢复有效描述或按结果证据兜底。公开报告仍使用表中的 risks / potentialConsequences。

### 第 4 章：处置建议

| 报告 | 主要字段 |
| --- | --- |
| 告警 | `recommendations[]`、`oneClickAvailable`、`status`、`message` |
| 事件 | `candidates[]`、`reviewAvailable`、`handling`、`attackOutcome`、`notice` |

推荐行常见 `actionType/label/target/priority/description`，按动作和报告类型还可能有 `assetIp/pid/channel/parentId/assetId` 等。事件保留部分用于定位联动对象的字段，不能要求每种动作字段完全一致。

告警 `recommendations[].description` 与事件 `candidates[].description` 均为每个处置目标的自然语言操作描述，说明对哪个目标执行什么动作及预期作用。前端卡片展示该描述，不再展示“推荐依据”，接口也不新增依据字段。描述由已核验动作、目标、终端 IP、PID 和攻击方向生成，不代表已执行成功。

动作类型包括 `ip_block`（IP 封禁）、`domain_block`（域名封禁）、`file_isolated`（文件隔离）、`client_isolation`（终端隔离）及 `process_kill`（进程终止与阻断）；并非每种报告都会推荐所有类型。

告警处置状态可为 `HANDLING`、`NOT_RECOMMENDED`、`PENDING_VERIFICATION`、`REVIEW_REQUIRED`。事件由前端将 `candidates` 适配成建议卡。推荐必须同时满足本次攻击成功、对象未处置中及存在匹配可执行候选。事件读取报告时先调用 `POST /maxs/rv/alarmHandle/oneButtonParam4Event` 查询完整事件的一键处置候选，再依据已确认的事件自身或关联告警证据筛选相符的处置目标，核验候选来源归属、白名单、处置状态及联动设备能力。`parentId` 对应实际候选的关联告警来源，由候选归属核验确定。最多推荐三项。候选为空是合法结果，事件的一键处置接口本身没有可用方案或无匹配证据时，报告显示暂无匹配方案。候选查询失败时提示暂未核验。

## 5. 可解析的告警结构示例

以下三个示例均为**按当前接口契约编写的模拟完整响应**，不是从真实环境导出的报告。ID、地址、时间、用量及业务内容均为示例值。每个 JSON 代码块都可以独立解析，包含外层响应、总览、四章正文和用量信息；不使用省略号或注释代替字段。

为便于对比，三个示例使用同类 SQL 注入告警，仅改变同次请求的结果证据。成功示例明确假设已核对响应中的账户资料与这次注入请求的对应关系；失败示例有明确拦截说明，不能把所有 HTTP 200 判为成功或所有 HTTP 403 判为失败。

- 三种结果分别看 `data.report.summary.aiAttackOutcome`，不要把接口成功码 `code=200` 当成攻击成功。
- `SUCCESS/FAILURE/UNKNOWN` 允许出现在结构化枚举字段中，面向用户的解释正文使用中文。
- 攻击成功示例同时假定告警不在处置中、已匹配有效的 IP 封禁候选，因此有推荐；其他两个示例不生成推荐。成功但不满足候选或状态条件时，也可以合法返回空推荐。
- 无法研判示例演示缺乏同次结果证据时的多行核查指引。
- 示例中的证据引用 `outcomeEvidenceRef` 指向同章 `evidence[].id`；字段名大小写与当前协议一致。可选字段是否存在仍以实际接口为准。

### 5.1 攻击成功：同次响应确认取得账户资料

预期：`aiAttackOutcome=SUCCESS`；处置建议为 `REVIEW_REQUIRED`；本例不包含缺乏证据项。

```json
{
  "code": 200,
  "message": "",
  "state": true,
  "data": {
    "reportId": "910000000000000001",
    "report": {
      "taskId": "920000000000000001",
      "bizType": 1,
      "bizId": "900000000000000001",
      "schemaVersion": "1.0",
      "generatedAt": "2026-12-11T02:00:18Z",
      "summary": {
        "alertName": "检测到SQL注入攻击",
        "aiAttackOutcome": "SUCCESS",
        "aiOutcomeStatus": "WORKFLOW",
        "headline": "192.0.2.10 向客户门户服务器（198.51.100.20）提交 SQL 注入请求，同次响应返回了账户资料，说明本次请求已取得目标数据，判为攻击成功。",
        "outcomeScope": "仅针对本次来源与目标之间 /api/users 请求的执行结果，不代表其他会话或整台主机的状态。",
        "detectionEngine": "NDR",
        "riskLevel": "高危",
        "alertTime": "2026-12-11 10:00:00"
      },
      "chapters": [
        {
          "chapterKey": "alarm-overview",
          "title": "攻击行为解释",
          "contentType": "alarm.overview",
          "order": 1,
          "data": {
            "behaviorExplanation": "攻击解释：192.0.2.10 向客户门户服务器（198.51.100.20）的 /api/users 接口提交含数据库合并查询语句的参数，试图查询账户名及邮箱，触发 SQL 注入检测。SQL 是数据库查询语言。\n\n攻击影响：如果攻击者成功获得账户资料，可能利用其中的账户名和邮箱开展「定向钓鱼或账号冒用」。若进一步取得数据库写入权限，还可能修改或删除业务数据。\n\n研判依据：同次响应返回了与注入查询对应的账户名和邮箱，支持本次目标数据读取成功。",
            "behaviorStructure": {
              "nodes": [
                {
                  "id": "source",
                  "title": "来源 IP",
                  "detail": "192.0.2.10"
                },
                {
                  "id": "destination",
                  "title": "目的 IP",
                  "detail": "198.51.100.20"
                }
              ],
              "links": [
                {
                  "to": "destination",
                  "label": "HTTP 请求",
                  "from": "source"
                }
              ]
            },
            "sections": {
              "explanation": "192.0.2.10 向客户门户服务器（198.51.100.20）的 /api/users 接口提交含数据库合并查询语句的参数，试图查询账户名及邮箱，触发 SQL 注入检测。SQL 是数据库查询语言。",
              "method": "如果攻击者成功获得账户资料，可能利用其中的账户名和邮箱开展「定向钓鱼或账号冒用」。若进一步取得数据库写入权限，还可能修改或删除业务数据。",
              "basis": "同次响应返回了与注入查询对应的账户名和邮箱，支持本次目标数据读取成功。"
            }
          }
        },
        {
          "chapterKey": "ai-judgement",
          "title": "AI 研判与证据链",
          "contentType": "alarm.ai-judgement",
          "order": 2,
          "data": {
            "entities": {
              "network": {
                "sourceIp": "192.0.2.10",
                "destinationIp": "198.51.100.20",
                "sourcePort": "51862",
                "destinationPort": "443",
                "protocol": "HTTPS",
                "direction": "外对内",
                "requestHost": "portal.example.org",
                "engine": "NDR"
              },
              "endpoint": {
                "assets": [
                  {
                    "id": "9300000000000000001",
                    "name": "客户门户服务器",
                    "ip": "198.51.100.20",
                    "type": "云主机"
                  }
                ]
              },
              "payload": {
                "side": "NETWORK",
                "category": "SQL注入攻击",
                "behavior": "检测到SQL注入攻击",
                "requestMethod": "GET",
                "requestPath": "/api/users",
                "requestPayload": "id=1%20UNION%20SELECT%20username,email%20FROM%20users--",
                "responseCode": "200",
                "responseBody": "{\"users\":[{\"username\":\"demo_user\",\"email\":\"demo@example.org\"}]}",
                "trafficPayload": "上行\nGET /api/users?id=1%20UNION%20SELECT%20username,email%20FROM%20users-- HTTP/1.1\nHost: portal.example.org\n下行\nHTTP/1.1 200\n{\"users\":[{\"username\":\"demo_user\",\"email\":\"demo@example.org\"}]}"
              },
              "ioc": {
                "message": "未获取到关联 IOC"
              }
            },
            "evidence": [
              {
                "id": "ATCK_PAYLOAD",
                "field": "ATCK_PAYLOAD",
                "value": "id=1%20UNION%20SELECT%20username,email%20FROM%20users--"
              },
              {
                "id": "HTTP_RESP_CODE",
                "field": "HTTP_RESP_CODE",
                "value": "200"
              },
              {
                "id": "HTTP_RESP_BODY",
                "field": "HTTP_RESP_BODY",
                "value": "{\"users\":[{\"username\":\"demo_user\",\"email\":\"demo@example.org\"}]}"
              }
            ],
            "outcomeEvidenceRef": "HTTP_RESP_BODY"
          }
        },
        {
          "chapterKey": "impact-assessment",
          "title": "影响评估",
          "contentType": "alarm.impact-assessment",
          "order": 3,
          "data": {
            "risks": [
              {
                "dimension": "data",
                "level": "OBSERVED",
                "risk": "同次响应返回账户名与邮箱，本次账户资料暴露已有证据。"
              },
              {
                "dimension": "business",
                "level": "CONDITIONAL",
                "risk": "如果攻击者利用暴露资料开展冒用或定向欺骗，可能影响客户账户安全；未见业务中断证据。"
              },
              {
                "dimension": "system",
                "level": "UNKNOWN",
                "risk": "当前证据不包含主机命令执行或系统配置变更，无法确认系统是否被控制。"
              },
              {
                "dimension": "spread",
                "level": "CONDITIONAL",
                "risk": "如果暴露账户还可登录其他系统，存在后续越权访问风险；未见横向扩散证据。"
              }
            ]
          }
        },
        {
          "chapterKey": "disposal-advice",
          "title": "处置建议",
          "contentType": "alarm.disposal-advice",
          "order": 4,
          "data": {
            "recommendations": [
              {
                "actionType": "ip_block",
                "label": "IP 封禁",
                "priority": "P1",
                "target": "192.0.2.10",
                "description": "封禁来源 IP 192.0.2.10，阻止该地址继续向受保护资产发起连接。"
              }
            ],
            "oneClickAvailable": true,
            "status": "REVIEW_REQUIRED",
            "message": "请在一键处置中核对目标、攻击方向和联动设备。"
          }
        }
      ],
      "toolSummary": {
        "durationMs": 18000,
        "tokenUsage": {
          "totalTokens": 4200
        }
      }
    }
  }
}
```

### 5.2 攻击失败：同次请求被明确拦截

预期：`aiAttackOutcome=FAILURE`；推荐为空，`oneClickAvailable=false`；失败结论只覆盖这一次请求。

```json
{
  "code": 200,
  "message": "",
  "state": true,
  "data": {
    "reportId": "910000000000000002",
    "report": {
      "taskId": "920000000000000002",
      "bizType": 1,
      "bizId": "900000000000000002",
      "schemaVersion": "1.0",
      "generatedAt": "2026-12-11T02:00:18Z",
      "summary": {
        "alertName": "检测到SQL注入攻击",
        "aiAttackOutcome": "FAILURE",
        "aiOutcomeStatus": "WORKFLOW",
        "headline": "192.0.2.10 向客户门户服务器（198.51.100.20）提交 SQL 注入请求，同次防护响应明确显示该请求已被拦截，本次攻击失败。",
        "outcomeScope": "仅针对本次来源与目标之间 /api/users 请求的执行结果，不代表其他会话或整台主机的状态。",
        "detectionEngine": "NDR",
        "riskLevel": "高危",
        "alertTime": "2026-12-11 10:00:00"
      },
      "chapters": [
        {
          "chapterKey": "alarm-overview",
          "title": "攻击行为解释",
          "contentType": "alarm.overview",
          "order": 1,
          "data": {
            "behaviorExplanation": "攻击解释：192.0.2.10 向客户门户服务器（198.51.100.20）的 /api/users 接口提交含数据库合并查询语句的参数，试图查询账户名及邮箱，触发 SQL 注入检测。SQL 是数据库查询语言。\n\n攻击影响：如果攻击者成功获得账户资料，可能利用其中的账户名和邮箱开展「定向钓鱼或账号冒用」。若进一步取得数据库写入权限，还可能修改或删除业务数据。\n\n研判依据：同次响应明确说明防护设备因 SQL 注入拦截请求，未返回目标账户资料，本次访问失败。",
            "behaviorStructure": {
              "nodes": [
                {
                  "id": "source",
                  "title": "来源 IP",
                  "detail": "192.0.2.10"
                },
                {
                  "id": "destination",
                  "title": "目的 IP",
                  "detail": "198.51.100.20"
                }
              ],
              "links": [
                {
                  "to": "destination",
                  "label": "HTTP 请求",
                  "from": "source"
                }
              ]
            },
            "sections": {
              "explanation": "192.0.2.10 向客户门户服务器（198.51.100.20）的 /api/users 接口提交含数据库合并查询语句的参数，试图查询账户名及邮箱，触发 SQL 注入检测。SQL 是数据库查询语言。",
              "method": "如果攻击者成功获得账户资料，可能利用其中的账户名和邮箱开展「定向钓鱼或账号冒用」。若进一步取得数据库写入权限，还可能修改或删除业务数据。",
              "basis": "同次响应明确说明防护设备因 SQL 注入拦截请求，未返回目标账户资料，本次访问失败。"
            }
          }
        },
        {
          "chapterKey": "ai-judgement",
          "title": "AI 研判与证据链",
          "contentType": "alarm.ai-judgement",
          "order": 2,
          "data": {
            "entities": {
              "network": {
                "sourceIp": "192.0.2.10",
                "destinationIp": "198.51.100.20",
                "sourcePort": "51862",
                "destinationPort": "443",
                "protocol": "HTTPS",
                "direction": "外对内",
                "requestHost": "portal.example.org",
                "engine": "NDR"
              },
              "endpoint": {
                "assets": [
                  {
                    "id": "9300000000000000001",
                    "name": "客户门户服务器",
                    "ip": "198.51.100.20",
                    "type": "云主机"
                  }
                ]
              },
              "payload": {
                "side": "NETWORK",
                "category": "SQL注入攻击",
                "behavior": "检测到SQL注入攻击",
                "requestMethod": "GET",
                "requestPath": "/api/users",
                "requestPayload": "id=1%20UNION%20SELECT%20username,email%20FROM%20users--",
                "responseCode": "403",
                "responseBody": "Request blocked by WAF: SQL injection detected; request_id=demo-002",
                "trafficPayload": "上行\nGET /api/users?id=1%20UNION%20SELECT%20username,email%20FROM%20users-- HTTP/1.1\nHost: portal.example.org\n下行\nHTTP/1.1 403\nRequest blocked by WAF: SQL injection detected; request_id=demo-002"
              },
              "ioc": {
                "message": "未获取到关联 IOC"
              }
            },
            "evidence": [
              {
                "id": "ATCK_PAYLOAD",
                "field": "ATCK_PAYLOAD",
                "value": "id=1%20UNION%20SELECT%20username,email%20FROM%20users--"
              },
              {
                "id": "HTTP_RESP_CODE",
                "field": "HTTP_RESP_CODE",
                "value": "403"
              },
              {
                "id": "HTTP_RESP_BODY",
                "field": "HTTP_RESP_BODY",
                "value": "Request blocked by WAF: SQL injection detected; request_id=demo-002"
              }
            ],
            "outcomeEvidenceRef": "HTTP_RESP_BODY"
          }
        },
        {
          "chapterKey": "impact-assessment",
          "title": "影响评估",
          "contentType": "alarm.impact-assessment",
          "order": 3,
          "data": {
            "risks": [
              {
                "dimension": "data",
                "level": "NONE",
                "risk": "同次请求已被明确拦截，本次响应未取得目标账户资料；不扩展到其他请求。"
              },
              {
                "dimension": "business",
                "level": "UNKNOWN",
                "risk": "未提供完整业务运行记录，不能判断整个业务是否受影响。"
              },
              {
                "dimension": "system",
                "level": "UNKNOWN",
                "risk": "无主机执行或配置变更记录，无法判断整机状态。"
              },
              {
                "dimension": "spread",
                "level": "UNKNOWN",
                "risk": "本次请求被拦截不代表已核验其他资产，尚不能确认整体扩散情况。"
              }
            ]
          }
        },
        {
          "chapterKey": "disposal-advice",
          "title": "处置建议",
          "contentType": "alarm.disposal-advice",
          "order": 4,
          "data": {
            "recommendations": [],
            "oneClickAvailable": false,
            "status": "NOT_RECOMMENDED",
            "message": "当前结论未确认攻击成功，暂无推荐处置方案。"
          }
        }
      ],
      "toolSummary": {
        "durationMs": 18000,
        "tokenUsage": {
          "totalTokens": 4200
        }
      }
    }
  }
}
```

### 5.3 无法研判：只有请求，缺少执行结果

预期：`aiAttackOutcome=UNKNOWN`；有 `missingEvidence`；推荐为空。

```json
{
  "code": 200,
  "message": "",
  "state": true,
  "data": {
    "reportId": "910000000000000003",
    "report": {
      "taskId": "920000000000000003",
      "bizType": 1,
      "bizId": "900000000000000003",
      "schemaVersion": "1.0",
      "generatedAt": "2026-12-11T02:00:18Z",
      "summary": {
        "alertName": "检测到SQL注入攻击",
        "aiAttackOutcome": "UNKNOWN",
        "aiOutcomeStatus": "WORKFLOW",
        "headline": "192.0.2.10 向客户门户服务器（198.51.100.20）提交了 SQL 注入参数，但缺少同次响应和拦截记录，无法确认是否读取到账户资料。",
        "outcomeScope": "",
        "detectionEngine": "NDR",
        "riskLevel": "高危",
        "alertTime": "2026-12-11 10:00:00"
      },
      "chapters": [
        {
          "chapterKey": "alarm-overview",
          "title": "攻击行为解释",
          "contentType": "alarm.overview",
          "order": 1,
          "data": {
            "behaviorExplanation": "攻击解释：192.0.2.10 向客户门户服务器（198.51.100.20）的 /api/users 接口提交含数据库合并查询语句的参数，试图查询账户名及邮箱，触发 SQL 注入检测。SQL 是数据库查询语言。\n\n攻击影响：如果攻击者成功获得账户资料，可能利用其中的账户名和邮箱开展「定向钓鱼或账号冒用」。若进一步取得数据库写入权限，还可能修改或删除业务数据。\n\n研判依据：已观察到注入请求，但缺少同次响应及数据库执行结果，无法确认是否取得账户资料。",
            "behaviorStructure": {
              "nodes": [
                {
                  "id": "source",
                  "title": "来源 IP",
                  "detail": "192.0.2.10"
                },
                {
                  "id": "destination",
                  "title": "目的 IP",
                  "detail": "198.51.100.20"
                }
              ],
              "links": [
                {
                  "to": "destination",
                  "label": "HTTP 请求",
                  "from": "source"
                }
              ]
            },
            "sections": {
              "explanation": "192.0.2.10 向客户门户服务器（198.51.100.20）的 /api/users 接口提交含数据库合并查询语句的参数，试图查询账户名及邮箱，触发 SQL 注入检测。SQL 是数据库查询语言。",
              "method": "如果攻击者成功获得账户资料，可能利用其中的账户名和邮箱开展「定向钓鱼或账号冒用」。若进一步取得数据库写入权限，还可能修改或删除业务数据。",
              "basis": "已观察到注入请求，但缺少同次响应及数据库执行结果，无法确认是否取得账户资料。"
            }
          }
        },
        {
          "chapterKey": "ai-judgement",
          "title": "AI 研判与证据链",
          "contentType": "alarm.ai-judgement",
          "order": 2,
          "data": {
            "entities": {
              "network": {
                "sourceIp": "192.0.2.10",
                "destinationIp": "198.51.100.20",
                "sourcePort": "51862",
                "destinationPort": "443",
                "protocol": "HTTPS",
                "direction": "外对内",
                "requestHost": "portal.example.org",
                "engine": "NDR"
              },
              "endpoint": {
                "assets": [
                  {
                    "id": "9300000000000000001",
                    "name": "客户门户服务器",
                    "ip": "198.51.100.20",
                    "type": "云主机"
                  }
                ]
              },
              "payload": {
                "side": "NETWORK",
                "category": "SQL注入攻击",
                "behavior": "检测到SQL注入攻击",
                "requestMethod": "GET",
                "requestPath": "/api/users",
                "requestPayload": "id=1%20UNION%20SELECT%20username,email%20FROM%20users--",
                "trafficPayload": "上行\nGET /api/users?id=1%20UNION%20SELECT%20username,email%20FROM%20users-- HTTP/1.1\nHost: portal.example.org"
              },
              "ioc": {
                "message": "未获取到关联 IOC"
              }
            },
            "evidence": [
              {
                "id": "ATCK_PAYLOAD",
                "field": "ATCK_PAYLOAD",
                "value": "id=1%20UNION%20SELECT%20username,email%20FROM%20users--"
              }
            ],
            "missingEvidence": [
              {
                "title": "同次请求的完整响应记录",
                "impact": "是否实际取得目标账户资料？",
                "check": "打开「威胁分析 → 日志检索 → 高级搜索」，设置时间并粘贴表达式，按 /api/users 路径核对详情。搜索时间按XDR日志生成时间筛选，未命中时扩大时间范围。\n时间范围：2026-12-11 10:00:00 前后各 5 分钟（北京时间）",
                "logExpression": "源IP = '192.0.2.10' AND 目的IP = '198.51.100.20'",
                "focus": "日志检索看什么：展开候选日志详情，核对请求路径、请求体、状态码和响应体，以原始设备日志生成时间匹配同次操作。\n什么能确认达成：若响应返回与注入查询匹配的账户资料，可确认目标数据已返回。\n什么能确认未达成：若同次请求明确被拒绝且未返回目标资料，可确认该次资源访问未达成。\n仍无法确认：仅有 HTTP 200 或未查询到日志不足以定性。"
              },
              {
                "title": "应用实际处理结果与资源授权",
                "impact": "数据库是否执行了注入查询，是否越权读取？",
                "check": "请应用管理员在目标服务器应用访问及业务操作日志中按路径 /api/users、时间和来源地址查找请求标识，再核对对应账号权限和数据库操作记录。\n时间范围：2026-12-11 10:00:00 前后各 5 分钟（北京时间）",
                "focus": "重点字段：请求标识、账号、被访问资源、授权结果和数据库执行结果。\n什么能确认达成：若同次查询实际读取了无权访问的账户资料，可确认越权读取。\n什么能确认未达成：若同次操作在执行前明确被拒绝或阻断，可确认该次尝试未达成。\n仍无法确认：缺少对应查询结果或授权记录时需继续补查。"
              }
            ]
          }
        },
        {
          "chapterKey": "impact-assessment",
          "title": "影响评估",
          "contentType": "alarm.impact-assessment",
          "order": 3,
          "data": {
            "risks": [
              {
                "dimension": "data",
                "level": "CONDITIONAL",
                "risk": "如果注入查询被执行，可能暴露账户名、邮箱等账户资料，目前未取得响应佐证。"
              },
              {
                "dimension": "business",
                "level": "CONDITIONAL",
                "risk": "如果账户资料被利用，可能引发账户冒用或业务数据滥用；尚无已发生证据。"
              },
              {
                "dimension": "system",
                "level": "UNKNOWN",
                "risk": "未提供主机执行与系统变更证据，无法确认主机控制或系统修改。"
              },
              {
                "dimension": "spread",
                "level": "UNKNOWN",
                "risk": "缺少后续连接与其他资产审计记录，无法确认攻击是否扩散。"
              }
            ]
          }
        },
        {
          "chapterKey": "disposal-advice",
          "title": "处置建议",
          "contentType": "alarm.disposal-advice",
          "order": 4,
          "data": {
            "recommendations": [],
            "oneClickAvailable": false,
            "status": "NOT_RECOMMENDED",
            "message": "当前结论未确认攻击成功，暂无推荐处置方案。"
          }
        }
      ],
      "toolSummary": {
        "durationMs": 18000,
        "tokenUsage": {
          "totalTokens": 4200
        }
      }
    }
  }
}
```

### 5.4 事件抽取接口：关联告警列表的字段结构

**列表路径是 `event_info.relateAlarmList`，是对象数组；不是顶层 `alarm_info`，也不是最终事件报告中的 `chapters[].data.evidence`。**

调用链：工作流 `InterpretWorker` → `XdrQueryService.extractInfoForInterpret(2, 事件ID)`（工具名 `base_extractInfoForInterpret`）→ `GET /maxs/rv/szrInterp/_eventInfoExtract?snowId=<事件ID>`。RV 控制器直接返回 `EventExtractInfo`，该抽取结果本身没有本说明前面报告接口的 `code/data/report` 外层。

| 抽取结果路径 | 类型 | 含义与当前行为 |
| --- | --- | --- |
| `event_info` | object | 事件核心信息 |
| `event_info.SNOW_ID` | 字符串形式的 ID | 当前事件 ID；不是关联告警 ID |
| `event_info.relateAlarmList` | array<object> | 关联告警摘要列表，最多 10 条；无关联或查询未命中时可能没有此字段 |
| `event_info.relateAlarmList[].SNOW_ID` | 字符串形式的 ID | 对应告警 ID，是后续读取告警详情的关联键；使用时统一保留为字符串，避免大整数精度丢失 |
| `event_info.relateAlarmList[].ALERT_NAME` | string | 告警名称 |
| `event_info.relateAlarmList[].ALERT_DESC` | string | 告警行为描述 |
| `event_info.relateAlarmList[].ALERT_CAT_FIRST` | string | 告警一级威胁类型 |
| `event_info.relateAlarmList[].ALERT_CAT_SECOND` | string | 告警二级威胁类型 |
| `event_info.relateAlarmList[].RISK_LEVEL` | 原始风险等级值 | 风险等级，具体值沿用源记录，不要把示例中文作为固定字典 |
| `event_info.relateAlarmList[].ATTACKER_IP` / `VICTIM_IP` | string，可选 | 摘要提取器补充的源、目的 IP；多值用逗号连接，单侧最多保留 3 条 |
| `event_info.relateAlarmList[].ATTACKER_IP_DESC` / `VICTIM_IP_DESC` | string，可选 | 对应 IP 原始总数和截断说明；原始记录有该侧 IP 时才补充 |
| `event_info.relateAlarmListDesc` | string，可选 | 关联告警总量说明；超过 10 条时包含截断说明，不能用数组长度替代完整总数 |
| `asset_info` | array | 事件关联资产；不在 `relateAlarmList` 内，关联告警摘要不保证含资产 ID |
| `intelligence_info` / `vuln_info` | object | 关联情报、脆弱性信息，可能为空 |

RV 的摘要白名单（代码常量 `RELATED_ALARM_FILEDS`）只有 `SNOW_ID/ALERT_NAME/ALERT_DESC/ALERT_CAT_SECOND/RISK_LEVEL/ALERT_CAT_FIRST` 六个字段；提取器另外按原记录补充上述 IP 及说明。不要要求摘要中必有完整载荷、进程、处置结果、资产 ID 或索引字段，缺失基础字段可能返回空字符串。

生成关系的原始依据是事件中的 `PARENT_ALERT_UUID_S`（逗号分隔的关联告警 ID）。RV 用它查询告警，限定事件起止时间，按 `RISK_LEVEL_DIC` 降序取前 10 条，组装 `relateAlarmList`；正常非空关联处理后会移除原始 `PARENT_ALERT_UUID_S`。**消费方应读取 `relateAlarmList`，不要依赖原始字段一定还在。**

下面是抽取结果的最小结构示例，仍为模拟值：

```json
{
  "event_info": {
    "SNOW_ID": "9400000000000000001",
    "EVENT_RULE_NAME": "客户门户 SQL 注入事件",
    "START_TIME": "2026-12-11 10:00:00",
    "END_TIME": "2026-12-11 10:05:00",
    "relateAlarmList": [
      {
        "SNOW_ID": "9000000000000000001",
        "ALERT_NAME": "检测到SQL注入攻击",
        "ALERT_DESC": "外部地址向客户门户提交注入参数，同次响应返回账户资料。",
        "ALERT_CAT_FIRST": "通用Web攻击",
        "ALERT_CAT_SECOND": "SQL注入攻击",
        "RISK_LEVEL": "高危",
        "ATTACKER_IP": "192.0.2.10",
        "ATTACKER_IP_DESC": "当前告警源IP总共1条",
        "VICTIM_IP": "198.51.100.20",
        "VICTIM_IP_DESC": "当前告警目的IP总共1条"
      }
    ],
    "relateAlarmListDesc": "当前关联告警总共1条。"
  },
  "asset_info": [],
  "intelligence_info": {},
  "vuln_info": {}
}
```

事件工作流的后续处理与最终报告要区分：

1. `EventInterpretFacts.snapshot()` 从上游最多返回 10 条的 `event_info.relateAlarmList` 按有效 `SNOW_ID` 去重纳入摘要，内部保存为 `parentAlerts`。
2. 对有效关联告警逐条补取详情，并核验其组织或反向事件关联；读取失败或关联未通过核验，不能作为已确认的结果证据。
3. 已核验详情中的有效信息才进一步形成最终报告的 `evidence`、`entities`、`payloadRecords`；证据中的 `sourceType=PARENT_ALERT`、`sourceRecordId=<告警ID>` 标识父告警来源。
4. 内部 `coverage.summaryCount/detailCount/parentDetails/incomplete` 说明摘要、详情及未覆盖范围；它们不表示已读取全部关联告警。事件内部的证据记录数也不等于关联告警总数或 `relateAlarmList.length`。

### 5.5 可解析的事件结构示例（三种研判结果）

以下同样是**按当前接口契约编写的模拟完整响应**，不是环境实际导出结果；每个代码块都可独立解析。沿用前面三个 SQL 注入场景，便于对照告警、事件结构的差异。

- 事件首卡展示本次工作流基于事件证据独立生成的结论，`aiOutcomeStatus=WORKFLOW`；不依赖事件 `AI_RESULT`。
- 关联告警在抽取结果中是 `event_info.relateAlarmList`；最终报告中只保留本次使用的实体、证据、载荷等，不照搬整个原始列表。
- 事件内部证据可按 evidenceId/sourceType/sourceRecordId/eventId 关联来源，公开报告不单独返回事件证据清单。
- 第一章使用 `attack-explanation/event.attack-explanation`；第二章 `entities` 是数组、载荷使用 `payloadRecords`，与告警结构不同。
- 影响评估使用 `potentialConsequences` 四维数组，实际后果归入对应维度。处置建议使用 `candidates/reviewAvailable`，每个候选的 `description` 是卡片展示的操作描述。
- 三例均假定无处置中状态。成功例另假定匹配到可执行 IP 封禁候选；成功也可能因无候选而合法返回空数组。
- 事件公开报告保留 finding、coverage、entities、payloadRecords 等章节字段，独立证据清单和证据数量用于内部判断。第二章展示由最终结论决定，finding 和 coverage 不作为独立正文展示。

#### 5.5.1 事件：攻击成功

```json
{
  "code": 200,
  "message": "",
  "state": true,
  "data": {
    "reportId": "960000000000000001",
    "report": {
      "taskId": "950000000000000001",
      "bizType": 2,
      "bizId": "940000000000000001",
      "schemaVersion": "1.0",
      "generatedAt": "2026-12-11T02:00:18Z",
      "summary": {
        "headline": "192.0.2.10 向客户门户服务器（198.51.100.20）提交 SQL 注入请求，同次响应返回了账户资料，说明本次请求已取得目标数据，判为攻击成功。",
        "aiAttackOutcome": "SUCCESS",
        "eventId": "940000000000000001",
        "eventName": "客户门户 SQL 注入事件",
        "outcomeScope": "仅针对本次来源与目标之间 /api/users 请求的执行结果，不代表其他会话或整台主机的状态。",
        "judgementCategory": "通用Web攻击",
        "aiOutcomeStatus": "WORKFLOW"
      },
      "chapters": [
        {
          "chapterKey": "attack-explanation",
          "title": "攻击行为解释",
          "contentType": "event.attack-explanation",
          "order": 1,
          "data": {
            "behaviorExplanation": "攻击解释：192.0.2.10 向客户门户服务器（198.51.100.20）的 /api/users 接口提交含数据库合并查询语句的参数，试图查询账户名及邮箱，触发 SQL 注入检测。SQL 是数据库查询语言。\n\n攻击影响：如果攻击者成功获得账户资料，可能利用其中的账户名和邮箱开展「定向钓鱼或账号冒用」。若进一步取得数据库写入权限，还可能修改或删除业务数据。\n\n研判依据：同次响应返回了与注入查询对应的账户名和邮箱，支持本次目标数据读取成功。",
            "behaviorStructure": {
              "nodes": [
                {
                  "id": "source",
                  "title": "来源 IP",
                  "detail": "192.0.2.10"
                },
                {
                  "id": "destination",
                  "title": "目的 IP",
                  "detail": "198.51.100.20"
                }
              ],
              "links": [
                {
                  "from": "source",
                  "to": "destination",
                  "label": "HTTP 请求"
                }
              ]
            },
            "sections": {
              "explanation": "192.0.2.10 向客户门户服务器（198.51.100.20）的 /api/users 接口提交含数据库合并查询语句的参数，试图查询账户名及邮箱，触发 SQL 注入检测。SQL 是数据库查询语言。",
              "method": "如果攻击者成功获得账户资料，可能利用其中的账户名和邮箱开展「定向钓鱼或账号冒用」。若进一步取得数据库写入权限，还可能修改或删除业务数据。",
              "basis": "同次响应返回了与注入查询对应的账户名和邮箱，支持本次目标数据读取成功。"
            }
          }
        },
        {
          "chapterKey": "ai-judgement",
          "title": "AI 研判与证据链",
          "contentType": "event.ai-judgement",
          "order": 2,
          "data": {
            "coverage": "当前关联告警总共1条。 本次读取关联告警摘要 1 条，补查并核验告警详情 1 条。",
            "finding": "192.0.2.10 向客户门户服务器（198.51.100.20）提交 SQL 注入请求，同次响应返回了账户资料，说明本次请求已取得目标数据，判为攻击成功。",
            "entities": [
              {
                "kind": "源地址",
                "value": "192.0.2.10",
                "recordId": "940000000000000001"
              },
              {
                "kind": "目的地址",
                "value": "198.51.100.20",
                "recordId": "940000000000000001"
              },
              {
                "kind": "关联资产",
                "value": "9300000000000000001",
                "recordId": "940000000000000001"
              }
            ],
            "payloadRecords": [
              {
                "rawBehavior": {"network": {"sourceIp": "192.0.2.10", "destinationIp": "198.51.100.20"}},
                "requestMethod": "GET",
                "requestPath": "/api/users",
                "requestPayload": "id=1%20UNION%20SELECT%20username,email%20FROM%20users--",
                "responseCode": "200",
                "responseBody": "{\"users\":[{\"username\":\"demo_user\",\"email\":\"demo@example.org\"}]}",
                "trafficPayload": "上行\nGET /api/users?id=1%20UNION%20SELECT%20username,email%20FROM%20users-- HTTP/1.1\nHost: portal.example.org\n下行\nHTTP/1.1 200\n{\"users\":[{\"username\":\"demo_user\",\"email\":\"demo@example.org\"}]}"
              }
            ],
            "missingEvidence": []
          }
        },
        {
          "chapterKey": "impact-assessment",
          "title": "影响评估",
          "contentType": "event.impact-assessment",
          "order": 3,
          "data": {
            "potentialConsequences": [
              {
                "dimension": "数据层面",
                "level": "OBSERVED",
                "description": "同次响应返回账户名与邮箱，本次账户资料暴露已有证据。"
              },
              {
                "dimension": "业务层面",
                "level": "CONDITIONAL",
                "description": "如果攻击者利用暴露资料开展冒用或定向欺骗，可能影响客户账户安全；未见业务中断证据。"
              },
              {
                "dimension": "系统层面",
                "level": "UNKNOWN",
                "description": "当前证据不包含主机命令执行或系统配置变更，无法确认系统是否被控制。"
              },
              {
                "dimension": "扩散风险",
                "level": "CONDITIONAL",
                "description": "如果暴露账户还可登录其他系统，存在后续越权访问风险；未见横向扩散证据。"
              }
            ]
          }
        },
        {
          "chapterKey": "disposal-advice",
          "title": "处置建议",
          "contentType": "event.disposal-advice",
          "order": 4,
          "data": {
            "handling": false,
            "attackOutcome": "SUCCESS",
            "notice": "请在一键处置中核对目标、攻击方向和联动设备。",
            "reviewAvailable": true,
            "candidates": [
              {
                "actionType": "ip_block",
                "label": "IP 封禁",
                "target": "192.0.2.10",
                "parentId": "900000000000000001",
                "priority": "P1",
                "channel": "boundary",
                "direction": "外对内",
                "assetIp": "198.51.100.20",
                "assetId": "9300000000000000001",
                "fileSha1": "",
                "fileMd5": "",
                "description": "封禁来源 IP 192.0.2.10，阻止该地址继续向受保护资产发起连接。"
              }
            ]
          }
        }
      ],
      "toolSummary": {
        "durationMs": 18000,
        "tokenUsage": {
          "totalTokens": 4200
        }
      }
    }
  }
}
```

#### 5.5.2 事件：攻击失败

```json
{
  "code": 200,
  "message": "",
  "state": true,
  "data": {
    "reportId": "960000000000000002",
    "report": {
      "taskId": "950000000000000002",
      "bizType": 2,
      "bizId": "940000000000000002",
      "schemaVersion": "1.0",
      "generatedAt": "2026-12-11T02:00:18Z",
      "summary": {
        "headline": "192.0.2.10 向客户门户服务器（198.51.100.20）提交 SQL 注入请求，同次防护响应明确显示该请求已被拦截，本次攻击失败。",
        "aiAttackOutcome": "FAILURE",
        "eventId": "940000000000000002",
        "eventName": "客户门户 SQL 注入事件",
        "outcomeScope": "仅针对本次来源与目标之间 /api/users 请求的执行结果，不代表其他会话或整台主机的状态。",
        "judgementCategory": "通用Web攻击",
        "aiOutcomeStatus": "WORKFLOW"
      },
      "chapters": [
        {
          "chapterKey": "attack-explanation",
          "title": "攻击行为解释",
          "contentType": "event.attack-explanation",
          "order": 1,
          "data": {
            "behaviorExplanation": "攻击解释：192.0.2.10 向客户门户服务器（198.51.100.20）的 /api/users 接口提交含数据库合并查询语句的参数，试图查询账户名及邮箱，触发 SQL 注入检测。SQL 是数据库查询语言。\n\n攻击影响：如果攻击者成功获得账户资料，可能利用其中的账户名和邮箱开展「定向钓鱼或账号冒用」。若进一步取得数据库写入权限，还可能修改或删除业务数据。\n\n研判依据：同次响应明确说明防护设备因 SQL 注入拦截请求，未返回目标账户资料，本次访问失败。",
            "behaviorStructure": {
              "nodes": [
                {
                  "id": "source",
                  "title": "来源 IP",
                  "detail": "192.0.2.10"
                },
                {
                  "id": "destination",
                  "title": "目的 IP",
                  "detail": "198.51.100.20"
                }
              ],
              "links": [
                {
                  "from": "source",
                  "to": "destination",
                  "label": "HTTP 请求"
                }
              ]
            },
            "sections": {
              "explanation": "192.0.2.10 向客户门户服务器（198.51.100.20）的 /api/users 接口提交含数据库合并查询语句的参数，试图查询账户名及邮箱，触发 SQL 注入检测。SQL 是数据库查询语言。",
              "method": "如果攻击者成功获得账户资料，可能利用其中的账户名和邮箱开展「定向钓鱼或账号冒用」。若进一步取得数据库写入权限，还可能修改或删除业务数据。",
              "basis": "同次响应明确说明防护设备因 SQL 注入拦截请求，未返回目标账户资料，本次访问失败。"
            }
          }
        },
        {
          "chapterKey": "ai-judgement",
          "title": "AI 研判与证据链",
          "contentType": "event.ai-judgement",
          "order": 2,
          "data": {
            "coverage": "当前关联告警总共1条。 本次读取关联告警摘要 1 条，补查并核验告警详情 1 条。",
            "finding": "192.0.2.10 向客户门户服务器（198.51.100.20）提交 SQL 注入请求，同次防护响应明确显示该请求已被拦截，本次攻击失败。",
            "entities": [
              {
                "kind": "源地址",
                "value": "192.0.2.10",
                "recordId": "940000000000000002"
              },
              {
                "kind": "目的地址",
                "value": "198.51.100.20",
                "recordId": "940000000000000002"
              },
              {
                "kind": "关联资产",
                "value": "9300000000000000001",
                "recordId": "940000000000000002"
              }
            ],
            "payloadRecords": [
              {
                "rawBehavior": {"network": {"sourceIp": "192.0.2.10", "destinationIp": "198.51.100.20"}},
                "requestMethod": "GET",
                "requestPath": "/api/users",
                "requestPayload": "id=1%20UNION%20SELECT%20username,email%20FROM%20users--",
                "responseCode": "403",
                "responseBody": "Request blocked by WAF: SQL injection detected; request_id=demo-002",
                "trafficPayload": "上行\nGET /api/users?id=1%20UNION%20SELECT%20username,email%20FROM%20users-- HTTP/1.1\nHost: portal.example.org\n下行\nHTTP/1.1 403\nRequest blocked by WAF: SQL injection detected; request_id=demo-002"
              }
            ],
            "missingEvidence": []
          }
        },
        {
          "chapterKey": "impact-assessment",
          "title": "影响评估",
          "contentType": "event.impact-assessment",
          "order": 3,
          "data": {
            "potentialConsequences": [
              {
                "dimension": "数据层面",
                "level": "NONE",
                "description": "同次请求已被明确拦截，本次响应未取得目标账户资料；不扩展到其他请求。"
              },
              {
                "dimension": "业务层面",
                "level": "UNKNOWN",
                "description": "未提供完整业务运行记录，不能判断整个业务是否受影响。"
              },
              {
                "dimension": "系统层面",
                "level": "UNKNOWN",
                "description": "无主机执行或配置变更记录，无法判断整机状态。"
              },
              {
                "dimension": "扩散风险",
                "level": "UNKNOWN",
                "description": "本次请求被拦截不代表已核验其他资产，尚不能确认整体扩散情况。"
              }
            ]
          }
        },
        {
          "chapterKey": "disposal-advice",
          "title": "处置建议",
          "contentType": "event.disposal-advice",
          "order": 4,
          "data": {
            "handling": false,
            "attackOutcome": "FAILURE",
            "notice": "根据当前研判结论，暂不推荐处置方案。",
            "reviewAvailable": false,
            "candidates": []
          }
        }
      ],
      "toolSummary": {
        "durationMs": 18000,
        "tokenUsage": {
          "totalTokens": 4200
        }
      }
    }
  }
}
```

#### 5.5.3 事件：无法研判

```json
{
  "code": 200,
  "message": "",
  "state": true,
  "data": {
    "reportId": "960000000000000003",
    "report": {
      "taskId": "950000000000000003",
      "bizType": 2,
      "bizId": "940000000000000003",
      "schemaVersion": "1.0",
      "generatedAt": "2026-12-11T02:00:18Z",
      "summary": {
        "headline": "192.0.2.10 向客户门户服务器（198.51.100.20）提交了 SQL 注入参数，但缺少同次响应和拦截记录，无法确认是否读取到账户资料。",
        "aiAttackOutcome": "UNKNOWN",
        "eventId": "940000000000000003",
        "eventName": "客户门户 SQL 注入事件",
        "outcomeScope": "",
        "judgementCategory": "通用Web攻击",
        "aiOutcomeStatus": "WORKFLOW"
      },
      "chapters": [
        {
          "chapterKey": "attack-explanation",
          "title": "攻击行为解释",
          "contentType": "event.attack-explanation",
          "order": 1,
          "data": {
            "behaviorExplanation": "攻击解释：192.0.2.10 向客户门户服务器（198.51.100.20）的 /api/users 接口提交含数据库合并查询语句的参数，试图查询账户名及邮箱，触发 SQL 注入检测。SQL 是数据库查询语言。\n\n攻击影响：如果攻击者成功获得账户资料，可能利用其中的账户名和邮箱开展「定向钓鱼或账号冒用」。若进一步取得数据库写入权限，还可能修改或删除业务数据。\n\n研判依据：已观察到注入请求，但缺少同次响应及数据库执行结果，无法确认是否取得账户资料。",
            "behaviorStructure": {
              "nodes": [
                {
                  "id": "source",
                  "title": "来源 IP",
                  "detail": "192.0.2.10"
                },
                {
                  "id": "destination",
                  "title": "目的 IP",
                  "detail": "198.51.100.20"
                }
              ],
              "links": [
                {
                  "from": "source",
                  "to": "destination",
                  "label": "HTTP 请求"
                }
              ]
            },
            "sections": {
              "explanation": "192.0.2.10 向客户门户服务器（198.51.100.20）的 /api/users 接口提交含数据库合并查询语句的参数，试图查询账户名及邮箱，触发 SQL 注入检测。SQL 是数据库查询语言。",
              "method": "如果攻击者成功获得账户资料，可能利用其中的账户名和邮箱开展「定向钓鱼或账号冒用」。若进一步取得数据库写入权限，还可能修改或删除业务数据。",
              "basis": "已观察到注入请求，但缺少同次响应及数据库执行结果，无法确认是否取得账户资料。"
            }
          }
        },
        {
          "chapterKey": "ai-judgement",
          "title": "AI 研判与证据链",
          "contentType": "event.ai-judgement",
          "order": 2,
          "data": {
            "coverage": "当前关联告警总共1条。 本次读取关联告警摘要 1 条，补查并核验告警详情 1 条。",
            "finding": "192.0.2.10 向客户门户服务器（198.51.100.20）提交了 SQL 注入参数，但缺少同次响应和拦截记录，无法确认是否读取到账户资料。",
            "entities": [
              {
                "kind": "源地址",
                "value": "192.0.2.10",
                "recordId": "940000000000000003"
              },
              {
                "kind": "目的地址",
                "value": "198.51.100.20",
                "recordId": "940000000000000003"
              },
              {
                "kind": "关联资产",
                "value": "9300000000000000001",
                "recordId": "940000000000000003"
              }
            ],
            "payloadRecords": [
              {
                "rawBehavior": {"network": {"sourceIp": "192.0.2.10", "destinationIp": "198.51.100.20"}},
                "requestMethod": "GET",
                "requestPath": "/api/users",
                "requestPayload": "id=1%20UNION%20SELECT%20username,email%20FROM%20users--",
                "trafficPayload": "上行\nGET /api/users?id=1%20UNION%20SELECT%20username,email%20FROM%20users-- HTTP/1.1\nHost: portal.example.org"
              }
            ],
            "missingEvidence": [
              {
                "title": "同次请求的完整响应记录",
                "impact": "是否实际取得目标账户资料？",
                "check": "打开「威胁分析 → 日志检索 → 高级搜索」，设置时间并粘贴表达式，按 /api/users 路径核对详情。搜索时间按XDR日志生成时间筛选，未命中时扩大时间范围。\n时间范围：2026-12-11 10:00:00 前后各 5 分钟（北京时间）",
                "logExpression": "源IP = '192.0.2.10' AND 目的IP = '198.51.100.20'",
                "focus": "日志检索看什么：展开候选日志详情，核对请求路径、请求体、状态码和响应体，以原始设备日志生成时间匹配同次操作。\n什么能确认达成：若响应返回与注入查询匹配的账户资料，可确认目标数据已返回。\n什么能确认未达成：若同次请求明确被拒绝且未返回目标资料，可确认该次资源访问未达成。\n仍无法确认：仅有 HTTP 200 或未查询到日志不足以定性。"
              },
              {
                "title": "应用实际处理结果与资源授权",
                "impact": "数据库是否执行了注入查询，是否越权读取？",
                "check": "请应用管理员在目标服务器应用访问及业务操作日志中按路径 /api/users、时间和来源地址查找请求标识，再核对对应账号权限和数据库操作记录。\n时间范围：2026-12-11 10:00:00 前后各 5 分钟（北京时间）",
                "focus": "重点字段：请求标识、账号、被访问资源、授权结果和数据库执行结果。\n什么能确认达成：若同次查询实际读取了无权访问的账户资料，可确认越权读取。\n什么能确认未达成：若同次操作在执行前明确被拒绝或阻断，可确认该次尝试未达成。\n仍无法确认：缺少对应查询结果或授权记录时需继续补查。"
              }
            ]
          }
        },
        {
          "chapterKey": "impact-assessment",
          "title": "影响评估",
          "contentType": "event.impact-assessment",
          "order": 3,
          "data": {
            "potentialConsequences": [
              {
                "dimension": "数据层面",
                "level": "CONDITIONAL",
                "description": "如果注入查询被执行，可能暴露账户名、邮箱等账户资料，目前未取得响应佐证。"
              },
              {
                "dimension": "业务层面",
                "level": "CONDITIONAL",
                "description": "如果账户资料被利用，可能引发账户冒用或业务数据滥用；尚无已发生证据。"
              },
              {
                "dimension": "系统层面",
                "level": "UNKNOWN",
                "description": "未提供主机执行与系统变更证据，无法确认主机控制或系统修改。"
              },
              {
                "dimension": "扩散风险",
                "level": "UNKNOWN",
                "description": "缺少后续连接与其他资产审计记录，无法确认攻击是否扩散。"
              }
            ]
          }
        },
        {
          "chapterKey": "disposal-advice",
          "title": "处置建议",
          "contentType": "event.disposal-advice",
          "order": 4,
          "data": {
            "handling": false,
            "attackOutcome": "UNKNOWN",
            "notice": "根据当前研判结论，暂不推荐处置方案。",
            "reviewAvailable": false,
            "candidates": []
          }
        }
      ],
      "toolSummary": {
        "durationMs": 18000,
        "tokenUsage": {
          "totalTokens": 4200
        }
      }
    }
  }
}
```


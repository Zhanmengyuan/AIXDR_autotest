"""
解读报告解析器
解析结构化报告 JSON，提取各章节内容供指标计算器使用。

报告结构（开发提供的JSON契约）:
  R.summary.aiAttackOutcome     AI研判结论 SUCCESS/FAILURE/UNKNOWN
  R.summary.aiOutcomeStatus     结论来源 WORKFLOW=轨道B / PLATFORM_AI=轨道A
  R.summary.platformAttackOutcome 平台攻击结果
  R.summary.attackOutcomeComparison 对照差异标记 CONFLICT
  R.summary.headline            一句话解读
  R.summary.outcomeScope        结论范围
  R.summary.evidenceCount       证据总数(事件)
  R.summary.evidenceHighlights  关键证据摘要(事件)
  R.summary.judgementCategory   专项类型或"通用研判"(事件)
  R.chapters[]                  四章
    chapterKey / contentType / order / title / data
  R.toolSummary.durationMs      解读耗时(ms)
  R.toolSummary.tokenUsage.totalTokens Token用量

四章 chapterKey:
  告警: alarm-overview / ai-judgement / impact-assessment / disposal-advice
  事件: attack-explanation / ai-judgement / impact-assessment / disposal-advice
"""
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class ParsedReport:
    """解析后的报告结构化数据"""
    biz_type: int = 1  # 1=告警, 2=事件
    biz_id: str = ""

    # ── summary 总览 ──
    ai_attack_outcome: str = ""        # SUCCESS / FAILURE / UNKNOWN
    ai_outcome_status: str = ""         # WORKFLOW(轨道B) / PLATFORM_AI(轨道A)
    platform_attack_outcome: str = ""   # 平台攻击结果
    attack_outcome_comparison: str = "" # CONFLICT=差异
    headline: str = ""                  # 一句话解读
    outcome_scope: str = ""             # 结论范围
    alert_name: str = ""
    evidence_count: int = 0             # 证据总数(事件)
    evidence_highlights: str = ""       # 关键证据摘要(事件)
    judgement_category: str = ""        # 专项类型或"通用研判"(事件)
    risk_level: str = ""
    detection_engine: str = ""          # 检测引擎

    # ── 第一章: 攻击行为解释 ──
    behavior_explanation: str = ""     # 攻击行为解释全文(可读性judge输入)
    behavior_sections: dict = field(default_factory=dict)  # sections.{explanation/method/basis}
    behavior_nodes: List[dict] = field(default_factory=list)
    behavior_links: List[dict] = field(default_factory=list)

    # ── 第二章: AI研判与证据链 ──
    entities: dict = field(default_factory=dict)     # 告警: {network/endpoint/payload/ioc}
    entities_list: List[dict] = field(default_factory=list)  # 事件: [{kind/value/recordId}]
    payload_records: List[dict] = field(default_factory=list)  # 事件: 载荷记录
    evidence: List[dict] = field(default_factory=list)          # 证据列表
    missing_evidence: List[dict] = field(default_factory=list)  # 缺证项
    outcome_evidence_ref: str = ""     # 主证据引用
    coverage: dict = field(default_factory=dict)  # 事件: 证据覆盖范围
    finding: str = ""                   # 事件: 研判依据摘要
    malicious_processes: List[dict] = field(default_factory=list)

    # ── 第三章: 影响评估 ──
    risks: List[dict] = field(default_factory=list)                 # 告警: risks[]
    potential_consequences: List[dict] = field(default_factory=list)  # 事件: potentialConsequences[]
    observed_consequences: List[dict] = field(default_factory=list)    # 事件: observedConsequences[]

    # ── 第四章: 处置建议 ──
    recommendations: List[dict] = field(default_factory=list)  # 告警: recommendations[]
    candidates: List[dict] = field(default_factory=list)        # 事件: candidates[]
    disposal_status: str = ""     # 告警: status / 事件: handling
    disposal_available: bool = False  # 告警: oneClickAvailable / 事件: reviewAvailable
    disposal_message: str = ""    # 告警: message / 事件: notice
    attack_outcome_disposal: str = ""  # 事件: attackOutcome

    # ── 元数据 ──
    chapter_keys: List[str] = field(default_factory=list)  # 所有章节chapterKey
    chapters: List[dict] = field(default_factory=list)       # 原始章节列表
    schema_version: str = ""
    generated_at: str = ""
    duration_ms: int = 0
    total_tokens: int = 0
    raw_report: dict = field(default_factory=dict)


class ReportParser:
    """解读报告解析器"""

    # 告警4章 chapterKey
    ALARM_CHAPTERS = {
        "attack_explanation": "alarm-overview",
        "ai_judgement": "ai-judgement",
        "impact_assessment": "impact-assessment",
        "disposal_advice": "disposal-advice",
    }
    # 事件4章 chapterKey
    EVENT_CHAPTERS = {
        "attack_explanation": "attack-explanation",
        "ai_judgement": "ai-judgement",
        "impact_assessment": "impact-assessment",
        "disposal_advice": "disposal-advice",
    }

    def parse(self, report_json: dict) -> ParsedReport:
        """解析报告 JSON，返回结构化 ParsedReport"""
        biz_type = int(report_json.get("bizType", 1))
        chapters_key_map = self.EVENT_CHAPTERS if biz_type == 2 else self.ALARM_CHAPTERS

        parsed = ParsedReport(
            biz_type=biz_type,
            biz_id=str(report_json.get("bizId", "")),
            schema_version=report_json.get("schemaVersion", ""),
            generated_at=report_json.get("generatedAt", ""),
            raw_report=report_json,
        )

        # ── summary ──
        summary = report_json.get("summary", {})
        parsed.ai_attack_outcome = summary.get("aiAttackOutcome", "")
        parsed.ai_outcome_status = summary.get("aiOutcomeStatus", "")
        parsed.platform_attack_outcome = summary.get("platformAttackOutcome", "")
        parsed.attack_outcome_comparison = summary.get("attackOutcomeComparison", "")
        parsed.headline = summary.get("headline", "")
        parsed.outcome_scope = summary.get("outcomeScope", "")
        parsed.alert_name = summary.get("alertName", "") or summary.get("eventName", "")
        parsed.evidence_count = summary.get("evidenceCount", 0) or 0
        parsed.evidence_highlights = summary.get("evidenceHighlights", "")
        parsed.judgement_category = summary.get("judgementCategory", "")
        parsed.risk_level = summary.get("riskLevel", "")
        parsed.detection_engine = summary.get("detectionEngine", "")

        # ── chapters ──
        chapters = report_json.get("chapters", [])
        parsed.chapters = chapters
        parsed.chapter_keys = [ch.get("chapterKey", "") for ch in chapters]

        ch_map = {ch.get("chapterKey", ""): ch.get("data", {}) for ch in chapters}

        # 第一章: 攻击行为解释
        ch1_key = chapters_key_map["attack_explanation"]
        ch1 = ch_map.get(ch1_key, {})
        parsed.behavior_explanation = ch1.get("behaviorExplanation", "") or ""
        sections = ch1.get("sections") or {}
        parsed.behavior_sections = sections if isinstance(sections, dict) else {}
        # behaviorExplanation 缺失时用 sections 拼出全文（前端优先读 sections）
        if not parsed.behavior_explanation and parsed.behavior_sections:
            parts = []
            for sk, slabel in (("explanation", "攻击解释"), ("method", "攻击影响"), ("basis", "研判依据")):
                sv = parsed.behavior_sections.get(sk)
                if sv:
                    parts.append(f"{slabel}：{sv}")
            parsed.behavior_explanation = "\n\n".join(parts)
        bs = ch1.get("behaviorStructure", {})
        parsed.behavior_nodes = bs.get("nodes", [])
        parsed.behavior_links = bs.get("links", [])

        # 第二章: AI研判与证据链
        ch2_key = chapters_key_map["ai_judgement"]
        ch2 = ch_map.get(ch2_key, {})
        parsed.entities = ch2.get("entities", {}) or {}
        parsed.entities_list = ch2.get("entities", []) if isinstance(ch2.get("entities"), list) else []
        parsed.payload_records = ch2.get("payloadRecords", [])
        parsed.evidence = ch2.get("evidence", [])
        parsed.missing_evidence = ch2.get("missingEvidence", [])
        parsed.outcome_evidence_ref = ch2.get("outcomeEvidenceRef", "")
        parsed.coverage = ch2.get("coverage", {})
        parsed.finding = ch2.get("finding", "")
        parsed.malicious_processes = ch2.get("maliciousProcesses", [])

        # 第三章: 影响评估
        ch3_key = chapters_key_map["impact_assessment"]
        ch3 = ch_map.get(ch3_key, {})
        parsed.risks = ch3.get("risks", [])
        parsed.potential_consequences = ch3.get("potentialConsequences", [])
        parsed.observed_consequences = ch3.get("observedConsequences", [])

        # 第四章: 处置建议
        ch4_key = chapters_key_map["disposal_advice"]
        ch4 = ch_map.get(ch4_key, {})
        parsed.recommendations = ch4.get("recommendations", [])
        parsed.candidates = ch4.get("candidates", [])
        parsed.disposal_status = ch4.get("status", "") or ch4.get("handling", "")
        parsed.disposal_available = bool(ch4.get("oneClickAvailable", False) or ch4.get("reviewAvailable", False))
        parsed.disposal_message = ch4.get("message", "") or ch4.get("notice", "")
        parsed.attack_outcome_disposal = ch4.get("attackOutcome", "")

        # ── toolSummary ──
        tool_summary = report_json.get("toolSummary", {})
        parsed.duration_ms = tool_summary.get("durationMs", 0) or 0
        parsed.total_tokens = tool_summary.get("tokenUsage", {}).get("totalTokens", 0) or 0

        return parsed

    @staticmethod
    def infer_evidence_tab_visible(ai_outcome: str, missing_evidence: list) -> bool:
        """复刻前端缺证页签展示/隐藏逻辑

        规则（与开发确认）:
          SUCCESS → 隐藏
          FAILURE → 隐藏
          UNKNOWN + missingEvidence非空 → 展示
          UNKNOWN + missingEvidence为空 → 不展示
        """
        if ai_outcome in ("SUCCESS", "FAILURE"):
            return False
        if ai_outcome == "UNKNOWN":
            return bool(missing_evidence) and len(missing_evidence) > 0
        return False

    @staticmethod
    def is_track_a(ai_outcome_status: str) -> bool:
        """判断是否轨道A（告警采用平台AI_RESULT映射）

        PLATFORM_AI → 轨道A
        WORKFLOW    → 轨道B
        """
        return ai_outcome_status == "PLATFORM_AI"

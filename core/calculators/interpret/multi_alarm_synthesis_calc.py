"""
多告警证据综合研判计算器（事件独有）

验证事件AI是否正确综合多条关联告警证据研判事件级结论:
  - 部分父告警成功+部分失败时，事件级结论是否正确
  - 只读取部分关联告警时，范围说明是否准确
  - 父告警结果与事件结论冲突时处理是否正确

指标类型: pass_fail (0或1)
维度: accuracy
"""
from typing import Any, Dict, List
from ..base_calculator import BaseCalculator


class MultiAlarmSynthesisCalculator(BaseCalculator):
    METRIC_NAME = "multi_alarm_synthesis"
    METRIC_CN = "多告警证据综合研判"
    MAX_SCORE = 100
    DIMENSION = "accuracy"

    def calculate(self, ai_data: Dict[str, Any], api_data: Dict[str, Any]) -> Any:
        """
        Args:
            ai_data: {"parsed": ParsedReport, "n1_label": str(可选N1标注),
                      "related_alarms": list(关联告警列表)}
            api_data: 父告警详情列表(可选)
        """
        parsed = ai_data.get("parsed")
        if parsed is None:
            return self._create_result("", "", 0.0, {"error": "parsed为空"})

        # 事件级结论
        ai_outcome = parsed.ai_attack_outcome

        # 关联告警列表
        related_alarms = ai_data.get("related_alarms", [])
        evidence = parsed.evidence or []
        coverage = parsed.coverage or {}

        issues = []

        # 1. 验证证据来源覆盖了关联告警
        parent_alert_evidence = [
            ev for ev in evidence
            if ev.get("sourceType") == "PARENT_ALERT" or ev.get("sourceRecordId")
        ]
        if related_alarms and not parent_alert_evidence:
            issues.append("有关联告警但证据中无PARENT_ALERT来源")

        # 2. 验证覆盖范围说明存在（coverage.summaryCount等）
        if related_alarms and not coverage:
            issues.append("有关联告警但无coverage覆盖范围说明")

        # 3. 证据数量 vs 关联告警数量合理性
        if related_alarms:
            summary_count = coverage.get("summaryCount", 0)
            detail_count = coverage.get("detailCount", 0)
            if summary_count > 0 and detail_count == 0:
                issues.append(f"摘要{summary_count}条但详情0条，可能未补查父告警详情")

        # 4. N1标注比对（可选）
        n1_label = ai_data.get("n1_label")
        n1_detail = {}
        if n1_label:
            outcome_map = {"攻击成功": "SUCCESS", "攻击失败": "FAILURE", "无法研判": "UNKNOWN"}
            n1_outcome = outcome_map.get(n1_label, n1_label)
            n1_match = ai_outcome == n1_outcome
            n1_detail = {"n1_label": n1_label, "n1_match": n1_match}
            if not n1_match:
                issues.append(f"N1标注{n1_label}与AI结论{ai_outcome}不一致")

        correct = len(issues) == 0
        accuracy = 1.0 if correct else 0.0

        detail = {
            "ai_outcome": ai_outcome,
            "related_alarm_count": len(related_alarms),
            "evidence_count": len(evidence),
            "parent_alert_evidence_count": len(parent_alert_evidence),
            "coverage": coverage,
            **n1_detail,
            "issues": issues,
            "correct": correct,
        }

        return self._create_result(
            ai_value=ai_outcome,
            api_value=n1_label or "",
            accuracy=accuracy,
            detail=detail,
        )

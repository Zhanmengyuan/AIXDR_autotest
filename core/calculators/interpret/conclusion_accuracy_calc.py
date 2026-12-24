"""
研判结论准确率计算器

轨道A(PLATFORM_AI): 映射准确率 — aiAttackOutcome 应正确映射原始告警 AI_RESULT
轨道B(WORKFLOW):     AI研判准确率 — 与预期结论比对（N2 LLM-judge 或 N1 人工标注）

指标类型: pass_fail (0或1)
维度: accuracy
"""
from typing import Any, Dict
from ..base_calculator import BaseCalculator, MetricResult


class ConclusionAccuracyCalculator(BaseCalculator):
    METRIC_NAME = "conclusion_accuracy"
    METRIC_CN = "研判结论准确率"
    MAX_SCORE = 100
    DIMENSION = "accuracy"

    OUTCOME_MAP = {
        "SUCCESS": "攻击成功",
        "FAILURE": "攻击失败",
        "UNKNOWN": "无法研判",
    }

    # 原始 AI_RESULT / RESULT -> 枚举
    RAW_TO_ENUM = {
        "成功": "SUCCESS",
        "失败": "FAILURE",
        "未知": "UNKNOWN",
        "SUCCESS": "SUCCESS",
        "FAILURE": "FAILURE",
        "UNKNOWN": "UNKNOWN",
        "attack_success": "SUCCESS",
        "attack_failed": "FAILURE",
        "unknown": "UNKNOWN",
    }

    # 中文/枚举 -> 枚举
    LABEL_TO_ENUM = {
        "攻击成功": "SUCCESS",
        "攻击失败": "FAILURE",
        "无法研判": "UNKNOWN",
        "SUCCESS": "SUCCESS",
        "FAILURE": "FAILURE",
        "UNKNOWN": "UNKNOWN",
    }

    def calculate(self, ai_data: Dict[str, Any], api_data: Dict[str, Any]) -> MetricResult:
        """
        Args:
            ai_data: {
                "parsed": ParsedReport,
                "expected_label": 轨道B预期结论(中文/枚举，可选),
                "expected_source": "N2" | "N1" (可选),
                "n1_label"/"n2_label": 兼容旧字段(可选),
            }
            api_data: 原始数据(轨道A取 AI_RESULT / attack_result_raw)
        """
        parsed = ai_data.get("parsed")
        if parsed is None:
            return self._create_result("", "", 0.0, {"error": "parsed为空"})

        ai_outcome = parsed.ai_attack_outcome
        ai_outcome_status = parsed.ai_outcome_status
        is_track_a = ai_outcome_status == "PLATFORM_AI"

        if is_track_a:
            accuracy, detail = self._check_track_a(ai_outcome, api_data, ai_data)
        else:
            accuracy, detail = self._check_track_b(ai_outcome, ai_data)

        return self._create_result(
            ai_value=self.OUTCOME_MAP.get(ai_outcome, ai_outcome),
            api_value=detail.get("expected_label", ""),
            accuracy=accuracy,
            detail=detail,
        )

    def _resolve_raw_ai_result(self, api_data: Dict[str, Any], ai_data: Dict[str, Any]) -> str:
        """取原始告警 AI_RESULT 原始值（轨道A只看 AI_RESULT，不回退到 RESULT）

        规则：告警有 AI_RESULT 值 → 轨道A 直接映射；无值 → 轨道B AI研判。
        因此轨道A校验只认 AI_RESULT，不能用 RESULT 代替。
        """
        # ai_data 显式传入优先
        for key in ("alarm_ai_result", "ai_result_raw"):
            val = ai_data.get(key)
            if val is not None and str(val).strip():
                return str(val).strip()

        if isinstance(api_data, dict):
            # alarm_client.get_alarm_detail_by_id 返回的 ai_result_raw
            val = api_data.get("ai_result_raw")
            if val is not None and str(val).strip():
                return str(val).strip()
            # pageAlarm 原始行
            raw = api_data.get("raw_result")
            if isinstance(raw, dict):
                val = raw.get("AI_RESULT") or raw.get("ai_result") or ""
                if str(val).strip():
                    return str(val).strip()
            # 直接传 raw dict
            val = api_data.get("AI_RESULT") or api_data.get("ai_result") or ""
            if str(val).strip():
                return str(val).strip()
        return ""

    def _check_track_a(self, ai_outcome: str, api_data: Dict[str, Any], ai_data: Dict[str, Any]) -> tuple:
        """轨道A: 与原始告警 AI_RESULT 映射比对"""
        raw = self._resolve_raw_ai_result(api_data, ai_data)
        expected = self.RAW_TO_ENUM.get(raw)
        if not expected:
            return 0.0, {
                "track": "A",
                "ai_outcome": ai_outcome,
                "error": f"原始AI_RESULT为空或非法({raw!r})，无法映射",
                "expected_label": "",
                "match": False,
            }
        match = ai_outcome == expected
        expected_label = self.OUTCOME_MAP.get(expected, expected)
        return (1.0 if match else 0.0), {
            "track": "A",
            "ai_outcome": ai_outcome,
            "raw_ai_result": raw,
            "expected": expected,
            "expected_label": expected_label,
            "match": match,
        }

    def _check_track_b(self, ai_outcome: str, ai_data: Dict[str, Any]) -> tuple:
        """轨道B: 与预期结论(N2 judge / N1 标注)比对"""
        expected_label = (
            ai_data.get("expected_label")
            or ai_data.get("n2_label")
            or ai_data.get("n1_label")
            or ""
        )
        source = ai_data.get("expected_source") or (
            "N2" if ai_data.get("n2_label") else ("N1" if ai_data.get("n1_label") else "")
        )
        expected = self.LABEL_TO_ENUM.get(str(expected_label).strip())
        if not expected:
            return 0.0, {
                "track": "B",
                "ai_outcome": ai_outcome,
                "error": "轨道B但无有效预期结论(N1/N2)",
                "expected_label": expected_label,
                "match": False,
            }
        match = ai_outcome == expected
        cmd_label = self.OUTCOME_MAP.get(expected, expected)
        return (1.0 if match else 0.0), {
            "track": "B",
            "expected_source": source,
            "ai_outcome": ai_outcome,
            "expected": expected,
            "expected_label": cmd_label,
            "match": match,
        }

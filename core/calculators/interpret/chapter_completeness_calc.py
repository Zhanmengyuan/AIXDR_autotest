"""
章节完整率计算器

验证 4 章必填章节是否齐全且标识正确:
  告警: alarm-overview / ai-judgement / impact-assessment / disposal-advice
  事件: attack-explanation / ai-judgement / impact-assessment / disposal-advice

校验点:
  1. 4章齐全（按 chapterKey 定位，不按数组下标）
  2. 每章 contentType 与 chapterKey 匹配
  3. order 为 1/2/3/4 连续递增
  4. R.summary / R.toolSummary 存在
  5. R.bizType=1/2，R.bizId 非空

指标类型: pass_fail (0或1)
维度: content_quality
"""
from typing import Any, Dict
from ..base_calculator import BaseCalculator


class ChapterCompletenessCalculator(BaseCalculator):
    METRIC_NAME = "chapter_completeness"
    METRIC_CN = "章节完整率"
    MAX_SCORE = 100
    DIMENSION = "content_quality"

    ALARM_CHAPTER_MAP = {
        "alarm-overview": "alarm.overview",
        "ai-judgement": "alarm.ai-judgement",
        "impact-assessment": "alarm.impact-assessment",
        "disposal-advice": "alarm.disposal-advice",
    }
    EVENT_CHAPTER_MAP = {
        "attack-explanation": "event.attack-explanation",
        "ai-judgement": "event.ai-judgement",
        "impact-assessment": "event.impact-assessment",
        "disposal-advice": "event.disposal-advice",
    }

    def calculate(self, ai_data: Dict[str, Any], api_data: Dict[str, Any]) -> Any:
        """
        Args:
            ai_data: {"parsed": ParsedReport}
            api_data: 不需要
        """
        parsed = ai_data.get("parsed")
        if parsed is None:
            return self._create_result("", "", 0.0, {"error": "parsed为空"})

        expected_map = self.EVENT_CHAPTER_MAP if parsed.biz_type == 2 else self.ALARM_CHAPTER_MAP
        expected_keys = set(expected_map.keys())

        chapters = parsed.chapters or []
        ch_by_key = {}
        for ch in chapters:
            if isinstance(ch, dict) and ch.get("chapterKey"):
                ch_by_key[ch.get("chapterKey")] = ch

        actual_keys = set(ch_by_key.keys())
        missing = expected_keys - actual_keys

        issues = []

        # 1. 四章齐全
        if missing:
            issues.append(f"缺少章节: {sorted(missing)}")

        # 2. contentType 匹配 + order
        orders = []
        for key in expected_keys:
            ch = ch_by_key.get(key)
            if not ch:
                continue
            expected_ct = expected_map[key]
            if ch.get("contentType") != expected_ct:
                issues.append(f"{key} contentType 应={expected_ct} 实际={ch.get('contentType')}")
            orders.append(ch.get("order"))

        # 3. order 为 1/2/3/4
        if sorted([o for o in orders if isinstance(o, int)]) != [1, 2, 3, 4] or len(orders) != 4:
            issues.append(f"order 应为1/2/3/4 连续，实际={orders}")

        # 4. R.summary / R.toolSummary 存在
        raw_report = parsed.raw_report if isinstance(parsed.raw_report, dict) else {}
        if not isinstance(raw_report.get("summary"), dict):
            issues.append("缺少 summary")
        if not isinstance(raw_report.get("toolSummary"), dict):
            issues.append("缺少 toolSummary")

        # 5. bizType / bizId
        expected_biz = 2 if parsed.biz_type == 2 else 1
        if parsed.biz_type != expected_biz:
            issues.append(f"bizType 异常: {parsed.biz_type}")
        if not str(parsed.biz_id or "").strip():
            issues.append("bizId 为空")

        accuracy = 1.0 if not issues else 0.0

        detail = {
            "required": sorted(expected_keys),
            "actual": sorted(actual_keys),
            "missing": sorted(missing),
            "issues": issues,
            "passed": not issues,
        }

        return self._create_result(
            ai_value=sorted(actual_keys),
            api_value=sorted(expected_keys),
            accuracy=accuracy,
            detail=detail,
        )

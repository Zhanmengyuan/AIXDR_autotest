"""
用户可读性计算器

LLM-judge模拟安全小白视角，对「攻击行为解释」章节6维打分:
  1. 通俗性: 是否用通俗语言从行为讲起
  2. 谁→目标→动作: 是否说清发起方、被攻击对象、具体行为
  3. 触发原因: 是否说明为什么触发告警
  4. 术语解释: 首次出现的专有名词是否有就地解释
  5. 证据边界: 是否说清现有记录能确认到哪一步
  6. 适度性: 常见术语直接使用，不过度解释

指标类型: higher_better (0~1)
维度: content_quality
"""
from typing import Any, Dict
from ..base_calculator import BaseCalculator


class ReadabilityCalculator(BaseCalculator):
    METRIC_NAME = "readability"
    METRIC_CN = "用户可读性"
    MAX_SCORE = 100
    DIMENSION = "content_quality"

    DIMENSIONS = [
        "通俗性",
        "谁→目标→动作",
        "触发原因",
        "术语解释",
        "证据边界",
        "适度性",
    ]

    def calculate(self, ai_data: Dict[str, Any], api_data: Dict[str, Any]) -> Any:
        """
        Args:
            ai_data: {"parsed": ParsedReport, "llm_judge_result": dict}
            api_data: 不需要
        """
        parsed = ai_data.get("parsed")
        if parsed is None:
            return self._create_result("", "", 0.0, {"error": "parsed为空"})

        judge_result = ai_data.get("llm_judge_result")
        if judge_result and "scores" in judge_result:
            scores = judge_result["scores"]
            detail = {
                "scores": scores,
                "total_score": judge_result.get("total_score", 0),
                "dimensions": self.DIMENSIONS,
            }
            accuracy = judge_result.get("total_score", 0)
        else:
            accuracy = 0.0
            detail = {"error": "无LLM-judge结果", "behavior_explanation_length": len(parsed.behavior_explanation)}

        return self._create_result(
            ai_value=parsed.behavior_explanation[:200] if parsed.behavior_explanation else "",
            api_value="",
            accuracy=accuracy,
            detail=detail,
        )

"""
处置建议推荐正确率计算器

两部分验证:
  1. 结构正确率(代码规则): 门禁 + 准入 + 方向 + 排序 + 数量限制
  2. 理由忠实度(AI生成): description字段 LLM-judge 验证是否编造依据

门禁规则:
  SUCCESS → 可准入，不保证有推荐
  FAILURE → status=NOT_RECOMMENDED, recommendations/candidates=[]
  UNKNOWN → status=NOT_RECOMMENDED, recommendations/candidates=[]

指标类型: pass_fail (0或1)
维度: accuracy
"""
from typing import Any, Dict, List
from ..base_calculator import BaseCalculator


class DisposalRecommendationCalculator(BaseCalculator):
    METRIC_NAME = "disposal_recommendation"
    METRIC_CN = "处置建议推荐正确率"
    MAX_SCORE = 100
    DIMENSION = "accuracy"

    VALID_ACTION_TYPES = {
        "ip_block", "domain_block", "file_isolated", "client_isolation", "process_kill"
    }

    def calculate(self, ai_data: Dict[str, Any], api_data: Dict[str, Any]) -> Any:
        """
        Args:
            ai_data: {"parsed": ParsedReport, "llm_judge_result": dict(可选)}
            api_data: 不需要
        """
        parsed = ai_data.get("parsed")
        if parsed is None:
            return self._create_result("", "", 0.0, {"error": "parsed为空"})

        ai_outcome = parsed.ai_attack_outcome

        # 获取推荐列表（告警用recommendations，事件用candidates）
        recommendations = parsed.recommendations or parsed.candidates or []
        status = parsed.disposal_status or ""

        # 1. 门禁验证
        gate_pass, gate_detail = self._check_gate(ai_outcome, recommendations, status)

        # 2. 准入规则 + 方向 + 排序验证（仅攻击成功时）
        rule_pass = True
        rule_detail = {}
        if gate_pass and ai_outcome == "SUCCESS" and recommendations:
            rule_pass, rule_detail = self._check_rules(recommendations)

        # 3. 理由忠实度（可选LLM-judge）
        judge_result = ai_data.get("llm_judge_result")
        reason_pass = True
        reason_detail = {}
        if judge_result:
            reason_pass = judge_result.get("is_passed", True)
            reason_detail = {
                "judge_score": judge_result.get("faithfulness_score", 1.0),
                "fabricated_reasons": judge_result.get("fabricated_reasons", []),
            }

        correct = gate_pass and rule_pass and reason_pass
        accuracy = 1.0 if correct else 0.0

        detail = {
            **gate_detail,
            **rule_detail,
            **reason_detail,
            "overall_correct": correct,
        }

        return self._create_result(
            ai_value=recommendations,
            api_value=ai_outcome,
            accuracy=accuracy,
            detail=detail,
        )

    def _check_gate(self, ai_outcome: str, recommendations: list, status: str) -> tuple:
        """门禁验证"""
        if ai_outcome in ("FAILURE", "UNKNOWN"):
            if recommendations and len(recommendations) > 0:
                return False, {
                    "gate": "FAILED",
                    "reason": f"{ai_outcome}时不应有推荐，但发现了{len(recommendations)}条",
                    "status": status,
                }
            return True, {
                "gate": "PASSED",
                "reason": f"{ai_outcome}时推荐为空，门禁正确",
                "status": status,
            }

        if ai_outcome == "SUCCESS":
            return True, {
                "gate": "PASSED",
                "reason": "SUCCESS可准入",
                "recommendation_count": len(recommendations),
                "status": status,
            }

        return False, {"gate": "FAILED", "reason": f"未知ai_outcome: {ai_outcome}"}

    def _check_rules(self, recommendations: list) -> tuple:
        """准入规则 + 方向 + 排序验证"""
        issues = []

        # 动作类型合法性
        for rec in recommendations:
            action_type = rec.get("actionType", "")
            if action_type not in self.VALID_ACTION_TYPES:
                issues.append(f"非法动作类型: {action_type}")

        # 最多3种动作
        action_types = set(rec.get("actionType", "") for rec in recommendations)
        if len(action_types) > 3:
            issues.append(f"推荐动作超过3种: {len(action_types)}")

        # 排序检查（P0应在P1前）
        priorities = [rec.get("priority", "") for rec in recommendations]
        if "P0" in priorities and "P1" in priorities:
            if priorities.index("P1") < priorities.index("P0"):
                issues.append("排序错误: P1出现在P0之前")

        # 每条推荐应有description（理由字段）
        missing_desc = [i for i, rec in enumerate(recommendations) if not rec.get("description")]
        if missing_desc:
            issues.append(f"第{missing_desc}条推荐缺少description字段")

        if issues:
            return False, {"rule_check": "FAILED", "issues": issues}
        return True, {
            "rule_check": "PASSED",
            "action_types": list(action_types),
            "count": len(recommendations),
            "priorities": priorities,
        }

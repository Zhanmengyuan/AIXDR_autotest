"""
解读测试指标计算器包（自动化校验 7 指标）

自动化计算器（5个）:
  conclusion_accuracy / entity_faithfulness
  format_compliance / chapter_completeness / readability

另2个自动化指标不在本包:
  core_conclusion_stability —— 由稳定性脚本/模式计算（10x10 重复）
  report_fetch_time —— 由 run_interpret_test 计时（GET 报告接口耗时）

说明: evidence_logic_accuracy(缺证页签逻辑) 与 disposal_recommendation(处置建议)
      为人工走查指标，不在自动化脚本范围；事件独有指标下版本再细化。
"""
from .conclusion_accuracy_calc import ConclusionAccuracyCalculator
from .entity_faithfulness_calc import EntityFaithfulnessCalculator
from .format_compliance_calc import FormatComplianceCalculator
from .chapter_completeness_calc import ChapterCompletenessCalculator
from .readability_calc import ReadabilityCalculator

__all__ = [
    "ConclusionAccuracyCalculator",
    "EntityFaithfulnessCalculator",
    "FormatComplianceCalculator",
    "ChapterCompletenessCalculator",
    "ReadabilityCalculator",
]
